"""Chat that continues: conditions in plain words, and follow-up questions about the last answer.

conditions("female customers in Pune with overdue KYC") -> {"gender": "Female", "city": "Pune", "kyc": "overdue"}
turns a question into find_customers filters without the model, so "how many active customers in AP with trust
below 50?" is answered at once.

Each answer carries a small context back to the browser ({filters, people, person}); the next question sends it
again. With it, follow-ups work like in other chat tools:
  "customers in Pune"            then  "which of them have overdue KYC?"   (keeps Pune, adds the KYC condition)
                                 then  "what about Kerala?"               (same conditions, other place)
                                 then  "show details of the first one"    (the first customer listed)
  "details of C-10001"           then  "his mobile" / "their KYC"          (the customer just shown)
The context holds only filter words and customer IDs the person was already shown, never personal values.
"""

import re

from . import tools as toolbox
from .places import match as place_match

MAX_PEOPLE = 10

# (pattern, filter, value). Checked on the lower-cased question.
WORDS = [
    (r"\b(?:overdue kyc|kyc (?:is |are )?overdue|kyc expired|re-?kyc (?:is )?(?:due|overdue))\b", "kyc", "overdue"),
    (r"\b(?:kyc (?:is )?due soon|due soon)\b", "kyc", "due_soon"),
    (r"\b(?:kyc (?:is )?verified|verified kyc|kyc done|kyc complete)\b", "kyc", "verified"),
    (r"\b(?:no kyc|without kyc|kyc missing|missing kyc)\b", "kyc", "no_record"),
    (r"(?<!in)\bactive\b", "activity", "active"),
    (r"\b(?:inactive|dormant)\b", "activity", "dormant"),
    (r"\b(?:closed accounts?|all closed)\b", "activity", "closed"),
    (r"\b(?:female|females|women|woman|ladies|lady)\b", "gender", "Female"),
    (r"(?<!fe)\b(?:male|males|men|man|gents)\b", "gender", "Male"),
    (r"\b(?:nri|nris|non-?resident)\b", "residency", "NRI"),
    (r"\b(?:senior citizens?|seniors|60\+|over 60|above 60|aged 60)\b", "age", "60_plus"),
    (r"\b(?:under 25|below 25|younger than 25|youth)\b", "age", "under_25"),
    (r"\bhome loans?\b", "product", "home_loan"),
    (r"\bpersonal loans?\b", "product", "personal_loan"),
    (r"\b(?:vehicle|car|auto) loans?\b", "product", "vehicle_loan"),
    (r"\bcredit cards?\b", "product", "credit_card"),
    (r"\bsavings? accounts?\b", "product", "savings"),
    (r"\bcurrent accounts?\b", "product", "current"),
    (r"\b(?:fixed deposits?|fds?|recurring deposits?)\b", "product", "deposit"),
    (r"\boverdue (?:loans?|emis?|payments?|cards?|products?|accounts?)\b", "has_overdue_product", "true"),
    (r"\b(?:high) trust\b|\btrust band (?:is )?high\b", "trust_band", "high"),
    (r"\b(?:good) trust\b|\btrust band (?:is )?good\b", "trust_band", "good"),
    (r"\b(?:low|lower|less|least|poor|bad|weak)(?:est)? trust\b|\btrust band (?:is )?low\b|\bquarantine", "trust_band",
     "low"),
    (r"\bin review\b|\btrust band (?:is )?review\b", "trust_band", "review"),
]
TRUST = re.compile(r"\b(?:trust(?: score)?|score)\D{0,12}?(?P<dir>below|under|less than|lower than|<|above|over|more than|"
                   r"greater than|higher than|>)\s*(?P<n>\d{1,3})\b")
PLACE = re.compile(r"\b(?:in|from|at|of|living in|based in)\s+(?P<where>[a-z][a-z .&-]{1,40}?)"
                   r"(?=\s+(?:with|who|having|and|that|whose|which|where|but|having)\b|\s*[?.!,]|\s*$)")
# Words never part of a place name: "customers in our customer data", "in both source systems" are not places.
NOT_PLACE_WORDS = {"data", "database", "system", "systems", "source", "sources", "record", "records", "detail",
                   "details", "information", "info", "summary", "both", "general", "table", "tables", "file", "files",
                   "list", "lists", "words", "way", "short", "simple", "brief", "customer", "customers", "people",
                   "report", "overview", "lumina", "lumi", "ai", "app", "application", "it", "that", "this", "which",
                   "first", "last", "once", "least", "most", "start", "end", "moment", "time", "present", "now"}
NOT_PLACES = {"kyc", "trust", "each", "them", "those", "these", "total", "all", "our bank", "lumina", "the bank",
              "this bank", "review", "quarantine", "detail", "details", "it", "him", "her", "this", "that"}
ASKS_FOR_PEOPLE = re.compile(r"\b(?:how many|number of|count|list|show|which|who|find|get|give)\b|"
                             r"\b(?:customers?|people|persons|clients)\b")
COUNT_WORDS = re.compile(r"\b(?:customers?|people|persons|clients|accounts?|them|those|these)\b")


def _sources():
    """{lower-case name or code: source name} of this bank's source systems."""
    out = {}
    for s in toolbox.list_sources(None)["sources"]:
        out[s["name"].lower()] = s["name"]
        out[s["code"].lower()] = s["name"]
        first = s["name"].split()[0].lower()
        if len(first) > 3 and first not in ("demo", "branch"):
            out.setdefault(first, s["name"])  # "flexcube", "salesforce"
    return out


def conditions(question):
    """find_customers filters named in a question, as far as plain words can tell."""
    text = " ".join(str(question or "").lower().split())
    found = {}
    for pattern, key, value in WORDS:
        if key not in found and re.search(pattern, text):
            found[key] = value
    for m in TRUST.finditer(text):
        found["trust_below" if m.group("dir") in ("below", "under", "less than", "lower than", "<") else
              "trust_above"] = m.group("n")
    sources = _sources()
    for word in sorted(sources, key=len, reverse=True):
        if re.search(rf"\b{re.escape(word)}\b", text):
            found["source"] = sources[word]
            break
    for m in PLACE.finditer(text):
        where = m.group("where").strip(" .")
        where = re.sub(r"\s+(?:customers?|people|clients|state|city|district)$", "", where)
        if (not where or where in NOT_PLACES or where.split()[0] in NOT_PLACES or where.endswith("bank")
                or NOT_PLACE_WORDS & set(where.split())
                or where in sources
                or any(re.fullmatch(p, where) for p, _, _ in WORDS)):
            continue
        kind, name = place_match(where)
        found.pop("state", None), found.pop("city", None)
        found[kind] = name
        break
    return found


def describe(filters):
    """'active, female customers in Pune with overdue KYC' style words for a set of filters."""
    bits = []
    for key in ("activity", "gender", "residency"):
        if key in filters:
            bits.append(filters[key].lower())
    words = ", ".join(bits)
    where = filters.get("state") or filters.get("city")
    extra = []
    if "kyc" in filters:
        extra.append({"overdue": "overdue KYC", "due_soon": "KYC due soon", "verified": "verified KYC",
                      "no_record": "no KYC record"}.get(filters["kyc"], f"KYC {filters['kyc']}"))
    if "trust_band" in filters:
        extra.append(f"{filters['trust_band']} trust")
    if "trust_below" in filters:
        extra.append(f"trust below {filters['trust_below']}")
    if "trust_above" in filters:
        extra.append(f"trust above {filters['trust_above']}")
    if "product" in filters:
        extra.append(f"a {filters['product'].replace('_', ' ')}")
    if "has_overdue_product" in filters:
        extra.append("an overdue product")
    if "age" in filters:
        extra.append({"60_plus": "aged 60 and over", "under_25": "under 25"}.get(filters["age"], filters["age"]))
    if "source" in filters:
        extra.append(f"in {filters['source']}")
    return (f"{words} customers" if words else "customers") + (f" in {where}" if where else "") + \
        (" with " + ", ".join(extra) if extra else "")


def filtered(user, filters, skip=0, show=toolbox.MAX_LISTED):
    """A quick answer for customers matching filters: count and a page of them, with the context to follow up."""
    from . import rawview

    scored = {"trust_band", "trust_below", "trust_above"} & set(filters)
    if scored and not rawview.built():  # trust scores come from matching; before it there are none to filter on
        return {"answer": "No customer has a trust score yet: trust scores are given when matching runs, and it has "
                          "not run for this bank. Once someone runs matching (Customers > Run matching), ask again.",
                "tools": ["find_customers"], "people": [], "quick": True, "context": {"filters": filters}}
    found = toolbox.find_customers(user, _skip=skip, _show=show, **filters)
    if "error" in found:
        return {"answer": found["error"], "tools": ["find_customers"], "people": [], "quick": True,
                "context": {"filters": filters}}
    n = found["customers"]
    lines = [f"{n} {describe(filters)}." if n != 1 else f"1 {describe(filters).replace('customers', 'customer', 1)}."]
    lines += [f"- {c['person']}: {c['name']}" if c.get("name") else f"- {c['person']}" for c in found["first"]]
    if found.get("note"):
        more = n - found["to"]
        lines.append(found["note"] + (f' Ask "show more" for the next {min(more, toolbox.MAX_LISTED)}'
                                      f' or "show all".' if more > 0 else ""))
    people = [c["person"] for c in found["first"]]
    return {"answer": "\n".join(lines), "tools": ["find_customers"], "people": people, "quick": True,
            "context": {"filters": filters, "people": people[:MAX_PEOPLE], "shown": found["to"], "total": n}}


def from_conditions(user, question):
    """A quick answer for a first question with conditions ("female customers in Pune with overdue KYC"), or None.
    Needs a word asking for customers and at least one condition; a lone place is left to the place answer."""
    text = str(question or "")
    if not ASKS_FOR_PEOPLE.search(text.lower()) or not COUNT_WORDS.search(text.lower()):
        return None
    filters = conditions(text)
    if not filters or not toolbox.can(user, "view_breakdown") and len(filters) > 1:
        return None
    return filtered(user, filters)


# ---------- follow-ups ----------

THEM = re.compile(r"\b(?:them|those|these|of them|among them|out of them|that list|of those|of these|the same)\b")
WHAT_ABOUT = re.compile(r"^(?:and |but |ok |okay )?(?:what about|how about|and|what of|same for|now)\s+(?:in |for |from )?"
                        r"(?P<rest>.+?)[?.!]*$")
ORDINAL = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4,
           "5th": 4, "last": -1, "top": 0}
ORDINAL_RE = re.compile(r"\b(?P<n>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last|top)\b(?: one| customer| person"
                        r"| record| result)?")
PRONOUN = re.compile(r"\b(?:him|her|his|their|them|this customer|that customer|the customer|this person|that person|"
                     r"same customer|it)\b")
FIELD = re.compile(r"\b(?P<field>pan|aadhaar|mobile|phone|email|date of birth|dob|address)\b")


def _about_one(user, person, question):
    """The question rewritten for one customer, answered by the quick router."""
    from .router import quick_answer

    text = question.lower()
    field = FIELD.search(text)
    if field:
        asked = f"{field.group('field')} of {person}"
    elif "kyc" in text or "consent" in text:
        asked = f"KYC status of {person}"
    elif "trust" in text or "score" in text:
        asked = f"trust score of {person}"
    elif re.search(r"\b(?:brief|call|meet|before i)\b", text):
        asked = f"brief me on {person}"
    else:
        asked = f"Show details of {person}"
    got = quick_answer(user, asked)
    if got is not None:
        got["context"] = {"person": person, "people": [person]}
    return got


MORE = re.compile(r"\b(?:show|list|give|see|get)?\s*(?:me\s+)?(?:more|next|all|remaining|rest|everyone|full list|"
                  r"all of them|the others|others)\b")
ALL = re.compile(r"\b(?:all|remaining|rest|everyone|full list|the others|others)\b")


def _int(value, default):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def follow_up(user, question, context):
    """A quick answer that continues the last one, or None to treat the question on its own."""
    if not isinstance(context, dict):
        return None
    text = " ".join(str(question or "").lower().split())
    filters = {k: str(v) for k, v in (context.get("filters") or {}).items() if k in toolbox.FILTERS}
    people = [str(p) for p in (context.get("people") or []) if p][:MAX_PEOPLE]
    person = str(context.get("person") or "") or (people[0] if len(people) == 1 else "")

    # The same for a list of a data problem ("customers with odd mobile numbers").
    insight = str(context.get("insight") or "")
    if insight and MORE.search(text) and not re.search(r"\bc-?\d+\b", text):
        if ALL.search(text):
            return insight_answer(user, "", insight, 0, toolbox.MAX_PAGE)
        count = re.search(r"\b(?:next|another|more)\s+(\d{1,3})\b", text)
        return insight_answer(user, "", insight, _int(context.get("shown"), 10), int(count.group(1)) if count else 10)

    # The same for a list from a source column ("customers with AML status Under Review").
    column = context.get("column") if isinstance(context.get("column"), dict) else None
    if column and MORE.search(text):
        asked = (str(column.get("name", "")), str(column.get("op", "=")), str(column.get("value", "")))
        if ALL.search(text):
            return column_answer(user, "", 0, toolbox.MAX_PAGE, asked)
        count = re.search(r"\b(?:next|another|more)\s+(\d{1,3})\b", text)
        return column_answer(user, "", _int(context.get("shown"), 10), int(count.group(1)) if count else 10, asked)

    # "show more", "next 10", "show all", "remaining": more of the same list.
    if filters and MORE.search(text):
        shown = _int(context.get("shown"), toolbox.MAX_LISTED)
        if ALL.search(text):
            return filtered(user, filters, 0, toolbox.MAX_PAGE)
        count = re.search(r"\b(?:next|another|more)\s+(\d{1,3})\b", text)
        return filtered(user, filters, shown, int(count.group(1)) if count else toolbox.MAX_LISTED)

    # "the first one", "the second customer": one of the customers just listed.
    ordinal = ORDINAL_RE.search(text)
    if ordinal and people and not re.search(r"\bc-?\d+\b", text):
        return _about_one(user, people[ORDINAL[ordinal.group("n")]], text)

    new = conditions(text)
    # "what about Kerala?", "and female ones?": the same question with one condition changed.
    about = WHAT_ABOUT.match(text)
    if filters and about:
        changed = conditions("customers " + about.group("rest")) or conditions(about.group("rest"))
        if not changed:
            kind, name = place_match(about.group("rest").strip(" ?.!"))
            changed = {kind: name}
        merged = {k: v for k, v in filters.items()
                  if k not in changed and not ({"state", "city"} & set(changed) and k in ("state", "city"))}
        return filtered(user, {**merged, **changed})
    # "which of them have overdue KYC?", "how many of those are female?": narrow the last list.
    # A question naming "customers" again with its own conditions is a new question, not a narrowing.
    fresh = re.search(r"\b(?:customers?|people|clients)\b", text) and not THEM.search(text)
    if filters and new and not fresh and (THEM.search(text) or re.match(r"^(?:and |only )?(?:which|how many|who)\b", text)):
        if {"state", "city"} & set(new):
            filters = {k: v for k, v in filters.items() if k not in ("state", "city")}
        return filtered(user, {**filters, **new})
    # "his mobile", "their KYC": the one customer just shown.
    if person and PRONOUN.search(text) and not re.search(r"\bc-?\d+\b", text):
        return _about_one(user, person, text)
    if person and FIELD.search(text) and len(text.split()) <= 4:  # "mobile?", "and the email"
        return _about_one(user, person, text)
    return None


def context_note(context):
    """A line for the model: what the last answer was about, so it can resolve "them" or "the first one"."""
    if not isinstance(context, dict):
        return ""
    bits = []
    if context.get("filters"):
        bits.append("the last answer listed " + describe({k: str(v) for k, v in context["filters"].items()}))
    if context.get("people"):
        bits.append("customers shown, in order: " + ", ".join(map(str, context["people"][:MAX_PEOPLE])))
    if context.get("person"):
        bits.append(f"the customer being discussed is {context['person']}")
    return ("Conversation so far: " + "; ".join(bits) + ".") if bits else ""


# ---------- what to show under an answer ----------

NARROW = [("kyc", "Which of them have overdue KYC?"), ("gender", "Which of them are female?"),
          ("activity", "Which of them are active?"), ("trust_band", "Which of them have low trust?")]


def suggestions(got):
    """Up to three next questions for the answer just given, as buttons under it."""
    context = got.get("context") or {}
    filters, people, person = context.get("filters") or {}, context.get("people") or [], context.get("person")
    tools = set(got.get("tools") or [])
    out = []
    if person:
        out = [f"Why is the trust score of {person} low?", f"KYC status of {person}", f"Any complaints from {person}?"]
        if "explain_trust" in tools:
            out[0] = f"Brief me on {person}"
    elif context.get("insight"):
        if _int(context.get("total"), 0) > _int(context.get("shown"), 0):
            out = ["Show more", "Show all"]
        if people:
            out.append("Show details of the first one")
    elif context.get("column"):
        if _int(context.get("total"), 0) > _int(context.get("shown"), 0):
            out = ["Show more", "Show all"]
        if people:
            out.append("Show details of the first one")
    elif filters:
        out = [q for key, q in NARROW if key not in filters][:2]
        if _int(context.get("total"), 0) > _int(context.get("shown"), 0):
            out = ["Show more", "Show all"] + out[:1]
        if people:
            out.append("Show details of the first one")
    elif "customers_with_several" in tools and len(people) >= 2:
        out = [f"Compare {people[0]} and {people[1]}"]
    elif tools & {"customer_totals", "customers_by_activity", "count_customers"}:
        out = ["Customers per state", "Average age by state", "KYC due in the next 30 days"]
    return out[:3]


BAR = re.compile(r"^- (?P<label>[^:]{1,40}): (?P<value>\d+(?:\.\d+)?)\b")


def chart(got):
    """Bars for a breakdown answer ("- Maharashtra: 6" lines), or None."""
    if not set(got.get("tools") or []) & {"count_customers", "customer_average"}:
        return None
    bars = [{"label": m.group("label"), "value": float(m.group("value"))}
            for m in (BAR.match(line) for line in str(got.get("answer") or "").splitlines()) if m]
    if len(bars) < 2:
        return None
    first = str(got["answer"]).splitlines()[0].rstrip(":.")
    return {"title": first[:80], "bars": bars[:20]}


# ---------- questions on any source column: "customers with AML status Under Review" ----------

OPS = [("at least", ">="), ("at most", "<="), ("more than", ">"), ("greater than", ">"), ("above", ">"),
       ("over", ">"), ("less than", "<"), ("below", "<"), ("under", "<"), (">=", ">="), ("<=", "<="), (">", ">"),
       ("<", "<")]
WITH = re.compile(r"^(?:how many |list |show(?: me)? |find |which |get |give me )?(?:the |all )?"
                  r"(?:customers?|people|clients|accounts?|cards?|users?)?\s*(?:with|having|where|whose|that have|"
                  r"who have)\s+(?:an? |the )?(?P<rest>.+?)[?.!]*$", re.I)
BY = re.compile(r"^(?:how many )?(?:customers|people|clients|accounts|cards)?\s*(?:count )?(?:by|per|grouped by|"
                r"for each)\s+(?P<col>.+?)[?.!]*$|^(?P<col2>.+?)\s+(?:breakdown|distribution|wise count)[?.!]*$", re.I)
PEP = re.compile(r"\b(?:politically exposed|pep)\b", re.I)


def _split(rest):
    """(column phrase, op, value) for "AML status Under Review" or "credit limit above 2 lakh": the longest
    leading words that name a column, then an optional comparison, then the value."""
    from .rawview import find_column

    words = rest.split()
    for k in range(len(words), 0, -1):
        column = " ".join(words[:k])
        meta, _ = find_column(column)
        if meta is None:
            continue
        tail = " ".join(words[k:]).strip()
        tail = re.sub(r"^(?:is|are|=+|of|as|equal to|equals|set to)\s+", "", tail, flags=re.I)
        op = "="
        for word, sign in OPS:
            after = tail[len(word):].strip()
            # Only a comparison when a number follows: "under 50" is, "Under Review" is a value.
            if tail.lower().startswith(word) and (word == sign or tail[len(word):len(word) + 1] == " ") \
                    and re.match(r"^[\d.,]+\s*(?:k|l|lakh|lac|cr|crore)?$", after, re.I):
                op, tail = sign, after
                break
        return column, op, tail
    return None


def column_answer(user, question, skip=0, show=10, asked=None):
    """A quick answer for a question about any column of the source data, or None."""
    from . import rawview

    text = " ".join(str(question or "").split())
    if asked is None:
        asked = None
        if PEP.search(text) and re.search(r"\b(?:customers?|people|how many|list|who|which|show)\b", text, re.I):
            asked = ("pep", "=", "true")
        else:
            m = WITH.match(text)
            if m:
                asked = _split(m.group("rest"))
            else:
                m = BY.match(text)
                col = (m.group("col") or m.group("col2")) if m else ""
                if col and rawview.find_column(col)[0] is not None:
                    asked = (col, "=", "")
    if not asked:
        return None
    column, op, value = asked
    got = rawview.column_search(user, column, op, value)
    if "error" in got:
        return {"answer": got["error"], "tools": ["column_search"], "people": [], "quick": True}
    source = f"From {got['where']}."
    if "by_value" in got:
        noun = "rows" if got.get("rows_only") else "customers"
        lines = [f"{got['customers']} {noun} by {got['column']}:"]
        lines += [f"- {r['value']}: {r['customers']}" for r in got["by_value"]]
        return {"answer": "\n".join(lines), "tools": ["column_search", "count_customers"], "people": [],
                "quick": True, "source": source}
    page = got["all"][skip:skip + show]
    names = rawview.names(page)
    said = {">": "above", "<": "below", ">=": "at least", "<=": "at most"}.get(op, "=")
    lines = [f"{got['customers']} customers with {got['column']} {said} {value}." if said != "=" else
             f"{got['customers']} customers with {got['column']} {value}."]
    lines += [f"- {p}: {names.get(p, '')}".rstrip(": ") for p in page]
    if got.get("unlinked_rows"):
        lines.append(f"{got['unlinked_rows']} more matching rows have a {got['id_column']} that matches no customer in "
                     f"the source's customer table, so they cannot be tied to a customer.")
    shown = skip + len(page)
    if got["customers"] > shown or skip:
        more = got["customers"] - shown
        lines.append(f"Showing {skip + 1}-{shown} of {got['customers']}." +
                     (f' Ask "show more" for the next {min(more, 10)} or "show all".' if more > 0 else ""))
    return {"answer": "\n".join(lines), "tools": ["column_search"], "people": page, "quick": True,
            "source": source,
            "context": {"column": {"name": column, "op": op, "value": value}, "people": page[:MAX_PEOPLE],
                        "shown": shown, "total": got["customers"]}}


# ---------- "what looks wrong in our data?" (assistant/insights.py) ----------

SUMMARY = re.compile(r"\b(?:what looks wrong|what(?:'?s| is) wrong|anything wrong|data (?:problems|issues|health|"
                     r"insights)|insights|(?:problems|issues|errors) in (?:our |the )?data|wrong in (?:our |the )?data|"
                     r"what needs attention|what needs fixing)\b", re.I)
ODD = re.compile(r"\b(?:odd|invalid|wrong|bad|incorrect)\s+(?P<f>mobiles?|mobile numbers?|phones?|phone numbers?|emails?|"
                 r"email address(?:es)?|dobs?|dates? of birth|pin ?codes?|pincodes?)\b", re.I)
MISSING = re.compile(r"\b(?:without(?: an?)?|with no|missing|having no|no)\s+(?P<f>names?|dates? of birth|dobs?|mobiles?|"
                     r"mobile numbers?|phones?|emails?|address(?:es)?)\b", re.I)
UNLINKED = re.compile(r"\b(?:not linked|unlinked|cannot be tied|orphan)", re.I)
UNMAPPED = re.compile(r"\b(?:not mapped|unmapped)\b", re.I)
FIELD_WORD = {"mobile": "mobile", "phone": "mobile", "email": "email", "dob": "dob", "date": "dob", "pin": "pincode",
              "pincode": "pincode", "name": "name", "address": "address"}


def _field(word):
    word = word.lower()
    return next(v for k, v in FIELD_WORD.items() if word.startswith(k))


def insight_answer(user, question, key=None, skip=0, show=10):
    """A quick answer for "what looks wrong in our data?" or one of its lists, or None."""
    from . import insights, rawview

    text = " ".join(str(question or "").split())
    if key is None:
        if UNLINKED.search(text):
            key = "unlinked"
        elif UNMAPPED.search(text):
            key = "unmapped"
        elif ODD.search(text):
            key = "odd:" + _field(ODD.search(text).group("f"))
        elif MISSING.search(text) and re.search(r"\b(?:customers?|people|clients|records?|who|which|how many|show|list)\b",
                                                text, re.I):
            key = "missing:" + _field(MISSING.search(text).group("f"))
        elif SUMMARY.search(text):
            found = insights.summary()
            if not found:
                return {"answer": "Nothing looks wrong in the data Lumina has read, or no data is read yet.",
                        "tools": ["data_insights"], "people": [], "quick": True}
            lines = [f"{len(found)} thing{'s' if len(found) != 1 else ''} need attention:"]
            for n, f in enumerate(found[:8], 1):
                lines.append(f"{n}. {f['title']}: {f['detail']}")
            return {"answer": "\n".join(lines), "tools": ["data_insights"], "people": [], "quick": True,
                    "suggestions": [f["ask"] for f in found[:3]], "source": rawview.source_line(["data_insights"])}
        else:
            return None
    lines, page, total = insights.listing(user, key, skip, show)
    title = {"unlinked": "tables with rows not linked to a customer", "unmapped": "columns that look like customer "
             "details but are not mapped"}.get(key)
    if not title:
        kind, _, field = key.partition(":")
        word = {"dob": "date of birth", "pincode": "PIN code"}.get(field, field)
        title = (f"customers with an odd {word}" if kind == "odd" else f"customers without {word}")
    if total == 1:
        title = title.replace("tables with", "table with", 1).replace("columns that look", "column that looks", 1) \
            .replace("customers ", "customer ", 1).replace(" are not mapped", " is not mapped")
    head = [f"{total} {title}." if total else f"No {title}."]
    shown = skip + len(page)
    tail = []
    if page and total > shown:
        tail.append(f"Showing {skip + 1}-{shown} of {total}. Ask \"show more\" for the next "
                    f"{min(total - shown, 10)} or \"show all\".")
    return {"answer": "\n".join(head + lines + tail), "tools": ["data_insights"], "people": page, "quick": True,
            "source": rawview.source_line(["data_insights"]),
            "context": {"insight": key, "people": page[:MAX_PEOPLE], "shown": shown, "total": total}}
