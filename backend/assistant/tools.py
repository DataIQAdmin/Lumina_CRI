"""What the assistant may look up. Read-only, and always as the person asking.

Each tool reuses the code behind an existing screen, so the model sees exactly what that person would see there:
masked contact details without view_pii, no AML risk, politically exposed person flags or sanctions without
view_compliance (the briefing and _compliance already apply those rules). A tool whose capability the person
lacks is not offered to the model at all. Nothing here writes to the database.
"""

import json
import re

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from accounts.roles import can

MAX_RESULT_CHARS = 3500  # what one tool may hand back to the model: it reads every character, slowly on a CPU
MAX_FOUND = 5
MAX_TABLES = 30
MAX_LISTED = 10  # customers named in one list
MAX_SEARCH = 50  # people read for one search; more means the query is too vague


class Tool:
    def __init__(self, name, description, parameters, run, capability=None):
        self.name, self.description, self.parameters, self.run, self.capability = (
            name, description, parameters, run, capability)

    def schema(self):
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.parameters}}


def _person_arg(description="The customer ID, like C-10023 (from find_customer)."):
    return {"type": "object", "properties": {"person": {"type": "string", "description": description}},
            "required": ["person"]}


def _known(person):
    from matching.models import Profile

    from . import rawview

    if person and not rawview.built():
        return person in rawview.records()
    return bool(person) and Profile.objects.filter(person=person).exists()


# ---------- the tools ----------

MAX_ROWS = 5  # source rows shown per answer


def _labels():
    from matching.golden import FIELDS

    return {field: label for field, label, _ in FIELDS} | {"updated_at": "Last updated"}


LABELS = _labels()


def masked(field, value):
    """accounts.masking.mask, but a date of birth in any shape (22-11-1977, 15-AUG-1998) first becomes ISO, so only
    the year shows: 1977-••-••."""
    from accounts.masking import mask

    value = str(value)
    if field == "dob":
        from matching.normalize import day

        value = day(value) or (re.findall(r"(?:19|20)\d\d", value) or ["••••"])[-1]
    return mask(field, value)


def source_rows(user, text="", keys=None, limit=MAX_ROWS):
    """Rows exactly as each source system sent them (database tables, CSV and JSON files alike), found by any text
    in them or by the customer's record keys: [{source, table, customer_id, record_key, values: {column: value}}].
    Identity numbers are stored masked; mobile, email and date of birth are masked too for roles without
    view_pii. Used when the cleaned records are empty, e.g. before any data rule is applied."""
    from ingestion.models import FieldMap, RawRow, RawTable
    from matching.models import Profile

    pii = can(user, "view_pii")
    keys = {str(k) for k in keys or [] if k}
    tables = list(RawTable.objects.select_related("source").filter(source__enabled=True))
    out = []
    for table in tables:
        fields = {column: field for field, column in FieldMap.objects.filter(source=table.source, table=table.name)
                  .values_list("field", "column")}
        id_column = next((c for c, f in fields.items() if f == "customer_id"), None)
        at = table.columns.index(id_column) if id_column in (table.columns or []) else None
        rows = RawRow.objects.filter(table=table).order_by("position")
        if text:
            rows = rows.filter(values__icontains=text)  # searched in the database, not in Python
        elif keys:
            if at is None:
                continue
            from functools import reduce
            from operator import or_

            from django.db.models import Q

            rows = rows.filter(reduce(or_, (Q(values__contains=[k]) for k in sorted(keys)[:20])))
        else:
            continue
        for values in rows.values_list("values", flat=True)[:200]:
            key = str(values[at]) if at is not None and at < len(values) else ""
            if keys and key not in keys:
                continue
            shown = {}
            for column, value in zip(table.columns, values):
                if value in (None, "") or column.startswith("_") or fields.get(column) == "customer_id":
                    continue
                # A mapped column is shown under Lumina's own label ("Mobile"), others under the source's name.
                label = LABELS.get(fields.get(column, ""), column)
                shown[label] = value if pii else masked(fields.get(column, ""), value)
            out.append({"source": table.source.name, "table": table.name, "record_key": key, "values": shown})
            if len(out) >= limit:
                break
        if len(out) >= limit:
            break
    found = {(r["source"], r["record_key"]) for r in out if r["record_key"]}
    if found:
        people = {(source, key): person for source, key, person in Profile.objects.filter(
            key__in=[k for _, k in found]).values_list("source__name", "key", "person")}
        for r in out:
            r["customer_id"] = people.get((r["source"], r["record_key"]), "")
    return out


def search_source_data(user, text):
    """Any text (a name, email, mobile, city, record ID) searched in every source system's rows as sent."""
    text = str(text or "").strip()
    if len(text) < 3:
        return {"error": "Give at least 3 characters to search for."}
    rows = source_rows(user, text=text)
    return {"rows": rows, "customers": [{"person": r["customer_id"]} for r in rows if r.get("customer_id")],
            "note": "" if rows else f"Nothing in the source data contains '{text}'."}


def find_customer(user, query):
    """People whose customer ID or a source record key is the query, or whose name contains it: at most 5, best
    trust first. Searched in the database with indexes (matching migration 0008), so it stays fast with millions of
    customers."""
    from django.db.models import Q
    from django.db.models.fields.json import KeyTextTransform
    from django.db.models.functions import Upper

    from api.match_views import _person
    from matching.models import Profile

    from . import rawview

    query = str(query or "").strip()
    if len(query) < 2:
        return {"error": "Give at least 2 letters of a name or an ID."}
    if not rawview.built():  # before matching: search the rows the sources sent
        found, total = rawview.find(query, MAX_FOUND)
        return {"customers": found, "note": "Many customers match. Ask for a fuller name or a customer ID."
                if total > MAX_FOUND else ""}
    match = Q(person__iexact=query) | Q(key__iexact=query)
    if len(query) >= 3 and not re.fullmatch(r"[A-Za-z]-?\d+", query):  # a name, not an ID
        match |= Q(name_upper__contains=query.upper())
    people = (Profile.objects.exclude(person="").annotate(name_upper=Upper(KeyTextTransform("name", "values")))
              .filter(match).order_by().values_list("person", flat=True).distinct())
    shown = list(people[:MAX_SEARCH])
    profiles = {}
    for p in Profile.objects.select_related("source").filter(person__in=shown).order_by("-trust"):
        profiles.setdefault(p.person, []).append(p)
    found = []
    for person, mine in profiles.items():
        row = _person(person, mine, False)
        found.append({"person": person, "name": row["name"], "trust_score": row["score"], "band": row["band"],
                      "sources": [s["source"] for s in row["sources"]]})
    found.sort(key=lambda x: (-(x["trust_score"] or 0), x["name"]))
    if not found and len(query) >= 3:
        # The cleaned records may not hold the name yet (no data rule applied): look in the rows as sent.
        rows = source_rows(user, text=query)
        seen = set()
        for r in rows:
            person = r.get("customer_id")
            if not person or person in seen:
                continue
            seen.add(person)
            name = next((v for c, v in r["values"].items() if query.lower() in str(v).lower()), "")
            found.append({"person": person, "name": name, "found_in": f"{r['source']} ({r['table']}), as sent"})
    more = len(shown) >= MAX_SEARCH
    return {"customers": found[:MAX_FOUND],
            "note": "Many customers match. Ask for a fuller name or a customer ID." if more or len(found) > MAX_FOUND
            else ""}


def get_customer(user, person):
    """One customer's golden record, trust score, data quality, KYC and consent, as the customer page shows them."""
    from api.match_views import _compliance, _golden_json, _person
    from matching import golden_store
    from matching.models import GoldenRecord, Profile

    from . import rawview

    if not rawview.built():  # before matching: the rows the sources sent, as they are
        if person not in rawview.records():
            return {"error": f"No customer {person}."}
        return {"name": rawview.names([person]).get(person, ""), "score": None, "band": "",
                "golden_record": "Not built yet: matching has not run for this bank.",
                "kyc_and_consent": rawview.kyc(person), "source_rows": rawview.rows_of(user, person),
                **({} if can(user, "view_pii") else {"note": "Contact details are hidden for your role."})}
    found = list(Profile.objects.select_related("source").filter(person=person).order_by("-trust"))
    if not found:
        return {"error": f"No customer {person}."}
    pii = can(user, "view_pii")
    out = _person(person, found, pii)
    newest = golden_store.latest(person)
    if newest is not None and newest.status != GoldenRecord.RETIRED:  # read-only: never build one here
        out["golden_record"] = [
            {"field": g["label"], "value": g["value"], "from": (g["record"] or {}).get("source", ""),
             "sources_disagree": bool(g["conflict"])} for g in _golden_json(newest, pii)]
        out["golden_status"] = newest.status
        out["data_quality"] = newest.dq
    else:
        out["golden_record"] = "Not built yet. A data steward can open the customer page to build it."
    out["kyc_and_consent"] = _compliance(person, user)
    # The rows each source sent for this customer: the details when the cleaned record is still empty.
    out["source_rows"] = source_rows(user, keys=[p.key for p in found])
    if not pii:
        out["note"] = "Contact details are hidden for your role."
    return out


def get_briefing(user, person):
    """The "Before you speak" briefing: open complaints and follow-ups, products, KYC, consent, things to check."""
    from interactions.briefing import PersonSubject, build_briefing

    if not _known(person):
        return {"error": f"No customer {person}."}
    return build_briefing(PersonSubject(person), user)


def count_customers(user, group_by, filter_by="", filter_value=""):
    """How many customers fall in each group (trust band, KYC status, country, residency, KYC risk, source system,
    gender, age band), optionally only those with one fact. Counts only, from the same facts as the customer
    breakdown screen; KYC risk only for roles that may see compliance details."""
    from collections import Counter

    from api.breakdown import ORDER, dimensions_for, people_facts

    allowed = dict(dimensions_for(user))
    if group_by not in allowed:
        return {"error": f"group_by must be one of: {', '.join(allowed)}."}
    if filter_by and filter_by not in allowed:
        return {"error": f"filter_by must be one of: {', '.join(allowed)}."}
    facts, names = _facts()
    wanted = str(filter_value or "").strip().lower().replace(" ", "_")

    def has(fact, key):
        value = fact[key]
        if isinstance(value, set):
            return wanted in {v.lower() for v in value} | {names.get(v, v).lower().replace(" ", "_") for v in value}
        return str(value).lower() == wanted

    if filter_by:
        facts = [f for f in facts if has(f, filter_by)]
    counted = Counter()
    for f in facts:
        value = f[group_by]
        for v in (value if isinstance(value, set) else [value]):
            counted[names.get(v, v) if group_by == "source" else v] += 1
    labels = dict(ORDER.get(group_by, []))
    return {"customers": len(facts), "grouped_by": allowed[group_by],
            "filter": f"{allowed[filter_by]} = {filter_value}" if filter_by else "",
            "counts": [{"group": labels.get(k, k), "customers": n} for k, n in counted.most_common()]}


SHARED = {"pan": "PAN", "aadhaar": "Aadhaar", "email": "email", "mobile": "mobile"}


def _facts():
    """api.breakdown.people_facts(), or the same from the raw rows before matching has run."""
    from api.breakdown import people_facts

    from . import rawview

    return people_facts() if rawview.built() else rawview.facts()


def same_person_several_ids():
    """[{customers: [ids], shared: [what they share]}]: different customer IDs whose source rows share a PAN or
    Aadhaar (compared by fingerprint, never the number), an email or a mobile number. Likely one person counted
    twice, i.e. a duplicate for a data steward to merge."""
    from ingestion.models import FieldMap, RawRow, RawTable
    from matching.models import Profile

    from . import rawview

    if not rawview.built():
        return rawview.same_person_groups()
    owners = {(s, k): p for s, k, p in Profile.objects.exclude(person="").values_list("source_id", "key", "person")}
    holders = {}
    for table in RawTable.objects.filter(source__enabled=True):
        fields = dict(FieldMap.objects.filter(source_id=table.source_id, table=table.name).values_list("field", "column"))
        cols = table.columns or []
        if fields.get("customer_id") not in cols:
            continue
        id_at = cols.index(fields["customer_id"])
        at = {f: (fields[f], cols.index(fields[f])) for f in SHARED if fields.get(f) in cols}
        if not at:
            continue
        for row, protected in RawRow.objects.filter(table=table).values_list("values", "protected").iterator():
            person = owners.get((table.source_id, str(row[id_at])))
            if not person:
                continue
            for field, (column, i) in at.items():
                raw = row[i] if i < len(row) else ""
                if field in ("pan", "aadhaar"):
                    value = ((protected or {}).get(column) or [None, ""])[1]  # fingerprint of the real number
                elif field == "mobile":
                    value = re.sub(r"\D", "", str(raw or ""))[-10:]
                    value = value if len(value) == 10 else ""
                else:
                    value = str(raw or "").strip().lower()
                if value:
                    holders.setdefault((field, value), set()).add(person)
    groups = {}
    for (field, _), people in holders.items():
        if len(people) > 1:
            groups.setdefault(tuple(sorted(people)), set()).add(SHARED[field])
    return [{"customers": list(people), "shared": sorted(shared)} for people, shared in sorted(groups.items())]


def customers_with_several(user):
    """Customers who hold more than one open account or product (dual accounts), and customers found in more than
    one source record (the same person in several systems, or twice in one). Counted in the database; the first
    few of each are listed with their customer IDs and names, never account numbers or balances."""
    from django.db.models import Count, OuterRef, Subquery

    from api.match_views import _people
    from matching.models import Profile
    from products.models import CLOSED, DEPOSITS, Holding

    owner = Profile.objects.filter(source_id=OuterRef("source_id"), key=OuterRef("customer_ref")).values("person")[:1]
    held = (Holding.objects.exclude(status=CLOSED).annotate(person=Subquery(owner)).exclude(person__isnull=True)
            .exclude(person="").order_by())
    products = held.values("person").annotate(n=Count("id")).filter(n__gt=1)
    deposits = held.filter(product_type__in=DEPOSITS).values("person").annotate(n=Count("id")).filter(n__gt=1)
    records = (Profile.objects.exclude(person="").order_by().values("person")
               .annotate(n=Count("id"), systems=Count("source", distinct=True)).filter(n__gt=1))
    names = {}

    def first(rows):
        rows = list(rows.order_by("-n", "person")[:MAX_LISTED])
        if rows and not names:
            names.update({p: (v[0].values.get("name", "") if v else "") for p, v in _people().items()})
        return [{"person": r["person"], "name": names.get(r["person"], ""), "count": r["n"],
                 **({"systems": r["systems"]} if "systems" in r else {})} for r in rows]

    return {
        "customers_with_2_or_more_open_products": {"count": products.count(), "first": first(products)},
        "customers_with_2_or_more_deposit_accounts": {"count": deposits.count(), "first": first(deposits),
                                                      "note": "Savings, current and fixed or recurring deposits."},
        "customers_with_2_or_more_source_records": {"count": records.count(), "first": first(records),
                                                    "note": "systems: in how many different source systems."},
        "products_loaded": Holding.objects.exists(),
        "same_person_under_several_customer_ids": _several_ids_listed(),
    }


def _several_ids_listed():
    groups = same_person_several_ids()
    names = _names([p for g in groups[:MAX_LISTED] for p in g["customers"]])
    return {"count": len(groups), "note": "Different customer IDs sharing a PAN, Aadhaar, email or mobile: likely "
                                          "one person counted twice. A data steward can merge them in Matching.",
            "first": [{"customers": [{"person": p, "name": names.get(p, "")} for p in g["customers"]],
                       "shared": g["shared"]} for g in groups[:MAX_LISTED]]}


def _names(people):
    """{person: name} for a few customers: from their cleaned records, else from the rows their sources sent."""
    from ingestion.models import FieldMap, RawRow
    from matching.models import Profile

    from . import rawview

    if not rawview.built():
        return rawview.names(people)
    names, keys = {}, {}
    for person, source, key, values in (Profile.objects.filter(person__in=list(people)).order_by("-trust")
                                        .values_list("person", "source_id", "key", "values")):
        if (values or {}).get("name") and not names.get(person):
            names[person] = values["name"]
        keys[(source, key)] = person
    missing = {k: p for k, p in keys.items() if not names.get(p)}
    for (source, key), person in missing.items():
        for table, column, id_column in _name_columns(source):
            row = RawRow.objects.filter(table_id=table, values__contains=[key]).values_list("values", flat=True).first()
            if row and column < len(row) and id_column < len(row) and str(row[id_column]) == key and row[column]:
                names[person] = row[column]
                break
    return names


def _name_columns(source):
    """[(table id, name column index, customer ID column index)] of a source's mapped tables."""
    from ingestion.models import FieldMap, RawTable

    out = []
    for table in RawTable.objects.filter(source_id=source):
        fields = dict(FieldMap.objects.filter(source_id=source, table=table.name).values_list("field", "column"))
        cols = table.columns or []
        if fields.get("name") in cols and fields.get("customer_id") in cols:
            out.append((table.id, cols.index(fields["name"]), cols.index(fields["customer_id"])))
    return out


PLACE_FIELDS = ["address", "perm_address", "city", "state", "pincode"]


def field_values(wanted):
    """{person: {field: value}} of the wanted fields for every customer: from the golden record, else their best
    cleaned source record, else the rows their sources sent (before any data rule is applied, only those exist)."""
    from ingestion.models import FieldMap, RawRow, RawTable
    from matching.golden_store import LIVE
    from matching.models import GoldenValue, Profile

    from . import rawview

    if not rawview.built():
        return rawview.field_values(wanted)
    wanted = list(wanted)
    values = {}
    for person, field, value in (GoldenValue.objects.filter(record__status__in=LIVE, field__in=wanted)
                                 .exclude(value="").values_list("record__person", "field", "value")):
        values.setdefault(person, {})[field] = value
    for person, profile in Profile.objects.exclude(person="").order_by("-trust").values_list("person", "values"):
        mine = values.setdefault(person, {})
        for field in wanted:
            if not mine.get(field) and (profile or {}).get(field):
                mine[field] = profile[field]
    owners = {(source, key): person for source, key, person in
              Profile.objects.exclude(person="").values_list("source_id", "key", "person")}
    for table in RawTable.objects.filter(source__enabled=True):
        fields = dict(FieldMap.objects.filter(source_id=table.source_id, table=table.name).values_list("field", "column"))
        at = {f: table.columns.index(c) for f, c in fields.items()
              if (f in wanted or f == "customer_id") and c in (table.columns or [])}
        if "customer_id" not in at or len(at) < 2:
            continue
        for row in RawRow.objects.filter(table=table).values_list("values", flat=True).iterator():
            person = owners.get((table.source_id, str(row[at["customer_id"]])))
            if not person:
                continue
            mine = values.setdefault(person, {})
            for field, i in at.items():
                if field != "customer_id" and not mine.get(field) and i < len(row) and row[i]:
                    mine[field] = row[i]
    return values


def _places():
    """{person: place} for every customer (assistant/places.py)."""
    from .places import place_of

    return {person: place_of(v) for person, v in field_values(PLACE_FIELDS).items()}


MEASURES = ["age", "trust_score"]
GROUPS = ["state", "city", "source", "gender", "kyc", "trust_band", "residency", "country", "none"]


def customer_average(user, measure, group_by="none"):
    """Average age or trust score of customers, overall or per state, city, source system, gender, KYC status, trust
    band, residency or country. Ages come from date of birth; customers without one are counted apart."""
    from collections import defaultdict
    from datetime import date

    from api.breakdown import people_facts
    from compliance.services import today
    from matching.models import Profile
    from matching.normalize import day
    from matching.settings import current
    from matching.trust import person_score

    measure, group_by = str(measure or "").strip().lower(), str(group_by or "none").strip().lower()
    if measure not in MEASURES:
        return {"error": f"measure must be one of: {', '.join(MEASURES)}."}
    if group_by not in GROUPS:
        return {"error": f"group_by must be one of: {', '.join(GROUPS)}."}
    facts, source_names = _facts()
    people = {f["id"]: f for f in facts}
    if measure == "age":
        on = today()
        numbers = {}
        for person, v in field_values(["dob"]).items():
            try:
                born = date.fromisoformat(day(v.get("dob")) or "")
            except (TypeError, ValueError):
                continue
            years = on.year - born.year - ((on.month, on.day) < (born.month, born.day))
            if 0 <= years < 120:
                numbers[person] = years
    else:
        bands, mine = current()["bands"], {}
        for profile in Profile.objects.exclude(person=""):
            mine.setdefault(profile.person, []).append(profile)
        numbers = {p: score for p, v in mine.items() if (score := person_score(v, bands)[0]) is not None}
    places = _places() if group_by in ("state", "city") else {}

    def groups_of(person):
        if group_by == "none":
            return ["All customers"]
        if group_by in ("state", "city"):
            return [places.get(person, {}).get(group_by) or "Not known"]
        f = people.get(person, {})
        if group_by == "source":
            return [source_names.get(code, code) for code in f.get("source", [])] or ["Not known"]
        key = {"trust_band": "score"}.get(group_by, group_by)
        return [str(f.get(key) or "Not known").replace("_", " ")]

    totals, counts, without = defaultdict(float), defaultdict(int), defaultdict(int)
    for person in people:
        for group in groups_of(person):
            if person in numbers:
                totals[group] += numbers[person]
                counts[group] += 1
            else:
                without[group] += 1
    rows = [{"group": g, "average": round(totals[g] / counts[g], 1), "customers": counts[g],
             **({"without_value": without[g]} if without[g] else {})}
            for g in sorted(counts, key=lambda g: (-counts[g], g))]
    rows += [{"group": g, "average": None, "customers": 0, "without_value": n} for g, n in without.items() if g not in counts]
    overall = [numbers[p] for p in people if p in numbers]
    return {"measure": measure, "grouped_by": group_by,
            "overall_average": round(sum(overall) / len(overall), 1) if overall else None,
            "groups": rows[:40], "note": "" if overall else f"No customer has a {measure.replace('_', ' ')} on record."}


def customer_totals(user):
    """How many customers Lumina holds: in total, per trust band, per source system, and how many golden records
    are approved. Counts only."""
    from collections import Counter

    from django.db.models import Count

    from api.match_views import _people
    from matching.golden_store import LIVE
    from matching.models import GoldenRecord, Profile
    from matching.settings import current
    from matching.trust import person_score

    from . import rawview

    if not rawview.built():
        return rawview.totals()
    groups = _people()
    bands = current()["bands"]
    banded = Counter(person_score(v, bands)[1] or "No score" for v in groups.values())
    per_source = (Profile.objects.exclude(person="").order_by().values("source__name")
                  .annotate(n=Count("person", distinct=True)))
    golden = Counter(GoldenRecord.objects.filter(status__in=LIVE).values_list("status", flat=True))
    return {"customers": len(groups), "source_records": Profile.objects.exclude(person="").count(),
            "by_trust_band": dict(banded.most_common()),
            "by_source_system": {r["source__name"]: r["n"] for r in per_source},
            "golden_records": {"approved": golden.get(GoldenRecord.APPROVED, 0), "draft": golden.get(GoldenRecord.DRAFT, 0)}}


def customers_by_activity(user):
    """How many customers are active, dormant, overdue or closed, judged by their accounts and products: active
    means at least one active product; dormant means products but none active or overdue; closed means every
    product closed. Customers with no product loaded are counted apart."""
    from django.db.models import OuterRef, Subquery

    from matching.models import Profile
    from products.models import ACTIVE, CLOSED, DORMANT, OVERDUE, Holding

    from . import rawview

    if not rawview.built():
        return rawview.activity()
    owner = Profile.objects.filter(source_id=OuterRef("source_id"), key=OuterRef("customer_ref")).values("person")[:1]
    statuses = {}
    for person, state in (Holding.objects.annotate(person=Subquery(owner)).exclude(person__isnull=True)
                          .exclude(person="").order_by().values_list("person", "status")):
        statuses.setdefault(person, set()).add(state)
    everyone = set(Profile.objects.exclude(person="").values_list("person", flat=True))
    counts = {"active": 0, "with_overdue_product": 0, "dormant": 0, "closed": 0}
    for found in statuses.values():
        if ACTIVE in found:
            counts["active"] += 1
        if OVERDUE in found:
            counts["with_overdue_product"] += 1
        if not found & {ACTIVE, OVERDUE}:
            counts["closed" if found == {CLOSED} else "dormant"] += 1
    return {"customers": len(everyone), **counts, "no_products_loaded": len(everyone - set(statuses)),
            "note": "" if statuses else "No accounts or products are loaded from the source systems yet, so "
                                        "activity cannot be told. Connect a source that sends accounts."}


def _holdings():
    """{person: [(status, product_type)]} of every product linked to a customer."""
    from django.db.models import OuterRef, Subquery

    from matching.models import Profile
    from products.models import ACTIVE, CLOSED, DORMANT, OVERDUE, Holding

    from . import rawview

    if not rawview.built():  # from the account and card rows the sources sent
        word = {"active": ACTIVE, "closed": CLOSED, "dormant": DORMANT, "overdue": OVERDUE}
        return {p: [(word[s], "") for s in found] for p, found in rawview.holdings().items()}
    owner = Profile.objects.filter(source_id=OuterRef("source_id"), key=OuterRef("customer_ref")).values("person")[:1]
    out = {}
    for person, state, kind in (Holding.objects.annotate(person=Subquery(owner)).exclude(person__isnull=True)
                                .exclude(person="").order_by().values_list("person", "status", "product_type")):
        out.setdefault(person, []).append((state, kind))
    return out


def _activity_of(held):
    """active, dormant, closed or no_products, from a customer's [(status, product_type)]."""
    from products.models import ACTIVE, CLOSED, OVERDUE

    found = {state for state, _ in held}
    if not found:
        return "no_products"
    if found & {ACTIVE, OVERDUE}:
        return "active"
    return "closed" if found == {CLOSED} else "dormant"


FILTERS = {  # kept short: the model reads this list before every answer
    "state": "e.g. AP, Tamil Nadu",
    "city": "e.g. Pune",
    "activity": "active|dormant|closed|no_products",
    "has_overdue_product": "true if an overdue loan/card",
    "product": "savings|current|deposit|home_loan|personal_loan|vehicle_loan|loan|credit_card",
    "kyc": "verified|due_soon|overdue|no_record",
    "trust_band": "high|good|review|low|none",
    "trust_below": "score 0-100",
    "trust_above": "score 0-100",
    "source": "system name, e.g. Salesforce",
    "gender": "Male|Female|Other",
    "age": "under_25|25_39|40_59|60_plus",
    "residency": "Resident|NRI|Foreign national",
    "country": "e.g. India",
    "kyc_risk": "low|medium|high",
}


MAX_PAGE = 100  # most customers one "show all" answer lists


def find_customers(user, _skip=0, _show=MAX_LISTED, **filters):
    """Customers matching every filter given (AND), counted in one go, with the first few listed. Each filter is
    one condition; see FILTERS. Unknown filters are reported, not ignored silently. _skip and _show page through
    the list for "show more" in chat; the model is not offered them."""
    _skip, _show = max(0, int(_skip or 0)), max(1, min(int(_show or MAX_LISTED), MAX_PAGE))
    from api.breakdown import people_facts
    from matching.models import Profile
    from matching.settings import current
    from matching.trust import person_score

    from .places import match

    # Arguments arrive as text (run() turns them to strings); an empty or null one means "not asked for".
    given = {k: str(v).strip() for k, v in filters.items()
             if str(v).strip().lower() not in ("", "null", "any", "all") and (str(v) != "None" or k == "trust_band")}
    if "has_overdue_product" in given:
        if given["has_overdue_product"].lower() in ("true", "1", "yes"):
            given["has_overdue_product"] = True
        else:
            del given["has_overdue_product"]
    if not given:
        return {"error": f"Give at least one filter. Filters: {', '.join(FILTERS)}. For plain totals use "
                         "customer_totals."}
    unknown = sorted(set(given) - set(FILTERS))
    if unknown:
        return {"error": f"Unknown filter(s): {', '.join(unknown)}. Use: {', '.join(FILTERS)}."}
    if "kyc_risk" in given and not can(user, "view_compliance"):
        return {"error": "Your role cannot filter by KYC risk."}
    facts, source_names = _facts()
    people = {f["id"]: f for f in facts}
    applied = []

    def keep(test, label):
        nonlocal people
        people = {p: f for p, f in people.items() if test(p, f)}
        applied.append(label)

    def same(a, b):
        return str(a or "").strip().lower().replace(" ", "_") == str(b or "").strip().lower().replace(" ", "_")

    if "state" in given or "city" in given:
        places = _places()
        if "state" in given:
            kind, name = match(given["state"])
            if kind == "state":
                keep(lambda p, f: places.get(p, {}).get("state") == name, f"state = {name}")
            else:
                keep(lambda p, f: re.search(rf"\b{re.escape(name.lower())}\b", places.get(p, {}).get("text", "")), f"city = {name}")
        if "city" in given:
            city = str(given["city"]).strip().lower()
            keep(lambda p, f: re.search(rf"\b{re.escape(city)}\b", places.get(p, {}).get("text", "")), f"city = {given['city']}")
    if {"activity", "has_overdue_product", "product"} & set(given):
        held = _holdings()
        if "activity" in given:
            keep(lambda p, f: same(_activity_of(held.get(p, [])), given["activity"]), f"activity = {given['activity']}")
        if given.get("has_overdue_product"):
            keep(lambda p, f: any(state == "overdue" for state, _ in held.get(p, [])), "has an overdue product")
        if "product" in given:
            keep(lambda p, f: any(same(kind, given["product"]) and state != "closed" for state, kind in held.get(p, [])),
                 f"holds {given['product']}")
    if {"gender", "age"} & set(given):
        # Gender and age from the golden record, else from the rows the sources sent (before rules are applied).
        from api.breakdown import _age, _gender, _iso
        from compliance.services import today

        on = today()
        for person, v in field_values(["gender", "dob"]).items():
            if person in people:
                f = people[person]
                if f.get("gender") in (None, "", "unknown") and v.get("gender"):
                    f["gender"] = _gender(str(v["gender"])) or "unknown"
                if f.get("age") in (None, "", "unknown") and v.get("dob"):
                    f["age"] = _age(_iso(str(v["dob"])), on)
    for key, fact in (("kyc", "kyc"), ("trust_band", "score"), ("gender", "gender"), ("age", "age"),
                      ("residency", "residency"), ("country", "country"), ("kyc_risk", "risk")):
        if key in given:
            keep(lambda p, f, fact=fact, want=given[key]: same(f[fact], want), f"{key} = {given[key]}")
    if "source" in given:
        want = str(given["source"]).strip().lower()
        keep(lambda p, f: any(want in (code.lower(), source_names.get(code, "").lower()) for code in f["source"]),
             f"source = {given['source']}")
    if "trust_below" in given or "trust_above" in given:
        bands = current()["bands"]
        mine = {}
        for profile in Profile.objects.filter(person__in=list(people)):
            mine.setdefault(profile.person, []).append(profile)
        scores = {p: person_score(v, bands)[0] for p, v in mine.items()}
        try:
            if "trust_below" in given:
                limit = float(given["trust_below"])
                keep(lambda p, f: scores.get(p) is not None and scores[p] < limit, f"trust below {given['trust_below']}")
            if "trust_above" in given:
                limit = float(given["trust_above"])
                keep(lambda p, f: scores.get(p) is not None and scores[p] > limit, f"trust above {given['trust_above']}")
        except (TypeError, ValueError):
            return {"error": "trust_below and trust_above must be numbers from 0 to 100."}

    here = sorted(people)
    names = {}
    if here:
        from api.match_views import _people

        names = _names(here[_skip:_skip + _show])
    page = here[_skip:_skip + _show]
    shown_to = _skip + len(page)
    return {"customers": len(here), "filters": applied, "from": _skip + 1 if page else 0, "to": shown_to,
            "first": [{"person": p, "name": names.get(p, "")} for p in page],
            "note": (f"Showing {_skip + 1}-{shown_to} of {len(here)}." if len(here) > len(page) else "")}


def customers_by_place(user, place=""):
    """With a place (a state like "Andhra Pradesh"/"andhrapradesh"/"AP", or a city): how many customers live there
    and the first few of them. Without one: how many customers per state. The state comes from the State field, the
    address, or the PIN code (see state_from)."""
    from collections import Counter

    from api.match_views import _people

    from .places import match

    places = _places()
    if not str(place or "").strip():
        counted = Counter(p["state"] or "Unknown" for p in places.values())
        return {"customers": len(places), "by_state": dict(counted.most_common()),
                "state_from": dict(Counter(p["state_from"] or "unknown" for p in places.values()))}
    kind, name = match(place)
    here = sorted(person for person, p in places.items()
                  if (p["state"] == name if kind == "state" else re.search(rf"\b{re.escape(name.lower())}\b", p["text"])))
    pii = can(user, "view_pii")
    names = _names(here[:MAX_LISTED])
    listed = [{"person": person, "name": names.get(person, ""), "state": places[person]["state"],
               **({"city": places[person]["city"]} if pii else {}),
               "state_from": places[person]["state_from"]} for person in here[:MAX_LISTED]]
    return {kind: name, "customers": len(here), "first": listed,
            "note": f"Showing {MAX_LISTED} of {len(here)}." if len(here) > MAX_LISTED else ""}


# ---------- conversations, comparisons, trust reasons, trends ----------

MAX_ITEMS = 10


def customer_interactions(user, person="", kind="", open_only="", late_only=""):
    """Calls, emails, branch visits and other conversations staff logged: for one customer or everyone, optionally
    only complaints (kind=complaint), only open ones, or only follow-ups past their date. Newest first; card and
    identity numbers in summaries were masked when they were saved."""
    from interactions.models import Interaction
    from compliance.services import today

    items = Interaction.objects.all()
    person = str(person or "").strip()
    if person:
        if not _known(person):
            return {"error": f"No customer {person}."}
        items = items.filter(person=person)
    kind = str(kind or "").strip().lower().rstrip("s")
    if kind:
        items = items.filter(kind=kind)
    if str(open_only).lower() in ("true", "1", "yes") or str(late_only).lower() in ("true", "1", "yes"):
        items = items.filter(state="open")
    if str(late_only).lower() in ("true", "1", "yes"):
        items = items.filter(follow_up_on__lt=today())
    total = items.count()
    names = _names(list({i.person for i in items[:MAX_ITEMS]}))
    return {"interactions": total, "open": items.filter(state="open").count(),
            "latest": [{"person": i.person, "name": names.get(i.person, ""), "when": i.created_at.date(),
                        "channel": i.get_channel_display(), "kind": i.get_kind_display(), "summary": i.summary,
                        "outcome": i.get_outcome_display(), "state": i.state, "follow_up_on": i.follow_up_on,
                        "by": i.created_by_name} for i in items.order_by("-created_at")[:MAX_ITEMS]],
            "customers": [{"person": p} for p in dict.fromkeys(i.person for i in items.order_by("-created_at")[:MAX_ITEMS])]}


def explain_trust(user, person):
    """Why a customer's trust score is what it is: the five rules (uniqueness, recency, completeness, consistency,
    accuracy) with each one's score and reason, per source record, and what keeps the band at Review."""
    from matching.models import Profile
    from matching.settings import current
    from matching.trust import person_score

    found = list(Profile.objects.select_related("source").filter(person=person))
    if not found:
        return {"error": f"No customer {person}."}
    score, band, holds = person_score(found, current()["bands"])
    records = []
    for p in found:
        parts = p.parts or {}
        weakest = sorted(parts.items(), key=lambda kv: kv[1].get("score", 100))
        records.append({"source": p.source.name, "record": p.key, "trust": p.trust, "band": p.band,
                        "rules": [{"rule": rule, "score": v.get("score"), "why": v.get("why", "")} for rule, v in weakest],
                        "holds": p.holds})
    return {"person": person, "trust_score": score, "band": band, "kept_at_review_because": holds,
            "records": records, "how": "Five rules, 20% each: uniqueness, recency, completeness, consistency, accuracy."}


def compare_customers(user, first, second):
    """Two customers side by side: each detail from their records, and whether the two agree. PAN and Aadhaar are
    compared by fingerprint, never shown in full; contact details are masked for roles without view_pii."""
    a, b = str(first or "").strip(), str(second or "").strip()
    for p in (a, b):
        if not _known(p):
            return {"error": f"No customer {p}."}
    pii = can(user, "view_pii")
    fields = ["name", "father_name", "gender", "dob", "mobile", "email", "address", "city", "pincode", "occupation"]
    values = field_values(fields)
    same_ids = {tuple(g["customers"]): g["shared"] for g in same_person_several_ids()}
    shared = same_ids.get(tuple(sorted([a, b])), [])

    def norm(field, value):
        text = str(value or "").strip().lower()
        if field == "mobile":
            return re.sub(r"\D", "", text)[-10:]
        if field == "dob":
            from matching.normalize import day

            return day(value) or text
        return re.sub(r"[^a-z0-9]", "", text)

    rows = []
    for field in fields:
        va, vb = values.get(a, {}).get(field, ""), values.get(b, {}).get(field, "")
        if not va and not vb:
            continue
        show = (lambda v: v) if pii else (lambda v, f=field: masked(f, v))
        rows.append({"field": LABELS.get(field, field), "first": show(va) if va else "", "second": show(vb) if vb else "",
                     "same": bool(va and vb and norm(field, va) == norm(field, vb))})
    return {"first": a, "second": b, "details": rows,
            "share_identity": shared,
            "verdict": (f"Likely the same person: they share {', '.join(shared)}." if shared else
                        "No shared PAN, Aadhaar, email or mobile found.")}


def customer_trends(user, what="kyc_due", days=30):
    """Upcoming and recent changes: KYC falling due in the next N days (what=kyc_due), customers added in the last
    N days (what=new_customers), or conversations logged in the last N days (what=interactions)."""
    from datetime import timedelta

    from compliance.models import KycRecord
    from compliance.services import today
    from interactions.models import Interaction
    from matching.golden_store import pan_hashes
    from matching.models import Person, Profile

    try:
        days = max(1, min(int(days or 30), 3650))
    except (TypeError, ValueError):
        days = 30
    on = today()
    what = str(what or "kyc_due").strip().lower()
    if what == "new_customers":
        since = timezone.now() - timedelta(days=days)
        new = [f"C-{n}" for n in Person.objects.filter(created_at__gte=since).values_list("number", flat=True)]
        return {"what": f"customers added in the last {days} days", "customers": len(new),
                "first": [{"person": p, "name": n} for p, n in _names(new[:MAX_LISTED]).items()]}
    if what == "interactions":
        since = timezone.now() - timedelta(days=days)
        items = Interaction.objects.filter(created_at__gte=since)
        by_kind = {k: items.filter(kind=k).count() for k in items.values_list("kind", flat=True).distinct()}
        return {"what": f"conversations logged in the last {days} days", "total": items.count(), "by_kind": by_kind,
                "open": items.filter(state="open").count()}
    if what != "kyc_due":
        return {"error": "what must be kyc_due, new_customers or interactions."}
    profiles = {}
    for p in Profile.objects.exclude(person=""):
        profiles.setdefault(p.person, []).append(p)
    pans = pan_hashes(profiles)
    kyc = {k.pan_hash: k for k in KycRecord.objects.all()}
    due, overdue = [], []
    for person, pan in pans.items():
        record = kyc.get(pan) if pan else None
        if record is None:
            continue
        if record.re_kyc_due < on:
            overdue.append((record.re_kyc_due, person))
        elif record.re_kyc_due <= on + timedelta(days=days):
            due.append((record.re_kyc_due, person))
    due.sort()
    names = _names([p for _, p in due[:MAX_LISTED]])
    return {"what": f"re-KYC falling due in the next {days} days", "customers": len(due), "already_overdue": len(overdue),
            "first": [{"person": p, "name": names.get(p, ""), "due": d} for d, p in due[:MAX_LISTED]],
            "with_kyc_record": sum(1 for p in pans.values() if p and p in kyc), "customers_total": len(profiles)}


def column_search(user, column, op="=", value=""):
    """Customers whose source rows have a column (any column the sources sent, e.g. AMLStatus, MaritalStatus,
    creditLimit) matching a value; with no value, how many customers have each value. op: = > < >= <=."""
    from . import rawview

    got = rawview.column_search(user, column, op, value)
    got.pop("all", None)
    return got


def data_quality_summary(user):
    """The data quality dashboard: average score per dimension, how many golden records fall below the minimum, and
    the fields that most often lower scores. Counts and field names only."""
    from api.match_views import quality_data

    return quality_data()


def open_work(user):
    """What is waiting: open complaints and follow-ups (and how many follow-ups are late), duplicates to review and
    corrections waiting for approval (for roles that handle them)."""
    from django.db.models import Count
    from django.utils import timezone

    from interactions.models import Interaction
    from matching.models import MatchPair, PersonCorrection

    open_items = Interaction.objects.filter(state=Interaction.OPEN)
    out = {"open_by_kind": {row["kind"]: row["n"] for row in open_items.values("kind").annotate(n=Count("id"))},
           "late_follow_ups": open_items.filter(follow_up_on__lt=timezone.localdate()).count()}
    if can(user, "view_matches"):
        out["duplicates_to_review"] = MatchPair.objects.filter(status=MatchPair.REVIEW).count()
    if can(user, "approve_corrections") or can(user, "propose_corrections"):
        out["corrections_waiting"] = PersonCorrection.objects.filter(status=PersonCorrection.PENDING).count()
    return out


def list_sources(user):
    """The bank systems Lumina reads (core banking, CRM, CSV uploads, databases, APIs): type, on or off, last sync and
    result, and the tables or files read from each with their row counts."""
    from ingestion.connectors.catalog import type_label
    from sources.models import Source

    out = []
    for source in Source.objects.prefetch_related("raw_tables").order_by("name"):
        run = source.runs.order_by("-started_at").first()
        out.append({
            "code": source.code, "name": source.name, "category": source.category,
            "type": type_label(source.connector_type), "enabled": source.enabled,
            "last_synced_at": source.last_synced_at,
            "last_sync": {"status": run.status, "rows_read": run.fetched, "error": run.error[:120]} if run else None,
            "tables": [{"name": t.name, "rows": t.rows, "all_rows_read": t.complete}
                       for t in source.raw_tables.all()[:MAX_TABLES]],
        })
    return {"sources": out}


def describe_table(user, source, table):
    """One table or file from a source: each column with how many values are filled, its common lengths or values,
    the regex rule applied to it and how many rows pass. Counts and formats only, never customer values."""
    from ingestion.models import RawTable
    from ingestion.rules import counts as rule_counts
    from ingestion.rules import table_rules

    found = RawTable.objects.select_related("source").filter(source__code=source, name=table).first()
    if found is None:
        return {"error": f"No table {table!r} in source {source!r}. Use list_sources for the names."}
    rules = table_rules(found)
    passed = rule_counts(found)["columns"] if rules else {}
    columns = []
    for c in (found.profile or {}).get("columns", []):
        name = c.get("name")
        columns.append({
            "column": name, "filled": c.get("filled"), "empty": c.get("empty"), "unique": c.get("unique"),
            "sensitive": name in found.sensitive,
            "common_formats": c.get("counts") or [], "values": [] if name in found.sensitive else c.get("values") or [],
            "rule": rules.get(name, ""),
            "passing_rule": passed.get(name),
        })
    return {"source": found.source.name, "table": found.name, "rows": found.rows, "all_rows_read": found.complete,
            "columns": columns or "Not profiled yet: open it in Data quality to profile it."}


TOOLS = [
    Tool("find_customer",
         "Find customers by part of their name, their customer ID (C-...) or a source system's customer key. "
         "Use this first when the user names a customer.",
         {"type": "object", "properties": {"query": {"type": "string", "description": "Name, customer ID or key."}},
          "required": ["query"]},
         find_customer),
    Tool("get_customer",
         "One customer's golden record (best value per field and where it came from), trust score and band, data "
         "quality scores, KYC status and consents.",
         _person_arg(), get_customer),
    Tool("get_briefing",
         "What to know before speaking to a customer: open complaints, missed follow-ups, products, overdue "
         "payments, KYC, consent and data to confirm, each with what to do.",
         _person_arg(), get_briefing),
    Tool("count_customers",
         "Customers per value of ONE fact, e.g. per source system (group_by=source) or per KYC status (group_by=kyc; "
         "score = trust band). For conditions use find_customers.",
         {"type": "object", "properties": {
             "group_by": {"type": "string", "enum": ["score", "kyc", "country", "residency", "risk", "source",
                                                     "gender", "age"]}},
          "required": ["group_by"]},
         count_customers, capability="view_breakdown"),
    Tool("customer_totals",
         "How many customers there are in total, per trust band, per source system, and how many golden records are "
         "approved. Use for 'how many customers do we have' or 'how many customers use <system>'.",
         {"type": "object", "properties": {}}, customer_totals),
    Tool("search_source_data",
         "Search every source system's data as it was sent (SQL tables, CSV and JSON files) for any text: a name, "
         "email, mobile, city or record ID. Use when find_customer finds nothing or the user asks about a value.",
         {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}, search_source_data),
    Tool("customer_interactions",
         "Conversations staff logged (calls, emails, visits): for one customer or all; kind=complaint for "
         "complaints; open_only or late_only (follow-ups past their date).",
         {"type": "object", "properties": {"person": {"type": "string"}, "kind": {"type": "string"},
                                           "open_only": {"type": "boolean"}, "late_only": {"type": "boolean"}}},
         customer_interactions),
    Tool("explain_trust", "Why a customer's trust score is what it is: the five rules with reasons.",
         {"type": "object", "properties": {"person": {"type": "string"}}, "required": ["person"]}, explain_trust),
    Tool("compare_customers", "Two customers side by side, and whether they look like the same person.",
         {"type": "object", "properties": {"first": {"type": "string"}, "second": {"type": "string"}},
          "required": ["first", "second"]}, compare_customers),
    Tool("customer_trends", "KYC due in the next N days (what=kyc_due), customers added (new_customers) or "
         "conversations logged (interactions) in the last N days.",
         {"type": "object", "properties": {"what": {"type": "string", "enum": ["kyc_due", "new_customers",
                                                                                "interactions"]},
                                           "days": {"type": "integer"}}}, customer_trends),
    Tool("column_search", "Any column the source systems sent (AML status, PEP flag, marital status, credit limit, "
         "account type...): customers matching a value, or counts per value when value is empty.",
         {"type": "object", "properties": {"column": {"type": "string"}, "op": {"type": "string",
                                           "enum": ["=", ">", "<", ">=", "<="]}, "value": {"type": "string"}},
          "required": ["column"]}, column_search),
    Tool("find_customers",
         "Count and list customers matching ALL given conditions. Use for 2+ conditions or a trust number, e.g. "
         "'Salesforce customers with trust below 60' -> source=Salesforce, trust_below=60.",
         {"type": "object", "properties": {
             **{k: {"type": "string", "description": d} for k, d in FILTERS.items()
                if k not in ("trust_below", "trust_above", "has_overdue_product")},
             "trust_below": {"type": "number", "description": FILTERS["trust_below"]},
             "trust_above": {"type": "number", "description": FILTERS["trust_above"]},
             "has_overdue_product": {"type": "boolean", "description": FILTERS["has_overdue_product"]}}},
         find_customers),
    Tool("customers_by_activity",
         "How many customers are active, dormant, closed or have an overdue product, judged by their accounts "
         "and products. Use for 'how many customers are active', 'inactive' or 'dormant customers'.",
         {"type": "object", "properties": {}}, customers_by_activity),
    Tool("customer_average",
         "Average age or trust score of customers, overall or per group, e.g. 'average age by state' -> "
         "measure=age, group_by=state.",
         {"type": "object", "properties": {"measure": {"type": "string", "enum": MEASURES},
                                           "group_by": {"type": "string", "enum": GROUPS}},
          "required": ["measure"]}, customer_average, capability="view_breakdown"),
    Tool("customers_by_place",
         "How many customers live in a state or city, and who they are. Give place as the user wrote it "
         "(e.g. 'andhrapradesh', 'AP', 'Andhra Pradesh', 'Pune'). Without a place: customers per state.",
         {"type": "object", "properties": {"place": {"type": "string", "description": "A state or city; optional."}}},
         customers_by_place),
    Tool("customers_with_several",
         "Customers with dual or multiple accounts: how many hold 2 or more open accounts or products, 2 or more "
         "deposit accounts (savings, current, deposits), and how many appear in 2 or more source records or "
         "systems. Use for questions about dual accounts, multiple accounts, duplicates across systems.",
         {"type": "object", "properties": {}}, customers_with_several),
    Tool("data_quality_summary",
         "Data quality across all golden records: average per dimension (completeness, accuracy and so on), how many "
         "records are below the minimum, and which fields most often cause problems.",
         {"type": "object", "properties": {}}, data_quality_summary),
    Tool("open_work",
         "What is waiting: open complaints and follow-ups, late follow-ups, duplicates to review, corrections to "
         "approve.",
         {"type": "object", "properties": {}}, open_work),
    Tool("list_sources",
         "The source systems Lumina reads (core banking, CRM, CSV files, databases, APIs), whether each is on, its "
         "last sync and the tables or files it holds.",
         {"type": "object", "properties": {}}, list_sources),
    Tool("describe_table",
         "One table or CSV file from a source: its columns, how filled each is, common formats, the regex rule on "
         "each column and how many rows pass it. Use list_sources first for the source code and table name.",
         {"type": "object", "properties": {
             "source": {"type": "string", "description": "The source code from list_sources."},
             "table": {"type": "string", "description": "The table name from list_sources."}},
          "required": ["source", "table"]},
         describe_table, capability="manage_sources"),
]


# Answered by the quick router (router.py) without the model, and covered for the model by find_customers and
# count_customers; left out of the model's list so it has less to read before every answer.
ROUTER_ONLY = {"customer_totals", "customers_by_activity"}


def _compact(value):
    """value without empty fields (None, "", [], {}): the model needs less to read and loses nothing."""
    if isinstance(value, dict):
        out = {k: _compact(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
    if isinstance(value, (list, tuple)):
        return [_compact(v) for v in value]
    return value


def tools_for(user):
    """The tools this person may use: the model is only told about these."""
    return [t for t in TOOLS if t.name not in ROUTER_ONLY and (t.capability is None or can(user, t.capability))]


def run(user, name, arguments, allowed):
    """(result text for the model, person IDs it was about). Refuses tools not offered to this person and bad
    arguments; never raises for the model's mistakes."""
    tool = next((t for t in allowed if t.name == name), None)
    if tool is None:
        return json.dumps({"error": f"There is no tool called {name!r}."}), []
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except ValueError:
            arguments = None
    if not isinstance(arguments, dict):
        return json.dumps({"error": "The arguments must be a JSON object."}), []
    wanted = tool.parameters.get("properties", {})
    arguments = {k: str(v)[:100] for k, v in arguments.items() if k in wanted}
    missing = [k for k in tool.parameters.get("required", []) if not arguments.get(k)]
    if missing:
        return json.dumps({"error": f"Missing: {', '.join(missing)}."}), []
    result = tool.run(user, **arguments)
    people = [arguments["person"]] if "person" in arguments and "error" not in result else []
    found = result.get("customers")
    people += [c["person"] for c in found if isinstance(c, dict) and "person" in c] if isinstance(found, list) else []
    listed = result.get("first")  # find_customers, customers_by_place: the first few of a count
    people += [c["person"] for c in listed if isinstance(c, dict) and "person" in c] if isinstance(listed, list) else []
    text = json.dumps(_compact(result), cls=DjangoJSONEncoder, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + " ...(cut short)"
    return text, people
