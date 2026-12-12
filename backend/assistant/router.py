"""Quick answers: common questions answered straight from the tools, with no language model.

"Brief me on Rohan Kumar", "KYC status of C-10023", "trust score of Rohan", "find Priya", "what is waiting", "data
quality" are recognised by simple patterns. The tool runs as the person asking and the answer is written from its
result by a template, so it is exact, instant and costs no AI time; it works even when the model is switched off.
Anything else (or a pattern whose customer is unclear, like "brief me on him") goes to the model.
"""

import re

from . import rawview, tools as toolbox

_WHO = r"(?P<who>[\w .'@-]{2,80}?)"
PATTERNS = [
    ("average", re.compile(r"^(?:what is |what's |show |give me )?(?:the )?(?:average|avg|mean)\s+"
                           r"(?P<measure>age|trust score|trust)(?:\s+of)?(?:\s+(?:the|our|all))?(?:\s+(?:customers|people|clients))?"
                           r"(?:\s+(?:by|per|in each|for each|across)\s+(?P<group>state|city|source system|source|system|"
                           r"gender|kyc status|kyc|trust band|band|residency|country))?[?.!]*$", re.I)),
    ("dual", re.compile(r"^.*\b(?:dual|double|multiple|duplicate|two|2|several|more than one)\s+"
                        r"(?:accounts?|customer ids?|ids|records?|profiles?)\b.*$", re.I)),
    ("activity", re.compile(r"^(?:how many|number of|count(?: of)?|show|list)?\s*(?:customers|people|clients)?\s*"
                            r"(?:are\s+)?(?:active|inactive|dormant|closed)(?:\s+(?:customers|people|clients|accounts))?"
                            r"(?:\s+(?:are there|do we have|we have))?[?.!]*$", re.I)),
    ("place", re.compile(r"^(?:how many|number of|count(?: of)?|list(?: the)?|show(?: the)?|which|who are the)?\s*"
                         r"(?:customers|people|persons|clients|users)\s+(?:are there\s+|are\s+|do we have\s+|we have\s+|live\s+|"
                         r"living\s+|from\s+|based\s+)?(?:in|from|at)\s+(?P<where>[\w .&-]{2,40}?)[?.!]*$", re.I)),
    ("total", re.compile(r"^(?:how many|number of|total|count(?: of)?)\s+(?:customers|people|clients)"
                         r"(?:\s+(?:are there|do we have|we have|in total|are using|use lumina|in lumina|total))?[?.!]*$",
                         re.I)),
    ("briefing", re.compile(rf"^(?:please )?(?:brief me on|briefing (?:for|on)|before (?:i )?(?:call|meet|speak to))"
                            rf"\s+{_WHO}[?.!]*$", re.I)),
    ("kyc", re.compile(rf"^(?:is |what is |what's )?(?:the )?kyc(?: status)?(?: up to date)?(?: of| for)?"
                       rf"\s+{_WHO}(?: up to date)?[?.!]*$", re.I)),
    ("trust", re.compile(rf"^(?:what is |what's |why is )?(?:the )?trust score(?: low| high)?(?: of| for)?"
                         rf"\s+{_WHO}(?: low| high)?[?.!]*$", re.I)),
    ("details", re.compile(rf"^(?:please )?(?:show|give|get|tell me|what are)?(?: me)?(?: the| all)?(?: full)? "
                           rf"?(?:details|profile|record|info|information)(?: of| for| about| on)\s+{_WHO}[?.!]*$", re.I)),
    ("about", re.compile(rf"^(?:please )?(?:(?:tell|show) me |give me )?(?:what (?:do )?(?:we|you) know|everything"
                         rf"(?: we know| you know)?|all (?:we know|you have)|what can you tell me|who is|about|(?<=me )about)"
                         rf"(?: about| on| for)?\s+{_WHO}[?.!]*$", re.I)),
    ("field", re.compile(rf"^(?:(?:what(?: is|'s)|show|give me|get|tell me)(?: me)? )?(?:the )?(?P<field>pan|aadhaar|mobile(?: number)?|"
                         rf"phone(?: number)?|email(?: id| address)?|date of birth|dob|address|age)(?: number)?"
                         rf"(?: of| for)\s+{_WHO}[?.!]*$", re.I)),
    ("change", re.compile(r"^(?:please )?(?:change|update|edit|delete|remove|modify|set|correct|fix|merge|add)\b.*$",
                          re.I)),
    ("sources", re.compile(r"^(?:which|what|list(?: the| all)?|show(?: the| all)?)(?: are)?(?: the| our| all)?\s*"
                           r"(?:source systems|sources|systems|data sources)(?: do we| does lumina)?(?: read| use| have)?"
                           r"(?: customer data from| data from| from)?[?.!]*$|^where does (?:the |our )?(?:customer )?data "
                           r"come from[?.!]*$", re.I)),
    ("per", re.compile(r"^(?:how many )?(?:customers|people|clients)(?: are there| do we have| come| are)?\s+(?:per|by|"
                       r"in each|for each|from each|across|from every|in every)\s+(?P<group>state|city|source system|source|system|kyc status|kyc|trust band|band|gender|age(?: band)?|"
                       r"country|residency)[?.!]*$", re.I)),
    # "find Priya", and the everyday ways of asking whether a customer exists: "check if we have Aarav Gupta",
    # "do we have a customer named Priya?", "is there a customer called Rohan in our records".
    ("find", re.compile(
        r"^(?:please |can you |could you )?(?:"
        r"(?:(?:find|search|search for|look up|lookup|check for|check)"
        r"(?: if| whether)?(?: we have| we've got| there is| there's| there are| lumina has)?|"
        r"do we have|do you have|have we got|does lumina have)"
        r"(?: a| an| any)?(?: customer| customers| client| clients| person| people)?(?: named| called| by the name(?: of)?| for)?"
        # "is there" and "any" only with a customer word, so "is there anything waiting" is not read as a name
        r"|(?:is there|are there|any)(?: a| an| any)? (?:customer|customers|client|clients|person|people)"
        r"(?: named| called| by the name(?: of)?)?"
        rf")\s+{_WHO}(?: in (?:lumina|the system|our (?:system|records|data|database)))?[?.!]*$", re.I)),
    ("open_work", re.compile(r"^(?:what is |what's )?(?:waiting|pending|open work|pending work)[?.!]*$", re.I)),
    ("quality", re.compile(r"^(?:show )?(?:the )?data quality(?: summary)?[?.!]*$", re.I)),
]
VAGUE = {"him", "her", "them", "this customer", "that customer", "the customer", "this person", "customer", "it"}


def _one(user, who):
    """(person, None) for exactly one match, else (None, answer text)."""
    found = toolbox.find_customer(user, who)
    if "error" in found:
        return None, found["error"]
    people = found["customers"]
    if not people:
        return None, f"No customer matches '{who}'."
    if len(people) > 1:
        lines = [f"- {c['person']}: {c['name']}" + (f" (trust {c['trust_score']}, {c.get('band') or 'no band'})"
                 if c.get("trust_score") is not None else f" ({c['found_in']})" if c.get("found_in") else "")
                 for c in people]
        return None, "Several customers match. Ask again with the customer ID:\n" + "\n".join(lines)
    return people[0]["person"], None


def _briefing(user, person):
    b = toolbox.get_briefing(user, person)
    lines = [f"{person}: {b['headline']}"]
    lines += [f"- {a['title']} {a['action']}" for a in b["alerts"]]
    if b.get("talking_points"):
        lines.append("Talking points:")
        lines += [f"- {p}" for p in b["talking_points"]]
    if b.get("last_contact"):
        c = b["last_contact"]
        lines.append(f"Last contact: {c['channel']} on {c['at'][:10]} by {c['by']}.")
    return "\n".join(lines)


def _kyc(user, person):
    c = toolbox.get_customer(user, person)["kyc_and_consent"]
    kyc = c.get("kyc")
    if not c.get("has_pan"):
        lines = [f"{person} ({_name(user, person)}): no PAN on record, so KYC and consent cannot be matched."]
    elif not kyc:
        lines = [f"{person} ({_name(user, person)}): no KYC record found."]
    else:
        status = {"verified": "verified", "due_soon": "due soon", "overdue": "OVERDUE"}.get(kyc["status"], kyc["status"])
        lines = [f"{person} ({_name(user, person)}): KYC {status}. Last KYC {kyc['last_kyc']}, re-KYC due "
                 f"{kyc['re_kyc_due']}."]
        if "risk" in kyc:  # only for roles that may see compliance details
            lines.append(f"Risk: {kyc['risk']} (internal, do not share).")
    given = [f"{purpose}: {v['status']}" for purpose, v in (c.get("consents") or {}).items() if v]
    if given:
        lines.append("Consent: " + ", ".join(given) + ".")
    return "\n".join(lines)


def _details(user, person):
    """One customer's details as a list: golden record values, else the rows their source systems sent."""
    c = toolbox.get_customer(user, person)
    name = c.get("name") or next((r["values"].get("Name", "") for r in c.get("source_rows") or []), "")
    lines = [f"{person}" + (f": {name}" if name else ""),
             f"- Trust score: {c['score'] if c.get('score') is not None else 'none'}"
             + (f" ({c['band']})" if c.get("band") else "")]
    golden = [g for g in c["golden_record"] if g["value"]] if isinstance(c.get("golden_record"), list) else []
    if golden:
        lines.append("Golden record:")
        lines += [f"- {g['field']}: {g['value']}" + (" (sources disagree)" if g["sources_disagree"] else "")
                  for g in golden]
    for row in c.get("source_rows") or []:
        lines.append(f"From {row['source']} (record {row['record_key']}):")
        lines += [f"- {label}: {value}" for label, value in row["values"].items()]
    if not golden and not c.get("source_rows"):
        lines.append("No details on record yet.")
    kyc = _kyc(user, person).split("\n", 1)
    lines.append("KYC: " + kyc[0].split(": ", 1)[-1] + (f"\n{kyc[1]}" if len(kyc) > 1 else ""))
    if c.get("note"):
        lines.append(c["note"])
    return "\n".join(lines)


def _name(user, person):
    return toolbox._names([person]).get(person, "") or person


def _trust(user, person):
    c = toolbox.get_customer(user, person)
    lines = [f"{person} ({c['name']}): trust score {c['score']}, band {c['band'] or 'none'}."]
    if c.get("holds"):
        lines.append("Kept at Review because: " + ", ".join(c["holds"]) + ".")
    lines += [f"- {s['source']} record {s['key']}: {s['score']} ({s['band']})" for s in c["sources"]]
    return "\n".join(lines)


def _find(user, who):
    found = toolbox.find_customer(user, who)
    if "error" in found:
        return found["error"], []
    if not found["customers"]:
        return f"No customer matches '{who}'.", []
    # Customers found only in the rows a source sent have no trust score yet; say where they were found instead.
    lines = [f"- {c['person']}: {c['name']} (trust {c['trust_score']}, {c.get('band') or 'no band'}; "
             f"{', '.join(c['sources'])})" if "trust_score" in c else
             f"- {c['person']}: {c['name']} (in {c.get('found_in', 'a source system')})" for c in found["customers"]]
    if found.get("note"):
        lines.append(found["note"])
    return "\n".join(lines), [c["person"] for c in found["customers"]]


def _open_work(user):
    w = toolbox.open_work(user)
    kinds = w["open_by_kind"]
    lines = [f"Open: {', '.join(f'{n} {k}' for k, n in kinds.items()) or 'nothing'}; late follow-ups: "
             f"{w['late_follow_ups']}."]
    if "duplicates_to_review" in w:
        lines.append(f"Duplicates to review: {w['duplicates_to_review']}.")
    if "corrections_waiting" in w:
        lines.append(f"Corrections waiting for approval: {w['corrections_waiting']}.")
    return "\n".join(lines)


def _quality(user):
    q = toolbox.data_quality_summary(user)
    lines = [f"{q['records']} golden records; minimum score {q['quality_min']}."]
    lines += [f"- {d['key']}: average {d['average']}, {d['below']} below the minimum" for d in q["dimensions"]
              if d["average"] is not None]
    if q["fields"]:
        lines.append("Fields causing most problems: " + ", ".join(f["label"] for f in q["fields"][:5]) + ".")
    return "\n".join(lines)


def _total(user):
    t = toolbox.customer_totals(user)
    lines = [f"{t['customers']} customers ({t['source_records']} source records)."]
    if t["by_trust_band"]:
        lines.append("By trust band: " + ", ".join(f"{b} {n}" for b, n in t["by_trust_band"].items()) + ".")
    if t["by_source_system"]:
        lines.append("By source system: " + ", ".join(f"{s} {n}" for s, n in t["by_source_system"].items()) + ".")
    if t.get("note"):
        lines.append(t["note"])
    return "\n".join(lines)


def _dual(user):
    d = toolbox.customers_with_several(user)
    same = d["same_person_under_several_customer_ids"]
    lines = [f"{same['count']} people appear under more than one customer ID:"]
    for g in same["first"]:
        who = " and ".join(f"{c['person']} ({c['name']})" if c["name"] else c["person"] for c in g["customers"])
        lines.append(f"- {who}: same {', '.join(g['shared'])}")
    if same["count"]:
        lines.append("These are likely one person counted twice; a data steward can merge them in Matching.")
    products = d["customers_with_2_or_more_open_products"]
    if d["products_loaded"]:
        lines.append(f"{products['count']} customers hold 2 or more open accounts or products.")
        lines += [f"- {c['person']}: {c['name']} ({c['count']})" for c in products["first"]]
    else:
        lines.append("No accounts or products are loaded yet, so customers holding two bank accounts cannot be "
                     "counted.")
    return "\n".join(lines), [p for g in same["first"] for p in (c["person"] for c in g["customers"])]


GROUP_WORDS = {"source system": "source", "system": "source", "kyc status": "kyc", "band": "trust_band",
               "trust band": "trust_band"}


def _average(user, measure, group):
    measure = "age" if measure.lower() == "age" else "trust_score"
    group = GROUP_WORDS.get((group or "").lower(), (group or "none").lower())
    a = toolbox.customer_average(user, measure, group)
    if "error" in a:
        return a["error"]
    word = "age" if measure == "age" else "trust score"
    if a["overall_average"] is None:
        return a["note"]
    lines = [f"Average {word}: {a['overall_average']}" + (" years" if measure == "age" else "") + " overall."]
    if group != "none":
        lines.append(f"By {group.replace('_', ' ')}:")
        for r in a["groups"]:
            if r["average"] is None:
                lines.append(f"- {r['group']}: no {word} on record ({r['without_value']} customers)")
            else:
                extra = f", {r['without_value']} without" if r.get("without_value") else ""
                lines.append(f"- {r['group']}: {r['average']} ({r['customers']} customer"
                             f"{'' if r['customers'] == 1 else 's'}{extra})")
    return "\n".join(lines)


FIELD_LABELS = {"pan": "PAN", "aadhaar": "Aadhaar", "mobile": "Mobile", "phone": "Mobile", "email": "Email",
                "date of birth": "Date of birth", "dob": "Date of birth", "address": "Address", "age": "Date of birth"}


def _field(user, person, field):
    """One detail of one customer, as the details list shows it (masked the same way)."""
    label = FIELD_LABELS[field.split()[0].lower() if field.lower() not in FIELD_LABELS else field.lower()]
    wanted = [line for line in _details(user, person).splitlines() if line.startswith(f"- {label}:")]
    if not wanted:
        return f"{person}: no {label.lower()} on record."
    return f"{person}: " + "; ".join(dict.fromkeys(line[2:] for line in wanted))


def _sources(user):
    lines = []
    for s in toolbox.list_sources(user)["sources"]:
        state = "on" if s["enabled"] else "off"
        rows = sum(t["rows"] or 0 for t in s["tables"])
        synced = f", last read {s['last_synced_at']:%d %b %Y %H:%M}" if s.get("last_synced_at") else ""
        lines.append(f"- {s['name']} ({s['type']}, {state}): {len(s['tables'])} table(s), {rows} rows{synced}")
    return (f"Lumina reads customer data from {len(lines)} system(s):\n" + "\n".join(lines)) if lines else \
        "No source systems are connected yet."


PER_WORDS = {"source system": "source", "system": "source", "kyc status": "kyc", "band": "score", "trust band": "score",
             "age band": "age"}


def _per(user, group):
    if group.lower() in ("state", "city"):
        # Counted where places are read (PIN code, address or state field), the same as "customers in Pune".
        a = toolbox.customer_average(user, "age", group.lower())
        if "error" in a:
            return a["error"]
        rows = sorted(((r["group"], r["customers"] + (r.get("without_value") or 0)) for r in a["groups"]),
                      key=lambda x: (-x[1], x[0]))
        lines = [f"{sum(n for _, n in rows)} customers by {group.lower()}:"]
        return "\n".join(lines + [f"- {g}: {n}" for g, n in rows])
    counted = toolbox.count_customers(user, PER_WORDS.get(group.lower(), group.lower()))
    if "error" in counted:
        return counted["error"]
    lines = [f"{counted['customers']} customers by {counted['grouped_by'].lower()}:"]
    lines += [f"- {c['group']}: {c['customers']}" for c in counted["counts"]]
    return "\n".join(lines)


CHANGE = ("I can only read Lumina data, not change it. To change a customer's details, open the customer's page "
          "(Customers); to merge duplicates, use Matching; data rules are in Data quality.")


def _activity(user):
    a = toolbox.customers_by_activity(user)
    if a["note"]:
        return f"{a['customers']} customers in Lumina. {a['note']}"
    lines = [f"{a['active']} active customers (at least one active account or product), of {a['customers']}.",
             f"Dormant: {a['dormant']}. All products closed: {a['closed']}. "
             f"With an overdue product: {a['with_overdue_product']}."]
    if a["no_products_loaded"]:
        lines.append(f"{a['no_products_loaded']} customers have no account or product loaded.")
    return "\n".join(lines)


def _place(user, where):
    found = toolbox.customers_by_place(user, where)
    kind = "state" if "state" in found else "city"
    lines = [f"{found['customers']} customer{'' if found['customers'] == 1 else 's'} in {found[kind]}."]
    for c in found["first"]:
        how = f" (state from {c['state_from']})" if c["state_from"] and c["state_from"] != "state field" else ""
        lines.append(f"- {c['person']}: {c['name']}{', ' + c['city'] if c.get('city') else ''}{how}")
    if found["note"]:
        lines.append(found["note"])
    return "\n".join(lines), [c["person"] for c in found["first"]]


WHICH_SOURCE = re.compile(r"\b(?:which|what)\s+(?:source|system|source system)s?\s+(?:has|have|holds?|sends?|gives?)\s+"
                          r"(?:the\s+)?(?:more|most|fewer|less|least|highest|lowest)\b", re.I)


GREETING = re.compile(r"^(?:hi+|hello+|hey+|hai|hii+|namaste|namaskar|good (?:morning|afternoon|evening)|"
                      r"hi there|hello there|yo)\b[\s!.,?]*(?:lumi(?: ai)?)?[\s!.,?]*$", re.I)
THANKS = re.compile(r"^(?:thanks?(?: you)?|thank u|thx|ty|ok(?:ay)?(?: thanks?)?|great|nice|cool|got it|super)"
                    r"[\s!.,]*(?:lumi(?: ai)?)?[\s!.,]*$", re.I)
HELP = re.compile(r"^(?:help|what can you do|what do you do|who are you|what are you|how can you help(?: me)?|"
                  r"what can i ask(?: you)?|what (?:questions|things) can i ask(?: you)?|how do i use (?:you|this))"
                  r"[\s?!.]*$", re.I)
SAMPLES = ["How many customers are there?", "Customers in Pune", "What looks wrong in our data?",
           "Find people with dual accounts"]


def small_talk(question):
    """A quick reply to a greeting, a thank-you or "what can you do?", or None."""
    text = " ".join(str(question or "").split())
    if GREETING.match(text):
        answer = ("Hi! I'm Lumi AI. Ask me about this bank's customers: how many there are, who is in a city, "
                  "one customer's details, or what looks wrong in the data.")
    elif THANKS.match(text):
        answer = "You're welcome. Ask me anything else about your customers."
    elif HELP.match(text):
        answer = ("I'm Lumi AI. I answer questions about this bank's customers from Lumina's own data, for example:\n"
                  "- Counts: \"How many customers are there?\", \"Customers by source\"\n"
                  "- Places and conditions: \"Customers in Pune\", \"Female customers with overdue KYC\"\n"
                  "- One customer: \"Show details of AXC1004699\", \"Find Sneha Verma\"\n"
                  "- Data problems: \"What looks wrong in our data?\", \"Find people with dual accounts\"\n"
                  "Then follow up: \"show more\", \"the first one\", \"which of them are female?\"")
    else:
        return None
    return {"answer": answer, "tools": [], "people": [], "quick": True, "suggestions": list(SAMPLES)}


def quick_answer(user, question, context=None):
    """{answer, tools, people, quick: True, context} for a recognised question (or a follow-up to the last answer,
    see followup.py), else None. context is what the next question may refer to."""
    from .followup import follow_up, from_conditions
    from .language import to_english

    question = to_english(question)  # Hindi and Telugu question words, in either script

    got = small_talk(question)  # "hi", "thanks", "what can you do": no data and no model needed
    if got is None and context:
        got = follow_up(user, question, context)
    if got is None:
        from . import cards

        if cards.SUMMARY.match(" ".join(question.split())):
            got = cards.summary(user)  # "summary of our data": one card with totals, sources, places, problems
    if got is None:
        from .followup import insight_answer

        got = insight_answer(user, question)  # "what looks wrong in our data?" and its lists
    if got is None and WHICH_SOURCE.search(question):
        got = _quick(user, "customers by source")  # "which source has more customers?": the same counts, compared
        if got is not None:
            counts = [(m.group(1), int(m.group(2))) for m in re.finditer(r"^- (.+?): (\d+)\s*$", got["answer"], re.M)]
            if len(counts) >= 2:
                counts.sort(key=lambda c: -c[1])
                (top, n), (second, m) = counts[0], counts[1]
                got["answer"] += (f"\n{top} has the most: {n - m} more than {second}." if n != m
                                  else f"\n{top} and {second} have the same number.")
    if got is None:
        got = _quick(user, question)
    if got is None:
        from .followup import column_answer

        got = column_answer(user, question)  # any column the sources sent: "customers with AML status ..."
    if got is None:
        got = from_conditions(user, question)
    if got is not None and "context" not in got:
        people = got.get("people") or []
        got["context"] = {"people": people[:10], **({"person": people[0]} if len(people) == 1 else {})}
    if got is not None:
        from .followup import chart, suggestions

        got["open"] = "page" if rawview.built() else "ask"  # customer IDs open their page only once matching has run

        if not got.get("source"):
            from .rawview import source_line

            got["source"] = source_line(got.get("tools"))
        asked = question.strip(" ?.!").lower()
        got["suggestions"] = [q for q in (got.get("suggestions") or suggestions(got)) if q.strip(" ?.!").lower() != asked]
        drawn = chart(got)
        if drawn:
            got["chart"] = drawn
    return got


# ---------- conversations, comparisons, trust reasons, dates ----------

_ID = r"(?P<{0}>c-?\d{{4,6}}|[a-z_]*\d[a-z0-9_-]{{2,30}}|[a-z][a-z .'-]{{1,40}}?)"
EXTRA = [
    ("compare", re.compile(r"^(?:please )?compare\s+" + _ID.format("a") + r"\s+(?:and|with|vs\.?|versus|to)\s+"
                           + _ID.format("b") + r"[?.!]*$", re.I)),
    ("why_trust", re.compile(r"^(?:why is|why's|explain|reason for|how is)\s+(?:the\s+)?(?:trust(?: score)?\s+(?:of|for)\s+"
                             + _ID.format("a") + r"|" + _ID.format("b") + r"(?:'s)?\s+trust(?: score)?)"
                             r"(?:\s+(?:so\s+)?(?:low|high|calculated|worked out))?[?.!]*$", re.I)),
    ("late", re.compile(r"^.*\b(?:late|overdue|missed|pending|open)\s+follow[- ]?ups?\b.*$|"
                        r"^.*\bfollow[- ]?ups?\s+(?:are\s+)?(?:late|overdue|pending|open)\b.*$", re.I)),
    ("complaints", re.compile(r"^(?:.*\b(?P<a>c-?\d{4,6})\b.*\bcomplain\w*\b.*|.*\bcomplain\w*\b.*?"
                              r"(?:\b(?:of|from|by)\s+(?P<a2>c-?\d{4,6}|[a-z][a-z .'-]{1,40}?))?)[?.!]*$", re.I)),
    ("interactions", re.compile(r"^(?:show |list |what are |recent )?(?:the )?(?:interactions|conversations|calls)"
                                r"(?:\s+(?:with|of|for)\s+" + _ID.format("a") + r")?[?.!]*$", re.I)),
    ("kyc_due", re.compile(r"^.*\bkyc\b.*\b(?:due|expir\w*)\b.*?(?:next|in|within)\s+(?P<n>\d{1,4})\s*(?P<unit>days?|"
                           r"weeks?|months?)\b.*$|^.*\bkyc\b.*\bdue soon\b.*$", re.I)),
    ("new", re.compile(r"^.*\bnew customers\b(?:.*\b(?:last|past)\s+(?P<n>\d{1,4})?\s*(?P<unit>days?|weeks?|months?|"
                       r"year))?.*$|^.*\bcustomers (?:added|joined|created)\b(?:.*\b(?:last|past)\s+(?P<n2>\d{1,4})?\s*"
                       r"(?P<unit2>days?|weeks?|months?|year))?.*$", re.I)),
]
UNIT = {"day": 1, "week": 7, "month": 30, "year": 365}


def _days(n, unit, default=30):
    if not unit:
        return default
    return int(n or 1) * UNIT[unit.lower().rstrip("s")]


def _resolve(user, who):
    who = (who or "").strip(" .?!'")
    if not who or who.lower() in VAGUE:
        return None, None
    return _one(user, who)


def _interactions_answer(user, person="", kind="", late=False):
    got = toolbox.customer_interactions(user, person=person, kind=kind, late_only=late)
    what = ("late follow-ups" if late else "complaints" if kind == "complaint" else "logged conversations")
    whose = f" for {person}" if person else ""
    if not got["interactions"]:
        return f"No {what}{whose}." + ("" if person else " Staff log calls, emails and visits on a customer's page."), []
    lines = [f"{got['interactions']} {what}{whose} ({got['open']} open). Newest first:"]
    for i in got["latest"]:
        due = f", follow up by {i['follow_up_on']}" if i.get("follow_up_on") and i["state"] == "open" else ""
        lines.append(f"- {i['when']} {i['person']}{' ' + i['name'] if i['name'] and not person else ''}: "
                     f"{i['kind']} by {i['channel'].lower()}: {i['summary']} ({i['outcome']}, {i['state']}{due})")
    return "\n".join(lines), list(dict.fromkeys(i["person"] for i in got["latest"]))


def _why_trust(user, person):
    got = toolbox.explain_trust(user, person)
    lines = [f"{person} ({_name(user, person)}): trust score {got['trust_score']} ({got['band']}). "
             "Five rules, 20% each."]
    for r in got["records"]:
        lines.append(f"From {r['source']} (record {r['record']}), score {r['trust']}:")
        lines += [f"- {x['rule'].capitalize()}: {x['score']} - {x['why']}" for x in r["rules"]]
    if got["kept_at_review_because"]:
        lines.append("Held back because: " + "; ".join(got["kept_at_review_because"]))
    weak = sorted({x["rule"] for r in got["records"] for x in r["rules"] if (x["score"] or 0) < 50})
    if weak:
        lines.append("To raise it, fix: " + ", ".join(weak) + ".")
    return "\n".join(lines)


def _compare(user, a, b):
    got = toolbox.compare_customers(user, a, b)
    if "error" in got:
        return got["error"]
    lines = [f"{a} vs {b}:"]
    for d in got["details"]:
        mark = "same" if d["same"] else "different"
        lines.append(f"- {d['field']}: {d['first'] or '-'} | {d['second'] or '-'} ({mark})")
    lines.append(got["verdict"])
    return "\n".join(lines)


def _trend(user, what, days):
    got = toolbox.customer_trends(user, what, days)
    if what == "new_customers":
        lines = [f"{got['customers']} {got['what']}."]
        lines += [f"- {c['person']}: {c['name']}" for c in got["first"]]
        return "\n".join(lines), [c["person"] for c in got["first"]]
    lines = [f"{got['customers']} customers with {got['what']}; {got['already_overdue']} already overdue."]
    lines += [f"- {c['person']}: {c['name']}, due {c['due']}" for c in got["first"]]
    if not got["with_kyc_record"]:
        lines.append(f"None of the {got['customers_total']} customers has a KYC record matched by PAN yet.")
    return "\n".join(lines), [c["person"] for c in got["first"]]


USAGE = re.compile(r"^(?:show |what is |what's )?(?:the )?(?:ai|assistant|lumina ai) (?:usage|use|stats|statistics)"
                   r"(?: (?:this|last|past) (?P<n>\d{1,3})? ?(?P<unit>days?|weeks?|months?))?[?.!]*$", re.I)


def _usage(user, days):
    """How Lumina AI was used: questions, instant vs model answers, failures, busiest people. From the
    audit log, so only for roles that may read it."""
    from datetime import timedelta

    from django.utils import timezone

    from audit.models import AuditEvent

    since = timezone.now() - timedelta(days=days)
    events = list(AuditEvent.objects.filter(action=AuditEvent.AI_REQUEST, at__gte=since)
                  .values("actor_name", "detail"))
    asked = [e for e in events if (e["detail"] or {}).get("feature") == "assistant"]
    regex = [e for e in events if (e["detail"] or {}).get("feature") not in ("assistant", "assistant-feedback")]
    quick = sum(1 for e in asked if str(e["detail"].get("model", "")).startswith("none"))
    failed = sum(1 for e in asked if e["detail"].get("outcome") == "error")
    people = {}
    for e in asked:
        people[e["actor_name"]] = people.get(e["actor_name"], 0) + 1
    lines = [f"Lumi AI in the last {days} days: {len(asked)} customer questions, {len(regex)} regex requests.",
             f"- Instant answers (no model): {quick}", f"- Model answers: {len(asked) - quick - failed}",
             f"- Failed: {failed}"]
    if people:
        lines.append("Most questions: " + ", ".join(f"{n} ({c})" for n, c in
                                                     sorted(people.items(), key=lambda x: -x[1])[:5]))
    return "\n".join(lines)


def _extra(user, text):
    """Quick answers for conversations, comparisons, trust reasons and dates, or None."""
    usage = USAGE.match(text)
    if usage:
        if not toolbox.can(user, "view_audit"):
            return {"answer": "AI usage comes from the audit log, which your role cannot read.", "tools": [],
                    "people": [], "quick": True}
        return {"answer": _usage(user, _days(usage.group("n"), usage.group("unit"), default=7)), "tools": [],
                "people": [], "quick": True}
    for kind, pattern in EXTRA:
        m = pattern.match(text)
        if not m:
            continue
        g = m.groupdict()
        if kind == "compare":
            a, pa = _resolve(user, g["a"])
            b, pb = _resolve(user, g["b"])
            if a is None or b is None:
                return {"answer": pa or pb or "Name two customers to compare.", "tools": ["find_customer"],
                        "people": [], "quick": True}
            from . import cards

            return cards.compare(user, a, b) or {"answer": _compare(user, a, b), "tools": ["compare_customers"],
                                                 "people": [a, b], "quick": True}
        if kind == "why_trust":
            person, problem = _resolve(user, g.get("a") or g.get("b"))
            if person is None:
                return {"answer": problem, "tools": ["find_customer"], "people": [], "quick": True} if problem else None
            return {"answer": _why_trust(user, person), "tools": ["explain_trust"], "people": [person], "quick": True}
        if kind in ("late", "complaints", "interactions"):
            person = ""
            if g.get("a") or g.get("a2"):
                person, problem = _resolve(user, g.get("a") or g.get("a2"))
                if person is None:
                    if problem:
                        return {"answer": problem, "tools": ["find_customer"], "people": [], "quick": True}
                    person = ""
            answer, people = _interactions_answer(user, person, "complaint" if kind == "complaints" else "",
                                                  late=kind == "late")
            return {"answer": answer, "tools": ["customer_interactions"], "people": people, "quick": True}
        if kind == "kyc_due":
            answer, people = _trend(user, "kyc_due", _days(g.get("n"), g.get("unit")))
            return {"answer": answer, "tools": ["customer_trends"], "people": people, "quick": True}
        if kind == "new":
            days = _days(g.get("n") or g.get("n2"), g.get("unit") or g.get("unit2"), default=30)
            answer, people = _trend(user, "new_customers", days)
            return {"answer": answer, "tools": ["customer_trends"], "people": people, "quick": True}
    return None


def _quick(user, question):
    text = " ".join(str(question or "").split())
    got = _extra(user, text)
    if got is not None:
        return got
    for kind, pattern in PATTERNS:
        match = pattern.match(text)
        if not match:
            continue
        if kind == "change":
            return {"answer": CHANGE, "tools": [], "people": [], "quick": True}
        if kind == "sources":
            return {"answer": _sources(user), "tools": ["list_sources"], "people": [], "quick": True}
        if kind == "per":
            if not toolbox.can(user, "view_breakdown"):
                return None
            return {"answer": _per(user, match.group("group")), "tools": ["count_customers"], "people": [],
                    "quick": True}
        if kind == "average":
            if not toolbox.can(user, "view_breakdown"):
                return None
            answer = _average(user, match.group("measure"), match.group("group"))
            return {"answer": answer, "tools": ["customer_average"], "people": [], "quick": True}
        if kind == "dual":
            answer, people = _dual(user)
            return {"answer": answer, "tools": ["customers_with_several"], "people": people, "quick": True}
        if kind == "activity":
            return {"answer": _activity(user), "tools": ["customers_by_activity"], "people": [], "quick": True}
        if kind == "total":
            return {"answer": _total(user), "tools": ["customer_totals"], "people": [], "quick": True}
        if kind == "place":
            where = match.group("where").strip(" .?!")
            if re.search(r"\bbank$|^(?:lumina|total|all|here|this org(?:anisation|anization)?)$", where, re.I):
                # "customers in Axis Bank / our bank": this bank's own customers, i.e. the total.
                return {"answer": _total(user), "tools": ["customer_totals"], "people": [], "quick": True}
            from .followup import NOT_PLACE_WORDS

            if NOT_PLACE_WORDS & set(where.lower().split()):
                return None  # "customers in our customer data": not a place, so the model answers
            answer, people = _place(user, where)
            from .places import match as place_match

            kind_, name = place_match(where)
            return {"answer": answer, "tools": ["customers_by_place"], "people": people, "quick": True,
                    "context": {"filters": {kind_: name}, "people": people}}
        who = (match.groupdict().get("who") or "").strip(" .?!")
        if kind == "open_work":
            return {"answer": _open_work(user), "tools": ["open_work"], "people": [], "quick": True}
        if kind == "quality":
            return {"answer": _quality(user), "tools": ["data_quality_summary"], "people": [], "quick": True}
        if who.lower() in VAGUE:
            return None
        if kind == "find":
            answer, people = _find(user, who)
            return {"answer": answer, "tools": ["find_customer"], "people": people, "quick": True}
        if kind in ("briefing", "about") and not rawview.built():
            from . import cards

            card = cards.brief(user, who)  # every record of this person, side by side, with what to check
            if card is not None:
                return card
        person, problem = _one(user, who)
        if person is None:
            return {"answer": problem, "tools": ["find_customer"], "people": [], "quick": True}
        if kind == "field":
            return {"answer": _field(user, person, match.group("field")), "tools": ["find_customer", "get_customer"],
                    "people": [person], "quick": True}
        build, tool = {"briefing": (_briefing, "get_briefing"), "kyc": (_kyc, "get_customer"),
                       "details": (_details, "get_customer"), "about": (_details, "get_customer"),
                       "trust": (_trust, "get_customer")}[kind]
        return {"answer": build(user, person), "tools": ["find_customer", tool], "people": [person], "quick": True}
    return None
