"""Answer cards: a customer briefing and a data summary, built straight from the data with no model.

A card is shown by the assistant panel as a small panel of its own:
    {"kind": "customer" | "summary", "title", "subtitle",
     "stats": [[label, value]],                       big numbers along the top
     "sections": [{"title", "id"?, "rows": [[label, value]]}],   one block per record or list
     "flags": [{"tone": "warn" | "info", "text"}],    things to check
     "actions": [{"label", "ask"}]}                   buttons that ask the next question
The same facts are also given as plain text (the "answer"), so chat history, search and follow-ups keep working.
Customer details are masked for roles without view_pii; compliance columns are shown only with view_compliance.
"""
import re
from collections import Counter

from . import rawview, tools as toolbox

MOST_RECORDS = 6  # a name matching more records than this is a list to narrow down, not one briefing
SHOWN = [("mobile", "Mobile"), ("email", "Email"), ("dob", "Date of birth"), ("gender", "Gender"),
         ("city", "City"), ("state", "State"), ("pincode", "PIN code")]
PII = {"mobile", "email", "dob"}
# Columns worth a line in a briefing, found by name in any table a source sent: (words in the column, label).
EXTRA = [(("amlstatus",), "AML status"), (("politicallyexposed",), "Politically exposed"),
         (("customersegment", "segment"), "Segment"), (("occupation",), "Occupation"),
         (("riskcategory",), "Risk category")]
COMPLIANCE = ("aml", "politicallyexposed", "risk")


def _norm(text):
    return re.sub(r"[^a-z]", "", str(text or "").lower())


def _shown(user, field, value):
    value = str(value)
    return value if toolbox.can(user, "view_pii") or field not in PII else toolbox.masked(field, value)


def _problems(values):
    """What is wrong or missing in one record's details, as short phrases."""
    from compliance.services import today

    from .insights import EMAIL, _dob_ok, _mobile_ok, _pin_ok

    on = today()
    checks = {"mobile": (_mobile_ok, "mobile is not a valid 10-digit number"),
              "email": (lambda v: bool(EMAIL.match(str(v).strip())), "email looks wrong"),
              "dob": (lambda v: _dob_ok(v, on), "date of birth cannot be right"),
              "pincode": (_pin_ok, "PIN code is not 6 digits")}
    out = [why for field, (ok, why) in checks.items() if values.get(field) not in (None, "") and not ok(values[field])]
    lacking = [label.lower() for field, label in SHOWN[:3] if values.get(field) in (None, "")]
    if lacking:
        out.append("no " + (", ".join(lacking[:-1]) + " or " + lacking[-1] if len(lacking) > 1 else lacking[0]))
    return out


def _extra_facts(user, people):
    """[[label, value]] from columns such as AML status or segment, first value found, masked as source_rows is."""
    seen = {}
    allowed = toolbox.can(user, "view_compliance")
    for person in people:
        for row in rawview.rows_of(user, person):
            for column, value in row["values"].items():
                key = _norm(column)
                for words, label in EXTRA:
                    if label in seen or not any(w in key for w in words):
                        continue
                    if any(w in key for w in COMPLIANCE) and not allowed:
                        continue
                    seen[label] = str(value)
    return [[label, seen[label]] for _, label in EXTRA if label in seen]


def brief(user, who):
    """The briefing card for a name or ID, from the rows the sources sent (before matching has run), or None when
    nothing matches or the name matches too many records to brief on at once."""
    hits, _ = rawview.find(who, most=MOST_RECORDS + 1)
    if not hits or len(hits) > MOST_RECORDS:
        return None
    found = rawview.records()
    groups = {p: g for g in rawview.same_person_groups() for p in g["customers"]}
    people = list(dict.fromkeys(p for h in hits for p in groups.get(h["person"], {"customers": [h["person"]]})["customers"]))
    people = people[:MOST_RECORDS]
    named = {h["person"] for h in hits}
    name = next((str(found[p]["values"].get("name") or "") for p in people if found[p]["values"].get("name")), who)

    sections, flags = [], []
    for p in people:
        values = found[p]["values"]
        rows = [[label, _shown(user, field, values[field])] for field, label in SHOWN if values.get(field) not in (None, "")]
        if p not in named and values.get("name"):
            rows.insert(0, ["Name", str(values["name"])])
        sections.append({"title": found[p]["source"], "id": p, "rows": rows or [["Details", "none sent"]]})
        problems = _problems(values)
        if problems:
            flags.append({"tone": "warn", "text": f"{p}: " + "; ".join(problems) + "."})

    linked = [g for g in {id(groups[p]): groups[p] for p in people if p in groups}.values()]
    for g in linked:
        ids = [p for p in g["customers"] if p in people]
        flags.insert(0, {"tone": "info", "text": f"Same person under {len(ids)} IDs ({', '.join(ids)}): shared "
                                                  f"{', '.join(g['shared'])}."})
    alone = [p for p in people if p not in groups]
    if linked and alone:
        flags.insert(len(linked), {"tone": "info", "text": f"{', '.join(alone)}: same name, but nothing links "
                                                           "them to the others, so maybe a different person."})
    elif len(alone) > 1:
        flags.insert(0, {"tone": "info", "text": f"{len(alone)} records with this name, and nothing links them: "
                                                 "they may be different people."})
    for field, label in (("dob", "date of birth"), ("mobile", "mobile"), ("email", "email")):
        values = {re.sub(r"\W", "", str(found[p]["values"].get(field) or "")).lower() for p in people} - {""}
        if len(values) > 1 and any(p in groups for p in people):
            flags.append({"tone": "warn", "text": f"The records disagree on {label}."})
    if not any(found[p]["pan_fp"] for p in people):
        flags.append({"tone": "warn", "text": "No PAN on file: ask for it before opening a product or changing details."})
    else:
        for p in people:
            kyc = rawview.kyc(p).get("kyc")
            if kyc:
                status = {"verified": "verified", "due_soon": "due soon", "overdue": "OVERDUE"}.get(kyc["status"],
                                                                                                   kyc["status"])
                flags.append({"tone": "warn" if kyc["status"] != "verified" else "info",
                              "text": f"KYC {status} (re-KYC due {kyc['re_kyc_due']})."})
                break

    # Facts such as AML status only from records known to be this person, not from a namesake.
    extra = _extra_facts(user, [p for p in people if p in groups] or people[:1] if linked or len(people) > 1 else people)
    sources = sorted({found[p]["source"] for p in people})
    card = {"kind": "customer", "title": name,
            "subtitle": f"{len(people)} record{'s' if len(people) != 1 else ''} in {len(sources)} "
                        f"source{'s' if len(sources) != 1 else ''}",
            "stats": extra, "sections": sections, "flags": flags,
            "actions": ([{"label": f"Compare {people[0]} and {people[1]}", "ask": f"Compare {people[0]} and {people[1]}"}]
                        if len(people) >= 2 else [])
                       + [{"label": f"Details of {p}", "ask": f"Show details of {p}"} for p in people[:2]]}
    return {"answer": text(card), "card": card, "tools": ["find_customer", "source_rows"], "people": people,
            "quick": True, "suggestions": [a["ask"] for a in card["actions"]]}


def summary(user):
    """The data summary card: totals, sources, top places and the biggest problems."""
    from .insights import summary as findings

    t = toolbox.customer_totals(user)
    built = rawview.built()
    stats = [["Customer records", f"{t['source_records']:,}"]]
    if t.get("likely_people"):
        stats.append(["About people", f"{t['likely_people']:,}"])
    elif built:
        stats.append(["Customers", f"{t['customers']:,}"])
    by_source = t.get("by_source_system") or {}
    stats.append(["Sources", str(len(by_source))])
    sections = []
    if by_source:
        sections.append({"title": "By source", "rows": [[s, f"{n:,}"] for s, n in by_source.items()]})
    if t.get("by_trust_band"):
        sections.append({"title": "By trust band", "rows": [[b, f"{n:,}"] for b, n in t["by_trust_band"].items()]})
    if not built:
        states = Counter(str(r["values"].get("state") or "").strip().title() for r in rawview.records().values())
        states.pop("", None)
        if states:
            sections.append({"title": "Top states", "rows": [[s, f"{n:,}"] for s, n in states.most_common(5)]})
    flags = [{"tone": "warn", "text": f"{f['title']}: {f['detail']}"} for f in (findings() if not built else [])[:4]]
    if built:
        q = toolbox.data_quality_summary(user)
        flags += [{"tone": "warn", "text": f"{d['key']}: {d['below']} records below the minimum"}
                  for d in q["dimensions"] if d.get("below")][:4]
    read = rawview.read_at() if not built else None
    card = {"kind": "summary", "title": "Customer data summary",
            "subtitle": f"Read {read:%d %b %Y, %H:%M}" if read else "From Lumina's matched customer records",
            "stats": stats, "sections": sections, "flags": flags,
            "actions": [{"label": "What looks wrong?", "ask": "What looks wrong in our data?"},
                        {"label": "Customers by source", "ask": "Customers by source"},
                        {"label": "Dual accounts", "ask": "Find people with dual accounts"}]}
    return {"answer": text(card), "card": card, "tools": ["customer_totals"], "people": [], "quick": True,
            "suggestions": [a["ask"] for a in card["actions"]]}


def compare(user, a, b):
    """Two records side by side: each detail marked same, different, or sent by only one of them."""
    got = toolbox.compare_customers(user, a, b)
    if "error" in got:
        return None
    sources = {}
    if not rawview.built():
        found = rawview.records()
        sources = {p: found[p]["source"] for p in (a, b) if p in found}
    table, counts = [], Counter()
    for d in got["details"]:
        first, second = str(d["first"] or ""), str(d["second"] or "")
        if not first and not second:
            continue
        state = "same" if d["same"] else "only" if not (first and second) else "different"
        counts[state] += 1
        table.append([d["field"], first or "–", second or "–", state])
    table.sort(key=lambda row: {"different": 0, "only": 1, "same": 2}[row[3]])  # what to look at first
    card = {"kind": "compare", "title": f"{a} vs {b}", "subtitle": got.get("verdict", ""),
            "stats": [["Same", str(counts["same"])], ["Different", str(counts["different"])],
                      ["In one only", str(counts["only"])]],
            "columns": [{"id": a, "source": sources.get(a, "")}, {"id": b, "source": sources.get(b, "")}],
            "table": table, "flags": [],
            "actions": [{"label": f"Brief me on {a}", "ask": f"Brief me on {a}"},
                        {"label": f"Brief me on {b}", "ask": f"Brief me on {b}"}]}
    lines = [f"{a} vs {b}:"] + [f"- {f}: {x} | {y} ({st if st != 'only' else 'in one only'})" for f, x, y, st in table]
    lines.append(card["subtitle"])
    return {"answer": "\n".join(lines), "card": card, "tools": ["compare_customers"], "people": [a, b],
            "quick": True, "suggestions": [x["ask"] for x in card["actions"]]}


def text(card):
    """The card as plain lines, for chat history, search and the model's context."""
    lines = [card["title"] + (f" ({card['subtitle']})" if card.get("subtitle") else "")]
    if card.get("stats"):
        lines.append(" · ".join(f"{label}: {value}" for label, value in card["stats"]))
    for s in card.get("sections") or []:
        lines.append(s["title"] + (f" {s['id']}" if s.get("id") else "") + ":")
        lines += [f"- {label}: {value}" for label, value in s["rows"]]
    if card.get("flags"):
        lines.append("To check:")
        lines += [f"- {f['text']}" for f in card["flags"]]
    return "\n".join(lines)


SUMMARY = re.compile(r"^(?:please )?(?:(?:give|show|tell) me )?(?:an? |the )?(?:quick |short )?(?:data )?"
                     r"(?:summary|overview|snapshot)(?: of)?(?: (?:our|the|my|all|this bank'?s?))?(?: customer)?"
                     r"(?: data(?:base)?| customers| records)?[?.!]*$"
                     r"|^(?:please )?(?:summari[sz]e|give an overview of) (?:our|the|my|all) (?:customer )?"
                     r"(?:data(?:base)?|customers|records)[?.!]*$"
                     r"|^(?:how does|how is) (?:our|the) (?:customer )?data look(?:ing)?[?.!]*$", re.I)
