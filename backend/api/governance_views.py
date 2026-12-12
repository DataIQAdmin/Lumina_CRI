"""AI governance: how Lumina's AI is used, read from the audit log (AuditEvent AI_REQUEST and AI_FEEDBACK).

Who asked what, with which model, how fast, which customers were looked at, what was refused, and how people rated
the answers. Read-only, for compliance officers and administrators. Questions are stored with identity numbers
already masked (ai/pii.py), so nothing here shows a full PAN or Aadhaar.
"""

import csv
from collections import Counter, defaultdict
from datetime import timedelta

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from audit.models import AuditEvent

from .permissions import HasRole, requires

GOVERNANCE = [HasRole, requires("view_audit")]
DAYS = (7, 30, 90)
PAGE = 50
# Errors that mean a safety rule stopped the request (ai/guard.py), not that something broke.
BLOCKED_WORDS = ("outside the company network", "redirect", "not a valid http")
AI_PATHS = ("/assistant/", "/regex/", "/rules/")


def _days(request):
    try:
        days = int(request.query_params.get("days") or 30)
    except ValueError:
        days = 30
    return days if days in DAYS else 30


def _since(days):
    return timezone.now() - timedelta(days=days)


def _blocked(detail):
    return any(word in str(detail.get("error") or "").lower() for word in BLOCKED_WORDS)


def _uses_model(detail):
    return not str(detail.get("model") or "").startswith("none")


def _ratings(since):
    """{AI_REQUEST id: (rating, note, when)}: the newest rating of each answer."""
    found = {}
    for event in AuditEvent.objects.filter(action=AuditEvent.AI_FEEDBACK, at__gte=since).order_by("at", "id"):
        found[event.detail.get("event")] = (event.detail.get("rating"), event.detail.get("note", ""), event.at)
    return found


def _model_status():
    from ai.guard import OutsideNetwork, model_url

    base = (settings.LLM_BASE_URL or "").strip()
    internal = None
    if base:
        try:
            model_url("models")
            internal = True
        except OutsideNetwork:
            internal = False
    online = None
    if settings.LLM_ENABLED and internal:
        from django.core.cache import cache

        from ai.client import reachable

        online = cache.get("assistant-model-up")
        if online is None:
            online = reachable()
            cache.set("assistant-model-up", online, 30)
    from urllib.parse import urlparse

    return {"enabled": bool(settings.LLM_ENABLED), "model": settings.LLM_MODEL if settings.LLM_ENABLED else "",
            "host": urlparse(base).hostname or "" if base else "", "internal": internal, "online": online}


@api_view(["GET"])
@permission_classes(GOVERNANCE)
def summary(request):
    """GET /api/governance/?days=30  The whole page in one answer: model status, usage, people, customers looked at,
    refusals, ratings and the rules in force."""
    days = _days(request)
    since = _since(days)
    asked = list(AuditEvent.objects.filter(action=AuditEvent.AI_REQUEST, at__gte=since)
                 .values("id", "at", "actor_name", "role", "detail"))
    ratings = _ratings(since)

    per_day = defaultdict(lambda: {"model": 0, "quick": 0, "errors": 0})
    users = defaultdict(lambda: {"questions": 0, "last": None, "role": ""})
    features, tools, people, models = Counter(), Counter(), Counter(), Counter()
    times, errors, blocked = [], 0, 0
    for a in asked:
        d = a["detail"] or {}
        day = timezone.localtime(a["at"]).date().isoformat()
        ok = d.get("outcome") == "ok"
        if not ok:
            errors += 1
            per_day[day]["errors"] += 1
            blocked += _blocked(d)
        elif _uses_model(d):
            per_day[day]["model"] += 1
        else:
            per_day[day]["quick"] += 1
        u = users[a["actor_name"]]
        u["questions"] += 1
        u["role"] = a["role"]
        u["last"] = max(u["last"], a["at"]) if u["last"] else a["at"]
        features[d.get("feature") or "assistant"] += 1
        models[d.get("model") or "unknown"] += 1
        tools.update(d.get("tools") or [])
        people.update(d.get("people") or [])
        if isinstance(d.get("ms"), (int, float)):
            times.append(d["ms"])

    denied = AuditEvent.objects.filter(action=AuditEvent.DENIED, at__gte=since)
    denied_ai = sum(1 for t in denied.values_list("target", flat=True) if any(p in t for p in AI_PATHS))
    up = sum(1 for r in ratings.values() if r[0] == "up")
    down = [(event_id, r) for event_id, r in ratings.items() if r[0] == "down"]
    questions = {a["id"]: a for a in asked}
    model_used = sum(1 for a in asked if (a["detail"] or {}).get("outcome") == "ok" and _uses_model(a["detail"]))

    start = timezone.localdate() - timedelta(days=days - 1)
    return Response({
        "days": days,
        "model": _model_status(),
        "usage": {
            "questions": len(asked), "model": model_used, "quick": len(asked) - model_used - errors, "errors": errors,
            "avg_ms": round(sum(times) / len(times)) if times else None,
            "slowest_ms": max(times) if times else None,
            "per_day": [{"day": (start + timedelta(days=i)).isoformat(), **per_day[(start + timedelta(days=i)).isoformat()]}
                        for i in range(days)],
            "features": [{"feature": f, "count": n} for f, n in features.most_common()],
            "models": [{"model": m, "count": n} for m, n in models.most_common()],
            "tools": [{"tool": t, "count": n} for t, n in tools.most_common(8)],
        },
        "users": sorted(({"user": name, **u, "last": u["last"].isoformat() if u["last"] else None}
                         for name, u in users.items()), key=lambda u: -u["questions"])[:20],
        "exposure": {
            "customers": len(people),
            "looked_up": sum(people.values()),
            "top": [{"person": p, "count": n} for p, n in people.most_common(5)],
            "blocked": blocked, "denied": denied_ai,
        },
        "quality": {
            "up": up, "down": len(down),
            "latest_down": [{"event": event_id, "note": r[1], "at": r[2].isoformat(),
                             "question": ((questions.get(event_id) or {}).get("detail") or {}).get("question")
                             or ((questions.get(event_id) or {}).get("detail") or {}).get("wish", ""),
                             "user": (questions.get(event_id) or {}).get("actor_name", "")}
                            for event_id, r in sorted(down, key=lambda x: x[1][2], reverse=True)[:5]],
        },
        "policy": [
            "The AI model runs only on our own servers: any model address on the public internet is refused.",
            "The AI only reads Lumina data, as the person asking. It never changes anything.",
            "Every question is recorded here, with identity numbers masked.",
            "AI suggestions, such as a regex, are never applied without a person.",
        ],
    })


def _log_rows(request):
    days = _days(request)
    events = AuditEvent.objects.filter(action=AuditEvent.AI_REQUEST, at__gte=_since(days))
    user = (request.query_params.get("user") or "").strip()
    if user:
        events = events.filter(actor_name=user)
    feature = (request.query_params.get("feature") or "").strip()
    if feature:
        events = events.filter(detail__feature=feature)
    outcome = (request.query_params.get("outcome") or "").strip()
    if outcome in ("ok", "error"):
        events = events.filter(detail__outcome=outcome)
    return events, days


def _row(event, ratings):
    d = event.detail or {}
    rating = ratings.get(event.id)
    return {"id": event.id, "at": event.at.isoformat(), "user": event.actor_name, "role": event.role,
            "feature": d.get("feature", ""), "model": d.get("model", ""),
            "question": d.get("question") or d.get("wish", ""), "tools": d.get("tools") or [],
            "people": d.get("people") or [], "outcome": d.get("outcome", ""), "error": d.get("error", ""),
            "blocked": _blocked(d), "ms": d.get("ms"), "rating": rating[0] if rating else None}


@api_view(["GET"])
@permission_classes(GOVERNANCE)
def log(request):
    """GET /api/governance/log/?days=&user=&feature=&outcome=&page=  Every AI question, newest first, 50 a page.
    &export=csv downloads all of them for an auditor."""
    events, days = _log_rows(request)
    ratings = _ratings(_since(days))
    if request.query_params.get("export") == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="lumina-ai-log-{days}-days.csv"'
        writer = csv.writer(response)
        writer.writerow(["time", "user", "role", "feature", "model", "question", "tools", "customers", "outcome",
                         "error", "ms", "rating"])
        for event in events.iterator():
            r = _row(event, ratings)
            writer.writerow([r["at"], r["user"], r["role"], r["feature"], r["model"], r["question"],
                             " ".join(r["tools"]), " ".join(r["people"]), r["outcome"], r["error"], r["ms"] or "",
                             r["rating"] or ""])
        return response
    try:
        page = max(1, int(request.query_params.get("page") or 1))
    except ValueError:
        page = 1
    total = events.count()
    rows = events[(page - 1) * PAGE:page * PAGE]
    return Response({"total": total, "page": page, "pages": max(1, -(-total // PAGE)),
                     "results": [_row(e, ratings) for e in rows]})
