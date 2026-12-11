"""Customers as the source systems sent them, for Lumina AI before matching has run.

Matching (matching/service.py) turns the rows each source sent into customer records with customer IDs, trust
scores and golden records. Until it has run, those tables are empty, but the raw rows and the column mapping
(Studio > Field mapping) are there. This module reads them so the assistant can still count, group and list
customers:

  one customer record = one value of a source's mapped "Customer ID" column; every mapped table of that source
  that has the same Customer ID adds its fields (name from the master table, city from the address table, ...).

The customer ID shown is the source's own (e.g. "CUST00123"). Records that share a PAN fingerprint, mobile,
email or a mapped cross-reference to another system are likely one person, which is what "dual accounts" means
here. Nothing is written. Everything is read once into this server's memory and read again only when new rows
arrive or the mapping changes, so answers take well under a second.
"""

import threading
import time
from collections import defaultdict

from django.db import connection
from django.db.models import Max

STAMP_EVERY = 30  # seconds between checks that the rows or the mapping changed
_MEMO = {}  # {schema: {"checked", "stamp", "data"}}, kept in this server process
_LOCK = threading.Lock()


_BUILT = {}  # {schema: (checked at, built)}


def built():
    """True once matching has built customer records: then the normal tables are used, not this module. Checked
    at most every STAMP_EVERY seconds, since one answer asks many times."""
    from matching.models import Profile

    schema, now = connection.schema_name, time.monotonic()
    seen = _BUILT.get(schema)
    if seen and now - seen[0] < STAMP_EVERY:
        return seen[1]
    found = Profile.objects.exclude(person="").exists()
    _BUILT[schema] = (now, found)
    return found


def _stamp():
    """Changes when rows are read again or the mapping changes."""
    from ingestion.models import FieldMap, RawTable

    return (f"{RawTable.objects.aggregate(m=Max('read_at'))['m']}|{FieldMap.objects.count()}|"
            f"{FieldMap.objects.aggregate(m=Max('mapped_at'))['m']}")


def _data():
    """Everything read from the raw rows, kept in memory and read again only when the rows or the mapping change
    (checked every STAMP_EVERY seconds). The first question after the server starts reads it all once."""
    schema = connection.schema_name
    now = time.monotonic()
    memo = _MEMO.get(schema)
    if memo and now - memo["checked"] < STAMP_EVERY:
        return memo["data"]
    stamp = _stamp()
    if memo and memo["stamp"] == stamp:
        memo["checked"] = now
        return memo["data"]
    with _LOCK:
        memo = _MEMO.get(schema)
        if memo and memo["stamp"] == stamp:
            return memo["data"]
        data = _load()
        _MEMO[schema] = {"checked": time.monotonic(), "stamp": stamp, "data": data}
        return data


def preload():
    """Read the raw rows now (in the background when the Lumina AI panel opens), so the first question is fast."""
    try:
        if not built():
            _data()
    except Exception:  # only a speed-up
        pass


def records():
    """{customer ID: {"source", "code", "values": {field: value}, "pan_fp", "links"?}}."""
    return _data()["records"]


def holdings():
    """{customer ID: {statuses}} from account and card tables (any table with the source's Customer ID column and
    a status column, e.g. AccountStatus), even if it is not mapped."""
    return _data()["held"]


def tables():
    """[{"id", "name", "source", "code", "columns", "sensitive", "id_at", "fields"}] of every table read."""
    return _data()["tables"]


def table_rows(table_id):
    return _data()["rows"].get(table_id, [])


def read_at():
    return _data()["read_at"]


def _load():
    from ingestion.models import FieldMap, RawRow, RawTable

    maps = defaultdict(dict)
    for source, table, field, column in FieldMap.objects.values_list("source_id", "table", "field", "column"):
        maps[(source, table)][field] = column
    id_columns = defaultdict(set)
    for (source, _), fields in maps.items():
        if fields.get("customer_id"):
            id_columns[source].add(fields["customer_id"])
    out, links, metas, rows, newest = {}, [], [], {}, None
    for table in RawTable.objects.select_related("source").filter(source__enabled=True).order_by("id"):
        columns = table.columns or []
        fields = maps.get((table.source_id, table.name), {}) or _guessed(columns, id_columns.get(table.source_id, set()))
        id_column = fields.get("customer_id") or next((c for c in columns if c in id_columns.get(table.source_id, ())), None)
        metas.append({"id": table.id, "name": table.name, "source": table.source.name, "code": table.source.code,
                      "columns": columns, "sensitive": set(table.sensitive or []),
                      "id_at": columns.index(id_column) if id_column in columns else None,
                      "fields": {c: f for f, c in maps.get((table.source_id, table.name), {}).items()}})
        newest = max(filter(None, [newest, table.read_at]), default=None)
        rows[table.id] = list(RawRow.objects.filter(table=table).order_by("position").values_list("values", "protected"))
        at = {f: columns.index(c) for f, c in fields.items() if c in columns}
        if "customer_id" not in at:
            continue
        id_at = at.pop("customer_id")
        for values, protected in rows[table.id]:
            if not isinstance(values, list) or id_at >= len(values) or values[id_at] in (None, ""):
                continue
            person = str(values[id_at]).strip()
            mine = out.setdefault(person, {"source": table.source.name, "code": table.source.code, "values": {},
                                           "pan_fp": ""})
            for field, i in at.items():
                value = values[i] if i < len(values) else None
                if value in (None, "") or mine["values"].get(field):
                    continue
                if field == "cross_ref":
                    links.append((person, str(value).strip()))
                    continue
                mine["values"][field] = value
                shield = (protected or {}).get(columns[i]) if field == "pan" else None
                if shield and len(shield) > 1 and not mine["pan_fp"]:
                    mine["pan_fp"] = shield[1]
    _named(out, metas, rows)
    for person, other in links:
        if person in out and other in out:
            out[person].setdefault("links", []).append(other)
    return {"records": out, "tables": metas, "rows": rows, "held": _held(out, metas, rows), "read_at": newest,
            "by_person": _by_person(out, metas, rows)}


def _by_person(out, metas, rows):
    """{customer ID: [(table meta, values)]}: every row that has the customer's ID in its table's ID column."""
    index = defaultdict(list)
    for meta in metas:
        if meta["id_at"] is None:
            continue
        for values, _ in rows[meta["id"]]:
            if isinstance(values, list) and meta["id_at"] < len(values):
                person = str(values[meta["id_at"]] or "").strip()
                if person in out:
                    index[person].append((meta, values))
    return dict(index)


def _held(out, metas, rows):
    held = defaultdict(set)
    for meta in metas:
        status = [i for i, c in enumerate(meta["columns"]) if "status" in c.lower() and "kyc" not in c.lower()
                  and "verification" not in c.lower()]
        if meta["id_at"] is None or not status:
            continue
        for values, _ in rows[meta["id"]]:
            if not isinstance(values, list) or max(meta["id_at"], status[0]) >= len(values):
                continue
            person, state = str(values[meta["id_at"]] or "").strip(), _status(values[status[0]])
            if person in out and state:
                held[person].add(state)
    return dict(held)


NAME_PARTS = ("name.first", "name.middle", "name.last", "firstname", "middlename", "lastname", "first_name",
              "middle_name", "last_name", "embossname")


def _named(out, metas, rows):
    """Names for records whose mapped tables have none, e.g. cardholders sent as first/middle/last name columns."""
    nameless = {p for p, r in out.items() if not r["values"].get("name")}
    for meta in metas:
        if not nameless or meta["id_at"] is None:
            continue
        columns = [c.lower() for c in meta["columns"]]
        parts = [columns.index(c) for c in NAME_PARTS if c in columns and c != "embossname"]
        emboss = columns.index("embossname") if "embossname" in columns else None
        if not parts and emboss is None:
            continue
        for values, _ in rows[meta["id"]]:
            if not isinstance(values, list) or meta["id_at"] >= len(values):
                continue
            person = str(values[meta["id_at"]] or "").strip()
            if person not in nameless:
                continue
            name = " ".join(str(values[i]).strip() for i in parts if i < len(values) and values[i])
            if not name and emboss is not None and emboss < len(values):
                name = str(values[emboss] or "").strip()
            if name:
                out[person]["values"]["name"] = name
                nameless.discard(person)


# Place columns of tables nobody mapped (e.g. a mobile app's addresses table), found by their names.
GUESS = {"city": ("city",), "state": ("state",), "pincode": ("pincode", "pin", "zip", "postalcode", "postcode"),
         "address": ("line1", "address", "addressline1")}


def _guessed(columns, id_columns):
    """{field: column} for an unmapped table that has the source's Customer ID column: only place fields, so a
    customer's city or state can be read from an addresses table that was not mapped."""
    ids = [c for c in columns if c in id_columns]
    if not ids:
        return {}
    out = {"customer_id": ids[0]}
    for field, words in GUESS.items():
        for c in columns:
            if c.split(".")[-1].lower().replace("_", "") in words:
                out[field] = c
                break
    return out if len(out) > 1 else {}


def names(people):
    found = records()
    return {p: str(found[p]["values"].get("name") or "") for p in people if p in found}


def field_values(wanted):
    wanted = set(wanted)
    return {p: {f: v for f, v in r["values"].items() if f in wanted} for p, r in records().items()}


def facts():
    """The same shape as api.breakdown.people_facts(), from the raw rows: ([{id, score, kyc, risk, country,
    residency, gender, age, source}], {source code: name})."""
    from api.breakdown import UNKNOWN, _age, _country, _gender, _iso, _residency
    from compliance.services import today

    on = today()
    out, source_names = [], {}
    for person, r in records().items():
        v = r["values"]
        source_names[r["code"]] = r["source"]
        out.append({"id": person, "score": "none", "kyc": "no_record", "risk": "no_record",
                    "country": _country(v.get("country")) or UNKNOWN,
                    "residency": _residency(v.get("residency")) or UNKNOWN,
                    "gender": _gender(str(v.get("gender") or "")) or UNKNOWN,
                    "age": _age(_iso(str(v.get("dob") or "")), on), "source": {r["code"]}})
    return out, source_names


def _digits(value):
    return "".join(ch for ch in str(value or "") if ch.isdigit())[-10:]


def same_person_groups():
    """[{"customers": [IDs], "shared": [what they share]}] of records that look like one person."""
    found = records()
    parent = {p: p for p in found}

    def root(p):
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    why = defaultdict(set)
    by = defaultdict(list)
    for person, r in found.items():
        v = r["values"]
        if r["pan_fp"]:
            by[("PAN", r["pan_fp"])].append(person)
        if len(_digits(v.get("mobile"))) == 10:
            by[("mobile", _digits(v.get("mobile")))].append(person)
        email = str(v.get("email") or "").strip().lower()
        if "@" in email:
            by[("email", email)].append(person)
        for other in r.get("links", []):
            by[("cross-reference", f"{person}|{other}")] += [person, other]
    for (kind, _), people in by.items():
        people = list(dict.fromkeys(people))
        if len(people) < 2 or len(people) > 20:  # a shared office number is not one person
            continue
        for p in people[1:]:
            parent[root(p)] = root(people[0])
        for p in people:
            why[p].add(kind)
    groups = defaultdict(list)
    for p in found:
        groups[root(p)].append(p)
    out = [{"customers": sorted(g), "shared": sorted(set().union(*(why[p] for p in g)))}
           for g in groups.values() if len(g) > 1]
    return sorted(out, key=lambda g: (-len(g["customers"]), g["customers"]))


def totals():
    found = records()
    per_source = defaultdict(int)
    for r in found.values():
        per_source[r["source"]] += 1
    groups = same_person_groups()
    people = len(found) - sum(len(g["customers"]) - 1 for g in groups)
    return {"customers": len(found), "source_records": len(found), "by_trust_band": {},
            "by_source_system": dict(sorted(per_source.items(), key=lambda x: -x[1])),
            "golden_records": {"approved": 0, "draft": 0}, "likely_people": people,
            "note": (f"Counted from the rows the source systems sent: {len(found)} customer records, about {people} "
                     "different people. Customer IDs and trust scores appear once matching has run.")}


STATUS_WORDS = [("overdue", ("overdue", "delinquent", "npa", "default", "past due")),
                ("closed", ("closed", "terminated", "cancelled", "canceled", "blocked")),
                ("dormant", ("dormant", "inactive", "frozen", "suspended", "unclaimed")),
                ("active", ("active", "open", "live", "operative", "regular"))]


def _status(value):
    text = str(value or "").strip().lower()
    for state, words in STATUS_WORDS:
        if any(w in text for w in words):
            return state
    return ""




def activity():
    """The same shape as tools.customers_by_activity(), from the raw account and card rows."""
    everyone = records()
    held = holdings()
    counts = {"active": 0, "with_overdue_product": 0, "dormant": 0, "closed": 0}
    for found in held.values():
        if "active" in found:
            counts["active"] += 1
        if "overdue" in found:
            counts["with_overdue_product"] += 1
        if not found & {"active", "overdue"}:
            counts["closed" if found == {"closed"} else "dormant"] += 1
    return {"customers": len(everyone), **counts, "no_products_loaded": len(set(everyone) - set(held)),
            "note": "" if held else "No account or card rows with a status were found in the source data, so "
                                    "activity cannot be told."}


def find(query, most=5):
    """Records whose customer ID is the query or whose name contains it (any case), as find_customer gives them."""
    text = str(query or "").strip().lower()
    found = records()
    exact = [p for p in found if p.lower() == text]
    hits = exact or [p for p, r in found.items() if text in str(r["values"].get("name") or "").lower()]
    return [{"person": p, "name": str(found[p]["values"].get("name") or ""),
             "found_in": f"{found[p]['source']}, as sent"} for p in sorted(hits)[:most]], len(hits)


def kyc(person):
    """KYC as tools.get_customer() gives it, matched by the PAN fingerprint of the source row."""
    from compliance.models import KycRecord
    from compliance.services import today

    fp = records().get(person, {}).get("pan_fp", "")
    record = KycRecord.objects.filter(pan_hash=fp).first() if fp else None
    if record is None:
        return {"has_pan": bool(fp)}
    on = today()
    return {"has_pan": True, "kyc": {"status": record.status(on), "last_kyc": record.last_kyc,
                                     "re_kyc_due": record.re_kyc_due}}



def rows_of(user, person):
    """The rows each source sent for one customer, as tools.source_rows() gives them, from memory."""
    from accounts.masking import mask
    from accounts.roles import can

    from .tools import LABELS

    pii = can(user, "view_pii")
    out = []
    for meta, values in _data()["by_person"].get(person, []):
        shown = {}
        for i, (column, value) in enumerate(zip(meta["columns"], values)):
            field = meta["fields"].get(column, "")
            if value in (None, "") or column.startswith("_") or i == meta["id_at"]:
                continue
            label = LABELS.get(field, column)
            shown[label] = value if pii else mask(field, str(value))
        out.append({"source": meta["source"], "table": meta["name"], "record_key": person, "values": shown,
                    "customer_id": ""})
    return out[:12]


# ---------- questions on any column the sources sent ----------

ALIASES = {"pep": "politicallyexposedpersonflag", "politically exposed": "politicallyexposedpersonflag",
           "aml": "amlstatus", "watchlist": "amlwatchlistflag", "balance": "accountbalance",
           "credit limit": "creditlimit", "card limit": "creditlimit", "limit": "creditlimit",
           "segment": "customersegment", "marital status": "maritalstatus", "nationality": "nationality",
           "language": "preferredlanguage", "occupation": "occupation", "employer": "organizationname",
           "account type": "accounttype", "account status": "accountstatus", "card status": "status",
           "card network": "network", "network": "network", "platform": "platform", "device": "platform",
           "app version": "appversion", "income": "annualincome", "branch": "branchcode",
           "delinquency": "delinquencybucket", "risk category": "riskcategory", "credit rating": "creditrating"}
MONEY = ("balance", "limit", "income", "amount", "fee", "due", "payment", "purchase", "interest", "salary",
         "volume", "profit")
COMPLIANCE = ("aml", "politicallyexposed", "watchlist", "fraud", "risk", "suspicious", "regulator", "sanction")


def _norm(text):
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def find_column(phrase):
    """(table meta, column index) best matching a phrase like "AML status" or "credit limit", or (None, None).
    Only tables whose rows carry a customer ID are searched; exact names win over partial ones."""
    wanted = _norm(ALIASES.get(str(phrase or "").strip().lower(), phrase))
    if len(wanted) < 3:
        return None, None
    best = None
    for meta in tables():
        if meta["id_at"] is None:
            continue
        for i, column in enumerate(meta["columns"]):
            name = _norm(column.split(".")[-1])
            full = _norm(column)
            if i == meta["id_at"] or column.startswith("_"):
                continue
            score = (3 if wanted in (name, full) else 2 if name.startswith(wanted) or name.endswith(wanted)
                     else 1 if wanted in name and len(wanted) >= 5 else 0)
            if score and (best is None or score > best[0]):
                best = (score, meta, i)
    return (best[1], best[2]) if best else (None, None)


def _number(value):
    text = str(value or "").replace(",", "").strip().lower()
    scale = 1
    for word, times in (("crore", 10_000_000), ("cr", 10_000_000), ("lakh", 100_000), ("lac", 100_000),
                        ("l", 100_000), ("k", 1_000)):
        if text.endswith(word) and text[: -len(word)].strip().replace(".", "", 1).isdigit():
            text, scale = text[: -len(word)].strip(), times
            break
    try:
        return float(text) * scale
    except ValueError:
        return None


TRUE = {"true", "yes", "y", "1", "flagged", "t"}
FALSE = {"false", "no", "n", "0", "f"}


def _matches(cell, op, value):
    if op in (">", "<", ">=", "<="):
        a, b = _number(cell), _number(value)
        if a is None or b is None:
            return False
        return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
    text, want = str(cell or "").strip().lower(), str(value or "").strip().lower()
    if want in TRUE:
        return text in TRUE
    if want in FALSE:
        return text in FALSE
    return text == want or (len(want) >= 3 and want in text)


def column_search(user, column, op="=", value=""):
    """Customers whose row in some source table has a column matching a value (or, with no value, how many
    customers have each value of it). Role checks: masked identity columns are never searched; money columns need
    view_balances; AML and risk columns need view_compliance."""
    from accounts.roles import can

    meta, i = find_column(column)
    if meta is None:
        return {"error": f"No column like '{column}' in the source data."}
    name = meta["columns"][i]
    key = _norm(name)
    if name in meta["sensitive"] or meta["fields"].get(name) in ("pan", "aadhaar", "ckyc"):
        return {"error": f"{name} holds identity numbers, which are kept masked and cannot be searched."}
    if any(w in key for w in MONEY) and not can(user, "view_balances"):
        return {"error": f"{name} is a money amount, which your role cannot see."}
    if any(w in key for w in COMPLIANCE) and not can(user, "view_compliance"):
        return {"error": f"{name} is a compliance detail, which your role cannot see."}
    found = records()
    where = f"{meta['source']} > {meta['name']} > {name}"
    rows = [v for v, _ in table_rows(meta["id"]) if isinstance(v, list) and max(i, meta["id_at"]) < len(v)]
    if not str(value or "").strip():
        counts = defaultdict(set)
        for v in rows:
            person = str(v[meta["id_at"]] or "").strip()
            if person in found:
                counts[str(v[i]).strip() or "(empty)"].add(person)
        ordered = sorted(counts.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if not counts:  # the rows' customer IDs match no customer: count rows instead
            for v in rows:
                counts[str(v[i]).strip() or "(empty)"].add(id(v))
            ordered = sorted(counts.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            return {"column": name, "where": where, "rows_only": True, "customers": len(rows),
                    "by_value": [{"value": k, "customers": len(v)} for k, v in ordered[:20]]}
        return {"column": name, "where": where, "customers": len(set().union(*counts.values())) if counts else 0,
                "by_value": [{"value": k, "customers": len(v)} for k, v in ordered[:20]]}
    hits = [v for v in rows if _matches(v[i], op, value)]
    people = sorted({str(v[meta["id_at"]]).strip() for v in hits if str(v[meta["id_at"]] or "").strip() in found})
    unlinked = sum(1 for v in hits if str(v[meta["id_at"]] or "").strip() not in found)
    return {"unlinked_rows": unlinked, "id_column": meta["columns"][meta["id_at"]],"column": name, "where": where, "op": op, "value": value, "customers": len(people),
            "first": [{"person": p, "name": str(found[p]["values"].get("name") or "")} for p in people[:10]],
            "all": people}


NO_DATA_TOOLS = {"list_sources", "open_work", "data_quality_summary", "customer_interactions", "column_search"}


def source_line(tools):
    """Where an answer's customer data came from, for the small line under it; "" when it used none."""
    tools = set(tools or [])
    if not tools or tools <= NO_DATA_TOOLS:
        return ""
    try:
        if built():
            return "From Lumina's matched customer records."
        when = read_at()
        names = sorted({m["source"] for m in tables()})
    except Exception:
        return ""
    stamp = f" (read {when:%d %b %Y, %H:%M})" if when else ""
    return (f"From the rows {' and '.join(names)} sent{stamp}. Matching has not run yet, so there are no trust "
            "scores or Lumina customer IDs.")
