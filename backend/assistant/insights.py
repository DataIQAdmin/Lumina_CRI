""""What looks wrong in our data?": problems Lumina AI finds by itself in the rows the source systems sent.

Every check reads the rows already held in memory (assistant/rawview.py), so the whole summary takes well under a
second and needs no AI model. Nothing is changed: each finding says what is wrong, how many customers or rows it
touches, and a question to ask for the list ("Show customers with odd mobile numbers").

Checks
  unlinked   rows of a table whose customer ID matches no customer (e.g. accounts sent with another ID format)
  several    one person under several customer IDs (same PAN fingerprint, mobile, email or cross-reference)
  missing    customers without a name, date of birth, mobile, email or address, per source system
  unmapped   columns that look like a customer detail (date of birth, gender, ...) but are not mapped
  mobile     mobile numbers that are not 10 digits after +91/0
  email      emails that do not look like name@domain
  dob        dates of birth that cannot be read, are in the future, or before 1900
  pincode    PIN codes that are not 6 digits
Values are never shown in the summary; the lists show them only to roles that may see contact details.
"""

import re
from collections import defaultdict
from datetime import date

from . import rawview

MAX_LISTED = 10
DETAILS = [("name", "name"), ("dob", "date of birth"), ("mobile", "mobile"), ("email", "email"),
           ("address", "address")]
LOOKS_LIKE = {"dob": ("dob", "dateofbirth", "birthdate", "birthday"), "gender": ("gender", "sex"),
              "mobile": ("mobile", "phone", "phonenumber", "mobilenumber", "contactno"),
              "email": ("email", "emailaddress", "emailid"), "pan": ("pan", "pannumber", "panno")}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)


def _mobile_ok(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    return len(digits) == 10 and digits[0] in "6789"


def _dob_ok(value, today):
    from matching.normalize import day

    from datetime import datetime

    try:
        born = date.fromisoformat(day(value) or "")
    except (TypeError, ValueError):
        born = None
        for shape in ("%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%b %d, %Y"):  # 15-AUG-1998
            try:
                born = datetime.strptime(str(value).strip().title(), shape).date()
                break
            except ValueError:
                continue
        if born is None:
            return False
    return date(1900, 1, 1) <= born <= today


def _pin_ok(value):
    return bool(re.fullmatch(r"[1-9]\d{5}", re.sub(r"\s", "", str(value or ""))))


def odd(check):
    """[customer IDs] whose value fails one format check: "mobile", "email", "dob" or "pincode"."""
    from compliance.services import today

    on = today()
    test = {"mobile": _mobile_ok, "email": lambda v: bool(EMAIL.match(str(v).strip())),
            "dob": lambda v: _dob_ok(v, on), "pincode": _pin_ok}[check]
    return sorted(p for p, r in rawview.records().items()
                  if r["values"].get(check) not in (None, "") and not test(r["values"][check]))


def missing(field):
    """[customer IDs] with no value for a detail (name, dob, mobile, email, address)."""
    return sorted(p for p, r in rawview.records().items() if r["values"].get(field) in (None, ""))


def unlinked():
    """[{"table", "source", "column", "rows", "linked", "examples"}] of tables whose rows carry a customer ID column
    but at least a tenth of the rows match no customer."""
    found = rawview.records()
    out = []
    for meta in rawview.tables():
        if meta["id_at"] is None:
            continue
        ids = [str(v[meta["id_at"]] or "").strip() for v, _ in rawview.table_rows(meta["id"])
               if isinstance(v, list) and meta["id_at"] < len(v)]
        ids = [i for i in ids if i]
        lost = [i for i in ids if i not in found]
        if ids and len(lost) >= max(1, len(ids) // 10):
            out.append({"table": meta["name"], "source": meta["source"], "column": meta["columns"][meta["id_at"]],
                        "rows": len(lost), "of": len(ids), "examples": lost[:3]})
    return sorted(out, key=lambda t: -t["rows"])


def unmapped():
    """[{"table", "source", "column", "looks_like"}]: columns of mapped tables that look like a customer detail but
    are not mapped, so Lumina does not read them."""
    out = []
    for meta in rawview.tables():
        if not meta["fields"]:
            continue
        mapped = set(meta["fields"].values())
        for column in meta["columns"]:
            if column in meta["fields"]:
                continue
            name = re.sub(r"[^a-z]", "", column.split(".")[-1].lower())
            for field, words in LOOKS_LIKE.items():
                if field not in mapped and name in words:
                    out.append({"table": meta["name"], "source": meta["source"], "column": column, "looks_like": field})
    return out


def summary():
    """The findings, biggest first: [{"key", "title", "detail", "count", "ask"}]."""
    records = rawview.records()
    if not records:
        return []
    out = []
    for t in unlinked():
        out.append({"key": "unlinked", "count": t["rows"], "ask": "Show the rows not linked to a customer",
                    "title": f"{t['source']} > {t['table']}: rows not linked to a customer",
                    "detail": f"{t['rows']} of {t['of']} rows have a {t['column']} that matches no customer "
                              f"(e.g. {', '.join(t['examples'])}), so they cannot be tied to anyone."})
    groups = rawview.same_person_groups()
    if groups:
        biggest = groups[0]
        names = rawview.names(biggest["customers"])
        who = next((n for n in names.values() if n), biggest["customers"][0])
        out.append({"key": "several", "count": len(groups), "ask": "Find people with dual accounts",
                    "title": "Same person under several customer IDs",
                    "detail": f"{len(groups)} people appear under more than one ID (same "
                              f"{', '.join(sorted({s for g in groups for s in g['shared']}))}). Biggest: {who}, "
                              f"{len(biggest['customers'])} IDs."})
    hints = unmapped()
    per_source = defaultdict(list)
    for p, r in records.items():
        per_source[r["source"]].append(r)
    for field, label in DETAILS:
        worst = []
        for source, rows in per_source.items():
            lacking = sum(1 for r in rows if r["values"].get(field) in (None, ""))
            if lacking and lacking * 10 >= len(rows):  # a tenth or more
                sent = next((h for h in hints if h["source"] == source and h["looks_like"] == field), None)
                worst.append(f"{source} {lacking} of {len(rows)}" + (
                    f" (the data is there in {sent['table']} > {sent['column']}, which is not mapped)" if sent else ""))
        if worst:
            n = len(missing(field))
            out.append({"key": f"missing:{field}", "count": n, "ask": f"Show customers without {label}",
                        "title": f"Customers without {label}", "detail": "; ".join(worst) + "."})
    if hints:
        out.append({"key": "unmapped", "count": len(hints), "ask": "Which columns are not mapped?",
                    "title": "Customer details sent but not mapped",
                    "detail": "; ".join(f"{h['source']} > {h['table']} > {h['column']} looks like "
                                        f"{h['looks_like'].replace('dob', 'date of birth')}" for h in hints[:4])
                              + ". Mapping them in Studio > Field mapping lets Lumina read them."})
    for check, label in (("mobile", "mobile numbers that are not 10 digits"), ("email", "emails that look wrong"),
                         ("dob", "dates of birth that cannot be right"), ("pincode", "PIN codes that are not 6 digits")):
        bad = odd(check)
        if bad:
            out.append({"key": f"odd:{check}", "count": len(bad), "ask": f"Show customers with odd {check_word(check)}",
                        "title": label[0].upper() + label[1:], "detail": f"{len(bad)} customers."})
    return sorted(out, key=lambda f: -f["count"])


def check_word(check):
    return {"mobile": "mobile numbers", "email": "emails", "dob": "dates of birth", "pincode": "PIN codes"}[check]


def listing(user, key, skip=0, show=MAX_LISTED):
    """(lines, [customer IDs on this page], total) for one finding."""
    from accounts.roles import can

    pii = can(user, "view_pii")
    records = rawview.records()
    if key == "unlinked":
        lines = []
        for t in unlinked():
            lines.append(f"- {t['source']} > {t['table']}: {t['rows']} of {t['of']} rows, {t['column']} like "
                         f"{', '.join(t['examples'])}")
        return lines, [], len(lines)
    if key == "unmapped":
        return ([f"- {h['source']} > {h['table']} > {h['column']}: looks like "
                 f"{h['looks_like'].replace('dob', 'date of birth')}" for h in unmapped()], [], len(unmapped()))
    kind, _, field = key.partition(":")
    people = odd(field) if kind == "odd" else missing(field) if kind == "missing" else []
    page = people[skip:skip + show]
    lines = []
    for p in page:
        r = records[p]
        name = r["values"].get("name") or ""
        value = r["values"].get(field) if kind == "odd" and pii else None
        lines.append(f"- {p}: {name}" + (f" ({value})" if value not in (None, "") else "") + f" [{r['source']}]")
    return lines, page, len(people)
