"""Customer breakdown and the "super filter": every visible customer described by a few facts (trust band, KYC
status, country, residency, KYC risk, source systems, gender, age band), counted by one of them and filtered by
any mix of them. Values of one fact are alternatives (OR); different facts must all hold (AND).

Counts only: no names or numbers leave here. KYC risk is shown only to roles that may see compliance details.

Counts people: the golden records built by matching (matching/), one per customer ID.
"""

from collections import Counter
from datetime import date

from accounts.roles import can
from compliance.models import KycRecord
from compliance.services import today
from matching.golden_store import LIVE, pan_hashes
from matching.models import GoldenRecord, GoldenValue, Profile
from matching.settings import current as matching_settings
from matching.trust import person_score

UNKNOWN = "unknown"
DIMENSIONS = [
    ("score", "Trust score"), ("kyc", "KYC status"), ("country", "Country"), ("residency", "Residency"),
    ("risk", "KYC risk"), ("source", "Source system"), ("gender", "Gender"), ("age", "Age"),
]
# Fixed order and labels for facts with a known set of values; country and source come from the data.
ORDER = {
    # Trust bands of people (matching/trust.py).
    "score": [("high", "High"), ("good", "Good"), ("review", "Review"), ("low", "Low (quarantine)"), ("none", "No score")],
    "kyc": [("verified", "Verified"), ("due_soon", "Due soon"), ("overdue", "Overdue"), ("no_record", "No KYC record")],
    "residency": [("Resident", "Resident"), ("NRI", "NRI"), ("Foreign national", "Foreign national"),
                  (UNKNOWN, "Not known")],
    "risk": [("low", "Low"), ("medium", "Medium"), ("high", "High"), ("no_record", "No KYC record")],
    "gender": [("Male", "Male"), ("Female", "Female"), ("Other", "Other"), (UNKNOWN, "Not known")],
    "age": [("under_25", "Under 25"), ("25_39", "25 to 39"), ("40_59", "40 to 59"), ("60_plus", "60 and over"),
            (UNKNOWN, "Not known")],
}
TOP_COUNTRIES = 8


def _age(dob, on):
    try:
        born = date.fromisoformat(dob)
    except (TypeError, ValueError):
        return UNKNOWN
    years = on.year - born.year - ((on.month, on.day) < (born.month, born.day))
    if years < 0:
        return UNKNOWN
    return "under_25" if years < 25 else "25_39" if years < 40 else "40_59" if years < 60 else "60_plus"


def dimensions_for(user):
    return [(k, label) for k, label in DIMENSIONS if k != "risk" or can(user, "view_compliance")]


def people_facts():
    """[{id, score, kyc, country, residency, risk, source: {codes}, gender, age}] for every person matching built,
    from their saved golden record, plus {source code: name}. id is the customer ID, e.g. "C-10001"."""
    on = today()
    bands = matching_settings()["bands"]
    profiles, names = {}, {}
    for p in Profile.objects.select_related("source").filter(source__enabled=True).exclude(person=""):
        profiles.setdefault(p.person, []).append(p)
        names[p.source.code] = p.source.name
    golden = {}
    live = GoldenRecord.objects.filter(person__in=profiles, status__in=LIVE)
    for v in GoldenValue.objects.filter(record__in=live, field__in=["country", "residency", "gender", "dob"]
                                        ).values("record__person", "field", "value"):
        golden.setdefault(v["record__person"], {})[v["field"]] = v["value"]
    kyc = {k.pan_hash: k for k in KycRecord.objects.all()}
    pans = pan_hashes(profiles)

    facts = []
    for person, mine in profiles.items():
        values = golden.get(person, {})
        _, band, _ = person_score(mine, bands)
        pan = pans.get(person, "")
        record = kyc.get(pan) if pan else None
        facts.append({
            "id": person,
            "score": band.lower() if band else "none",
            "kyc": record.status(on) if record else "no_record",
            "risk": record.risk if record else "no_record",
            "country": _country(values.get("country")) or UNKNOWN,
            "residency": _residency(values.get("residency")) or UNKNOWN,
            "gender": _gender(values.get("gender")) or UNKNOWN,
            "age": _age(_iso(values.get("dob")), on),
            "source": {p.source.code for p in mine},
        })
    return facts, names


def _country(value):
    from ingestion.places import clean_country

    return clean_country(value) if value else ""


def _residency(value):
    from ingestion.places import clean_residency

    return clean_residency(value) if value else ""


def _gender(value):
    first = (value or "").strip().lower()[:1]
    return {"m": "Male", "f": "Female", "o": "Other", "t": "Other"}.get(first, "")


def _iso(value):
    from matching.normalize import day

    return day(value) if value else None


def wanted_filters(params, user):
    """{fact: {values}} from ?score=low&country=India&country=Singapore. 'band' is the older name for score."""
    allowed = {k for k, _ in dimensions_for(user)}
    wanted = {}
    for key in allowed:
        values = set(params.getlist(key))
        if key == "score":
            values |= set(params.getlist("band"))
        values.discard("")
        if values:
            wanted[key] = values
    return wanted


def matches(fact, wanted):
    for key, values in wanted.items():
        if key == "source":
            if not fact["source"] & values:
                return False
        elif fact[key] not in values:
            return False
    return True


def _groups(facts, by, names, order=None):
    counts = Counter()
    for f in facts:
        if by == "source":
            counts.update(f["source"] or {UNKNOWN})
        else:
            counts[f[by]] += 1
    order = order or ORDER
    if by in order:
        return [{"key": k, "label": label, "count": counts.get(k, 0)} for k, label in order[by]]
    if by == "source":
        return sorted(({"key": k, "label": names.get(k, "No source"), "count": n} for k, n in counts.items()),
                      key=lambda g: (-g["count"], g["label"]))
    # Country: the biggest few by name, then everything else together, then customers with no country.
    known = sorted(((k, n) for k, n in counts.items() if k != UNKNOWN), key=lambda kv: (-kv[1], kv[0]))
    groups = [{"key": k, "label": k, "count": n} for k, n in known[:TOP_COUNTRIES]]
    rest = known[TOP_COUNTRIES:]
    if rest:
        groups.append({"key": "__other", "label": f"Other ({len(rest)} countries)", "count": sum(n for _, n in rest),
                       "members": [k for k, _ in rest]})
    if counts.get(UNKNOWN):
        groups.append({"key": UNKNOWN, "label": "Not known", "count": counts[UNKNOWN]})
    return groups


def breakdown(params, user):
    dims = dimensions_for(user)
    by = params.get("by") or "score"
    if by not in {k for k, _ in dims}:
        by = "score"
    facts, names = people_facts()
    wanted = wanted_filters(params, user)
    chosen = [f for f in facts if matches(f, wanted)]
    total = len(chosen)
    groups = _groups(chosen, by, names)
    for g in groups:
        g["share"] = round(100 * g["count"] / total, 1) if total else 0
    # Every value each fact takes across all customers, for the filter menus (counts before filtering).
    options = {key: [{k: g[k] for k in ("key", "label", "count", "members") if k in g}
                     for g in _groups(facts, key, names) if g["count"]]
               for key, _ in dims}
    return {
        "by": by,
        "total": total,
        "all": len(facts),
        "groups": groups,
        "filters": {k: sorted(v) for k, v in wanted.items()},
        "dimensions": [{"key": k, "label": label} for k, label in dims],
        "options": options,
    }
