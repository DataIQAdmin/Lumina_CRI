"""Where one source stands in setting it up: connected, tables read, fields mapped, rules applied, clean rows in
the silver layer, matched. One request, so the Sources page can show a checklist with the next thing to do."""

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from ingestion.fields import FIELDS
from ingestion.models import ColumnRule, FieldMap
from ingestion.rules import RuleError
from ingestion.rules import counts as rule_counts
from matching.models import Profile
from sources.models import Source

from .permissions import HasRole, requires


@api_view(["GET"])
@permission_classes([HasRole, requires("manage_sources")])
def source_setup(request, code):
    """GET /api/setup/<code>/  {connected, tables, mapped, rules, silver, matched}: one entry per step,
    each with done and the numbers behind it."""
    source = Source.objects.filter(code=code).first()
    if source is None:
        return Response({"detail": "No such connector."}, status=status.HTTP_404_NOT_FOUND)
    tables = list(source.raw_tables.all())
    names = {t.name for t in tables}
    maps = list(FieldMap.objects.filter(source=source, table__in=names))
    id_tables = sorted({m.table for m in maps if m.field == "customer_id"})
    mapped_fields = {m.field for m in maps}
    missing = [f["label"] for f in FIELDS if f["needed"] and f["key"] not in mapped_fields]
    rule_tables = sorted(set(ColumnRule.objects.filter(source=source, table__in=names)
                             .values_list("table", flat=True)))
    passed = 0
    for table in tables:
        if table.name not in rule_tables:
            continue
        try:
            passed += rule_counts(table)["passed"]  # cached until the table is read again or its rules change
        except RuleError:
            pass  # a broken rule: the table gives no clean rows, and the Rules page says why
    profiles = Profile.objects.filter(source=source)
    return Response({
        "connected": {"done": source.enabled},
        "tables": {"done": bool(tables), "count": len(tables)},
        "mapped": {"done": bool(id_tables), "tables": len(id_tables), "missing": missing},
        "rules": {"done": bool(rule_tables), "tables": len(rule_tables), "of": len(id_tables) or len(tables)},
        "silver": {"done": passed > 0, "rows": passed},
        "matched": {"done": profiles.exists(), "profiles": profiles.count(),
                    "people": profiles.exclude(person="").values("person").distinct().count()},
    })
