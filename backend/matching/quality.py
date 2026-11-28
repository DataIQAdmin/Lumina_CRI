"""How good a person's golden record is, on the six data quality dimensions (Collibra's list). Saved on each
version as GoldenRecord.dq, so the score of an approved record is the score it was approved with.

Each dimension is 0-100, or None when nothing can be said (one source alone cannot agree or disagree):

- completeness: of the fields a customer record needs (ingestion/fields.py, "needed"), how many have a value.
- validity:     of the person's source rows, how many passed their column rules (the rest were held back).
- accuracy:     of the values held by two or more sources, or corrected, how many are confirmed: an approved
                correction, or another source holds the same value.
- consistency:  of the fields two or more sources hold, how many they all agree on.
- uniqueness:   100 when no possible duplicate of this person waits for review, else 0.
- integrity:    of the identity fields (PAN, Aadhaar, date of birth, CKYC), how many have no conflict between
                sources, and every value still traces back to a source record or an approved correction.

overall: the average of the dimensions that have a score.
"""

from django.db.models import Q

from ingestion.fields import FIELDS as INPUT_FIELDS

from .golden import CRITICAL, FINGERPRINTED
from .models import MatchPair

NEEDED = [f["key"] for f in INPUT_FIELDS if f["needed"]]
IDENTITY = CRITICAL | FINGERPRINTED
DIMENSIONS = ["completeness", "validity", "accuracy", "consistency", "uniqueness", "integrity"]


def _share(good, total):
    return round(100 * good / total) if total else None


def score(rows, profiles, pending_duplicates=None):
    """{dimension: 0-100 or None, "overall": ..., "detail": {...}} for the rows golden.build made from profiles.
    pending_duplicates: whether a possible duplicate waits for review (looked up when not given)."""
    by_field = {r["field"]: r for r in rows}

    needed = [f for f in NEEDED if f in by_field]
    filled = [f for f in needed if by_field[f]["value"]]

    total_rows = sum((p.rows or {}).get("total", 0) for p in profiles)
    clean_rows = sum((p.rows or {}).get("clean", 0) for p in profiles)

    shared = [r for r in rows if r["value"] and (r["others"] or r["correction"])]
    confirmed = [r for r in shared if r["correction"] or any(o["same"] for o in r["others"])]
    compared = [r for r in rows if r["value"] and r["others"]]
    agreed = [r for r in compared if all(o["same"] for o in r["others"])]

    if pending_duplicates is None:
        ids = [p.id for p in profiles]
        pending_duplicates = bool(ids) and MatchPair.objects.filter(
            Q(a_id__in=ids) | Q(b_id__in=ids), status=MatchPair.REVIEW).exists()

    identity = [r for r in rows if r["field"] in IDENTITY and r["value"]]
    traced = all(r["record"] is not None or r["correction"] is not None for r in rows if r["value"])
    sound = [r for r in identity if not r["conflict"]]
    integrity = _share(len(sound), len(identity)) if identity else (100 if traced else 0)
    if not traced and integrity is not None:
        integrity = min(integrity, 50)

    dq = {
        "completeness": _share(len(filled), len(needed)),
        "validity": _share(clean_rows, total_rows),
        "accuracy": _share(len(confirmed), len(shared)),
        "consistency": _share(len(agreed), len(compared)),
        "uniqueness": 0 if pending_duplicates else 100,
        "integrity": integrity,
    }
    scored = [v for v in dq.values() if v is not None]
    dq["overall"] = round(sum(scored) / len(scored)) if scored else None
    dq["detail"] = {
        "missing": [f for f in needed if f not in filled],
        "rows": {"total": total_rows, "clean": clean_rows},
        "unconfirmed": [r["field"] for r in shared if r not in confirmed],
        "disagree": [r["field"] for r in compared if r not in agreed],
        "conflicts": [r["field"] for r in identity if r["conflict"]],
    }
    return dq
