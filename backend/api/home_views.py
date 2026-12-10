"""Home dashboard API: how many customers reached the golden record, and how many are held back on the way.

Every role sees the home page, so this returns counts and field names only: no customer names, no identity details,
and nothing about connectors (their names, status or settings stay on the admin's Connectors pages).
"""

from collections import Counter
from datetime import date

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from matching.golden_store import LIVE
from matching.models import GoldenRecord, MatchPair, PersonCorrection, Profile
from matching.settings import GOLDEN_LABELS, current
from matching.trust import person_score

from .match_views import _people
from .permissions import HasRole


def _months(today, n=12):
    """The first day of the last n months, oldest first, ending with this month."""
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append(date(y, m, 1))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


@api_view(["GET"])
@permission_classes([HasRole])
def home(request):
    """GET /api/home/  The three places a customer can be held back before the golden layer, and what got through:
      1. rules:    source rows that break a column rule stay out (rows.total - rows.clean on each profile)
      2. matching: pairs of records that may be one person wait for a steward (MatchPair status "review")
      3. approval: golden records not approved yet (newest version a draft)
    Counts only."""
    settings = current()

    # Stage 1: rows from the sources, and the rows held back by their column rules.
    total = clean = 0
    held_fields = Counter()
    people_sources = {}
    profiles = 0
    for person, rows, held, source_id in Profile.objects.values_list("person", "rows", "held", "source_id"):
        profiles += 1
        total += (rows or {}).get("total", 0)
        clean += (rows or {}).get("clean", 0)
        held_fields.update(held or [])
        if person:
            people_sources.setdefault(person, set()).add(source_id)

    # Stage 2: pairs matching could not decide on its own.
    pairs = Counter()
    waiting = set()
    for status, conflicts, a, b in MatchPair.objects.values_list("status", "conflicts", "a__person", "b__person"):
        if status == MatchPair.REVIEW:
            pairs["conflict" if conflicts else "review"] += 1
            waiting.update(x for x in (a, b) if x)
        elif status in (MatchPair.MATCHED, MatchPair.CONFIRMED):
            pairs["matched"] += 1
        else:
            pairs["rejected"] += 1

    # Stage 3: the newest golden record of each person, approved or not yet.
    newest, ever_approved = {}, set()
    for r in GoldenRecord.objects.only("person", "version", "status", "conflicts", "dq", "built_at").order_by(
            "person", "-version"):
        newest.setdefault(r.person, r)
        if r.status in (GoldenRecord.APPROVED, GoldenRecord.STALE):
            ever_approved.add(r.person)
    live = [r for r in newest.values() if r.status in LIVE]
    approved = [r for r in live if r.status == GoldenRecord.APPROVED]
    drafts = [r for r in live if r.status == GoldenRecord.DRAFT]
    floor = settings["quality_min"]
    low = sum(1 for r in drafts if (r.dq or {}).get("overall") is not None and r.dq["overall"] < floor)
    pending = PersonCorrection.objects.filter(status=PersonCorrection.PENDING).values("person").distinct().count()

    # Golden records by the month they last changed, approved against still open.
    months = _months(timezone.localdate())
    by_month = {m: {"approved": 0, "open": 0} for m in months}
    for r in live:
        key = date(r.built_at.year, r.built_at.month, 1)
        if key in by_month:
            by_month[key]["approved" if r.status == GoldenRecord.APPROVED else "open"] += 1

    # Customers by trust band, and by how many sources know them.
    bands = Counter()
    for person, found in _people().items():
        if person:
            bands[person_score(found, settings["bands"])[1] or "Not scored"] += 1
    spread = Counter(min(len(s), 3) for s in people_sources.values())
    quality = [r.dq["overall"] for r in live if (r.dq or {}).get("overall") is not None]

    return Response({
        "customers": len(people_sources),
        "golden": len(live),
        "approved": len(approved),
        "quality": round(sum(quality) / len(quality)) if quality else None,
        "quality_min": floor,
        "funnel": [
            {"key": "rows", "label": "Source rows", "count": total},
            {"key": "clean", "label": "Passed rules", "count": clean},
            {"key": "profiles", "label": "Customer records", "count": profiles},
            {"key": "customers", "label": "Customers", "count": len(people_sources)},
            {"key": "golden", "label": "Golden records", "count": len(live)},
            {"key": "approved", "label": "Approved", "count": len(approved)},
        ],
        "held": {
            "rules": {"rows": total - clean,
                      "fields": [{"field": f, "label": GOLDEN_LABELS.get(f, f), "count": n}
                                 for f, n in held_fields.most_common(5)]},
            "matching": {"review": pairs["review"], "conflict": pairs["conflict"], "customers": len(waiting)},
            "approval": {"draft": len(drafts), "changed": sum(1 for r in drafts if r.person in ever_approved),
                         "conflict": sum(1 for r in drafts if r.conflicts > 0), "quality": low,
                         "corrections": pending},
        },
        "pairs": {"matched": pairs["matched"], "review": pairs["review"] + pairs["conflict"],
                  "rejected": pairs["rejected"]},
        "bands": [{"band": b, "count": bands.get(b, 0)} for b in ("High", "Good", "Review", "Low", "Not scored")],
        "sources": [{"sources": k, "count": spread.get(k, 0)} for k in (1, 2, 3)],
        "months": [{"month": m.isoformat(), **by_month[m]} for m in months],
    })
