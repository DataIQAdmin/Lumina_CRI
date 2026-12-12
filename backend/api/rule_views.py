"""Rules, the regex library and the silver layer API (ingestion/rules.py).

Rules: type or pick a regex for a column, preview it on 10 rows, then apply it. Silver: the rows that pass every
applied rule of their table; the others stay in rejected. Regex library: ready-made and saved regexes to pick on
Rules, and a tester that tries one on every column so people can see where it fits. Stewards and admins only; rows
also need view_pii.
"""

import hashlib
import time
from collections import Counter

from django.conf import settings
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Count, Max
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response

from audit.models import AuditEvent
from audit.services import record
from ingestion.axis_rules import recommended as recommended_rules
from ingestion.models import ColumnRule, RawTable, SavedRegex
from ingestion.regex_ai import AiError
from ingestion.regex_ai import generate as ai_generate
from ingestion.regex_ai import suggest as ai_suggest
from ingestion.regex_library import READY_REGEXES
from ingestion.rules import RuleError, compile_rule, split, table_rules
from ingestion.rules import counts as rule_counts
from ingestion.rule_suggest import suggest as suggest_rules
from ingestion.rules import examples as rule_examples
from ingestion.rules import preview as preview_rule
from ingestion.rules import test_table as test_rule
from sources.models import Source

from .permissions import HasRole, requires
from .throttles import AiThrottle
from .raw_views import PAGE_SIZE

RULES = [HasRole, requires("manage_sources")]
ROWS = [HasRole, requires("manage_sources"), requires("view_pii")]


def _bad(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"detail": message}, status=code)


def _table_from(code, name):
    """(table, error response) for a connector code and a table name."""
    table = RawTable.objects.filter(source__code=code, name=name or "").select_related("source").first()
    if table is None:
        return None, _bad("Profile this table first.", status.HTTP_404_NOT_FOUND)
    return table, None


def _column_from(request):
    """(table name, column, pattern) of a rule request."""
    data = request.data
    return str(data.get("table") or "").strip(), str(data.get("column") or ""), str(data.get("pattern") or "")


@api_view(["GET", "POST"])
@permission_classes(RULES)
def rules(request, code):
    """GET /api/rules/<code>/?table=<name>  The columns of a table with their applied rules.
    POST {table, column, pattern}  Apply a regex to a column, replacing the one it had.
    POST {table, rules: [{column, pattern}, ..]}  Apply a regex to each of several columns at once. Every rule is
    checked first; if any fails, none is saved. Answers {results: [{column, passed, failed, total}]}."""
    if request.method == "GET":
        table, error = _table_from(code, request.query_params.get("table"))
        if error:
            return error
        applied = table_rules(table)
        try:
            tested = rule_counts(table)["columns"]  # one cached pass for every applied rule, not one per column
        except RuleError:
            tested = {}
        columns = []
        for c in table.columns:
            entry = {"name": c, "pattern": applied.get(c, "")}
            if entry["pattern"] and c in tested:
                entry.update(passed=tested[c]["passed"], total=tested[c]["total"])
            columns.append(entry)
        return Response({"name": table.name, "rows": table.rows, "columns": columns})
    name, column, pattern = _column_from(request)
    table, error = _table_from(code, name)
    if error:
        return error
    many = request.data.get("rules")
    if many is not None:
        if not isinstance(many, list) or not many or not all(isinstance(r, dict) for r in many):
            return _bad("Choose at least one column.")
        wanted = {}  # column: pattern, in order; a repeated column keeps its last regex
        for r in many:
            wanted[str(r.get("column") or "")] = str(r.get("pattern") or "")
        missing = [c for c in wanted if c not in table.columns]
        if missing:
            return _bad(f"This table has no column {missing[0] or '(blank)'}.")
        results = []
        for c, p in wanted.items():  # check every rule before saving any
            try:
                tested = preview_rule(table, c, p)
            except RuleError as exc:
                return _bad(f"{c}: {exc}")
            results.append({"column": c, "passed": tested["passed"], "failed": tested["failed"],
                            "total": tested["total"]})
        with transaction.atomic():
            for c, p in wanted.items():
                ColumnRule.objects.update_or_create(source=table.source, table=table.name, column=c,
                                                    defaults={"pattern": p, "applied_by": request.user.username})
        record(request, AuditEvent.CONNECTOR_CHANGED, target=f"source {code}",
               rule=", ".join(f"{table.name}.{c}" for c in wanted))
        return Response({"results": results})
    if column not in table.columns:
        return _bad("This table has no such column.")
    try:
        result = preview_rule(table, column, pattern)  # also proves it runs on the whole column in time
    except RuleError as exc:
        return _bad(str(exc))
    ColumnRule.objects.update_or_create(source=table.source, table=table.name, column=column,
                                        defaults={"pattern": pattern, "applied_by": request.user.username})
    record(request, AuditEvent.CONNECTOR_CHANGED, target=f"source {code}", rule=f"{table.name}.{column}")
    return Response({"passed": result["passed"], "failed": result["failed"], "total": result["total"]})


@api_view(["POST"])
@permission_classes(RULES)
def remove(request, code):
    """POST /api/rules/<code>/remove/  {table, column}  Take a rule off a column."""
    name, column, _ = _column_from(request)
    gone, _ = ColumnRule.objects.filter(source__code=code, table=name, column=column).delete()
    if gone:
        record(request, AuditEvent.CONNECTOR_CHANGED, target=f"source {code}", rule_removed=f"{name}.{column}")
    return Response({"removed": gone})


@api_view(["POST"])
@permission_classes(RULES)
@throttle_classes([AiThrottle])
def suggest(request, code):
    request._ai_started = time.monotonic()  # for the answer time in the audit event
    """POST /api/rules/<code>/suggest/  {table, column, wish?}  Ask the AI helper for a regex. It comes back already
    checked and tested on the column; nothing is applied. Only value shapes are sent to the AI, never values."""
    name, column, _ = _column_from(request)
    table, error = _table_from(code, name)
    if error:
        return error
    if column not in table.columns:
        return _bad("This table has no such column.")
    target = f"source {code}"[:100]
    try:
        answer = ai_suggest(table, column, str(request.data.get("wish") or ""))
    except AiError as exc:
        _audit_ai(request, "suggest", target, error=str(exc), column=f"{name}.{column}")
        return _bad(str(exc))  # not 503: the screen reads 502-504 as "the server is waking up" and waits
    _audit_ai(request, "suggest", target, answer, column=f"{name}.{column}")
    return Response(answer)


@api_view(["POST"])
@permission_classes(RULES)
@throttle_classes([AiThrottle])
def generate(request):
    request._ai_started = time.monotonic()  # for the answer time in the audit event
    """POST /api/regex/generate/  {wish, history?}  Lumina AI chat: a regex for any format described in words, with
    no table or column picked. It comes back compiled and with checked made-up examples; nothing is applied and no
    data is sent to the AI. history: the earlier chat turns [{role, text, regex?}] so a follow-up can refine it."""
    history = request.data.get("history")
    try:
        answer = ai_generate(str(request.data.get("wish") or ""), history if isinstance(history, list) else None)
    except AiError as exc:
        _audit_ai(request, "generate", "regex chat", error=str(exc))
        return _bad(str(exc))
    _audit_ai(request, "generate", "regex chat", answer)
    return Response(answer)


def _audit_ai(request, feature, target, answer=None, error="", **detail):
    """One audit event per AI request: who asked, which model, what was asked (after personal values were
    replaced by their shapes) and what came back. Removes the private _wish/_redacted keys from `answer`."""
    answer = answer if answer is not None else {}
    wish, redacted = answer.pop("_wish", ""), answer.pop("_redacted", {})
    quick = answer.pop("_quick", False)
    record(request, AuditEvent.AI_REQUEST, target=target, feature=feature,
           model="none (regex library)" if quick else settings.LLM_MODEL,
           wish=wish[:500], redacted=redacted, pattern=answer.get("pattern", "")[:300],
           outcome="error" if error else "ok", error=error[:300],
           ms=round((time.monotonic() - getattr(request, "_ai_started", time.monotonic())) * 1000), **detail)


@api_view(["POST"])
@permission_classes(ROWS)
def examples(request, code):
    """POST /api/rules/<code>/examples/  {table, column, pattern?, page}  Rows to copy while writing a rule: 5 that
    pass and 5 that fail the regex, or without one, 5 of the usual shape and 5 that need a look."""
    name, column, pattern = _column_from(request)
    table, error = _table_from(code, name)
    if error:
        return error
    if column not in table.columns:
        return _bad("This table has no such column.")
    try:
        page = max(int(request.data.get("page") or 1), 1)
    except (TypeError, ValueError):
        page = 1
    try:
        return Response(rule_examples(table, column, pattern, page))
    except RuleError as exc:
        return _bad(str(exc))


@api_view(["POST"])
@permission_classes(ROWS)
def preview(request, code):
    """POST /api/rules/<code>/preview/  {table, column, pattern}  Try a regex without applying it."""
    name, column, pattern = _column_from(request)
    table, error = _table_from(code, name)
    if error:
        return error
    if column not in table.columns:
        return _bad("This table has no such column.")
    try:
        return Response(preview_rule(table, column, pattern))
    except RuleError as exc:
        return _bad(str(exc))


@api_view(["POST"])
@permission_classes(RULES)
def check(request):
    """POST /api/regex/check/  {pattern}  Is this a proper regular expression?"""
    try:
        compile_rule(str(request.data.get("pattern") or ""))
    except RuleError as exc:
        return Response({"valid": False, "error": str(exc)})
    return Response({"valid": True, "error": ""})


def _saved_json(r):
    return {"id": r.id, "name": r.name, "pattern": r.pattern}


@api_view(["GET", "POST"])
@permission_classes(RULES)
def library(request):
    """GET /api/regex/library/  Ready-made and saved regexes, every regex in use with where it is used, and every
    profiled table to test on.
    POST {name, pattern}  Keep a regex in the library. Saving the same regex again renames it."""
    if request.method == "POST":
        name = str(request.data.get("name") or "").strip()[:80]
        pattern = str(request.data.get("pattern") or "")
        if not name:
            return _bad("Give this regex a name.")
        try:
            compile_rule(pattern)
        except RuleError as exc:
            return _bad(str(exc))
        saved, _ = SavedRegex.objects.update_or_create(pattern=pattern, defaults={
            "name": name, "saved_by": request.user.username})
        return Response(_saved_json(saved), status=status.HTTP_201_CREATED)
    patterns = {}
    for r in ColumnRule.objects.select_related("source"):
        patterns.setdefault(r.pattern, []).append({"code": r.source.code, "source": r.source.name, "table": r.table,
                                                   "column": r.column})
    tables = [{"code": t.source.code, "source": t.source.name, "table": t.name}
              for t in RawTable.objects.select_related("source").order_by("source__name", "name")]
    return Response({"ready": READY_REGEXES, "saved": [_saved_json(r) for r in SavedRegex.objects.all()],
                     "patterns": [{"pattern": p, "used": used} for p, used in patterns.items()], "tables": tables})


@api_view(["DELETE"])
@permission_classes(RULES)
def library_item(request, pk):
    """DELETE /api/regex/library/<id>/  Remove a saved regex. Rules already using it stay as they are."""
    SavedRegex.objects.filter(pk=pk).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@permission_classes(RULES)
def test(request):
    """POST /api/regex/test/  {code, table, pattern}  How well a regex fits each column of one table. The screen
    asks table by table, so each request stays short."""
    table, error = _table_from(str(request.data.get("code") or ""), str(request.data.get("table") or ""))
    if error:
        return error
    try:
        return Response({"columns": test_rule(table, str(request.data.get("pattern") or ""))})
    except RuleError as exc:
        return _bad(str(exc))


def _silver_json(table):
    found = rule_counts(table)  # cached until the table is read again or its rules change
    return {"name": table.name, "rows": table.rows, "rules": len(found["columns"]), "passed": found["passed"],
            "rejected": found["rejected"], "read_at": table.read_at.isoformat()}


@api_view(["GET"])
@permission_classes(RULES)
def silver_tables(request, code):
    """GET /api/silver/<code>/  Every profiled table with how many rows passed its rules."""
    source = Source.objects.filter(code=code).first()
    if source is None:
        return _bad("No such connector.", status.HTTP_404_NOT_FOUND)
    try:
        return Response({"code": source.code, "name": source.name,
                         "tables": [_silver_json(t) for t in source.raw_tables.all()]})
    except RuleError as exc:
        return _bad(str(exc))


@api_view(["GET"])
@permission_classes(ROWS)
def silver_rows(request, code):
    """GET /api/silver/<code>/rows/?table=<name>&page=1&show=passed|rejected&failed=<column>  Rows, 50 at a time.
    Rejected rows also say which columns failed; failed=<column> keeps only rows that failed that column. reasons:
    how many rows failed each column, most first."""
    table, error = _table_from(code, request.query_params.get("table"))
    if error:
        return error
    try:
        page = max(int(request.query_params.get("page", 1)), 1)
    except ValueError:
        page = 1
    try:
        passed, rejected = split(table)
    except RuleError as exc:
        return _bad(str(exc))
    reasons = Counter(c for _, _, broken in rejected for c in broken).most_common()
    if request.query_params.get("show") == "rejected":
        only = request.query_params.get("failed")
        chosen = [{"position": p, "values": v, "failed": broken} for p, v, broken in rejected
                  if not only or only in broken]
    else:
        chosen = [{"position": p, "values": v, "failed": []} for p, v in passed]
    start = (page - 1) * PAGE_SIZE
    return Response({"column_names": table.columns, "rules": table_rules(table), "page": page,
                     "page_size": PAGE_SIZE, "count": len(chosen), "passed": len(passed), "rejected": len(rejected),
                     "reasons": [{"column": c, "rows": count} for c, count in reasons],
                     "results": chosen[start:start + PAGE_SIZE]})


@api_view(["GET"])
@permission_classes([HasRole])
def pipeline(request):
    """GET /api/pipeline/  How far the data has come: connectors, profiled tables, rules and rows in silver."""
    from ingestion.connectors.catalog import BY_TYPE

    readable = [t for t, entry in BY_TYPE.items() if entry["adapter"] is not None]
    tables = RawTable.objects.aggregate(n=Count("id"), last=Max("read_at"))
    rules = ColumnRule.objects.aggregate(n=Count("id"), last=Max("applied_at"))
    # Counting silver rows runs every rule over every row, so it is kept until a table is read again or a rule
    # is added, changed or removed (the counts and newest times below change then).
    state = ":".join(str(x) for x in (connection.schema_name, tables["n"], tables["last"], rules["n"], rules["last"]))
    key = "pipeline-silver:" + hashlib.sha256(state.encode()).hexdigest()  # no spaces: safe for any cache backend
    silver = cache.get(key)
    if silver is None:
        silver = 0
        for table in RawTable.objects.filter(source__column_rules__isnull=False).distinct().select_related("source"):
            try:
                silver += rule_counts(table)["passed"]  # shares the per-table cache with the Silver screens
            except RuleError:
                pass
        cache.set(key, silver, 60 * 60)
    return Response({"connectors": Source.objects.filter(connector_type__in=readable).count(),
                     "tables": tables["n"], "rules": rules["n"], "silver": silver})


@api_view(["GET"])
@permission_classes(RULES)
def suggested(request, code):
    """GET /api/rules/<code>/suggested/?table=<name>  A regex from the library for each mapped column with a fixed
    format (PAN, mobile, email, dates...), with how well it fits the column's filled values. Nothing is applied:
    the screen applies the chosen ones with POST /api/rules/<code>/ {table, rules}."""
    table, error = _table_from(code, request.query_params.get("table"))
    if error:
        return error
    try:
        return Response({"table": table.name, "suggestions": suggest_rules(table)})
    except RuleError as exc:
        return _bad(str(exc))


@api_view(["GET", "POST"])
@permission_classes(RULES)
def recommended(request, code):
    """GET /api/rules/<code>/recommended/  The ready-made rules this connector's tables can take (Axis Bank's
    FLEXCUBE, FINONE and VX demo systems), per table. POST applies all of them, replacing those columns' rules."""
    tables = RawTable.objects.filter(source__code=code).select_related("source").order_by("name")
    found = recommended_rules(tables)
    if request.method == "GET":
        out = []
        for table, rules in found:
            applied = table_rules(table)
            out.append({"table": table.name, "rules": len(rules),
                        "already": sum(1 for c, p in rules.items() if applied.get(c) == p)})
        return Response({"tables": out, "total": sum(t["rules"] for t in out),
                         "already": sum(t["already"] for t in out)})
    applied = 0
    for table, rules in found:
        for column, pattern in rules.items():
            compile_rule(pattern)
            ColumnRule.objects.update_or_create(source=table.source, table=table.name, column=column,
                                                defaults={"pattern": pattern, "applied_by": request.user.username})
            applied += 1
    if applied:
        record(request, AuditEvent.CONNECTOR_CHANGED, target=f"source {code}", recommended_rules=applied,
               tables=len(found))
    return Response({"applied": applied, "tables": len(found)})
