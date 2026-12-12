"""Questions in any wording about one customer, answered without the AI model.

When no quick pattern (router.py) matched, look for a customer ID or name in the question, and pick what to show
from keywords around it: "fetch the details of meera rao", "pull up meera rao pls", "meera rao kyc?" all work.
Words that only make a sentence (verbs, fillers) are skipped; the words left are tried as a name, longest first, so
"meera rao" is searched before "meera". Questions that ask for reasoning ("why", "what should I do") are left to
the AI model: spotting a name there would answer a different question.
"""

import re

from . import tools as toolbox

ID = re.compile(r"\b(c-?\d{4,6})\b", re.I)
# Questions that need thinking, not a look-up.
REASONING = re.compile(r"\b(?:why|how come|should|explain|reason|recommend|suggest|predict|compare|what if)\b", re.I)
# Words that make a sentence but are never part of a customer's name.
FILLER = set("""
a an the of for on about to in at by with from and or is are was were be been am do does did has have had
me my we us our you your i it its this that these those there here please pls plz kindly can could would will
fetch get got give show display pull bring find search look lookup check tell see view open read list share send
want need know details detail info information data record records profile summary everything all full complete
customer customers client clients person people account name named called who what which whose where when
up out just now quickly asap any some more latest current status score number value values
hi hello hey thanks thank ok okay
""".split())
# What to show, from keywords in the question. The first that appears wins; with none, the customer's details.
TOPICS = [
    ("kyc", re.compile(r"\bkyc\b|\bconsent\b|\bcompliance\b", re.I)),
    ("trust", re.compile(r"\btrust\b|\bband\b|\brating\b", re.I)),
    ("complaints", re.compile(r"\bcomplain\w*\b|\bissues?\b|\btickets?\b", re.I)),
    ("interactions", re.compile(r"\binteractions?\b|\bconversations?\b|\bcalls?\b|\bcontacts? history\b", re.I)),
    ("briefing", re.compile(r"\bbrief\w*\b|\bbefore (?:i )?(?:call|meet)\b|\bprepare\b|\boverview\b", re.I)),
    ("field", re.compile(r"\b(?P<field>pan|aadhaar|mobile|phone|email|address|dob|date of birth)\b", re.I)),
]
TOPIC_WORDS = set("kyc consent compliance trust band rating complaint complaints issue issues ticket tickets "
                  "interaction interactions conversation conversations call calls contact history brief briefing "
                  "before prepare overview pan aadhaar mobile phone email address dob date birth".split())
MAX_TRIES = 4  # name searches per question, so a long sentence stays quick


def _candidates(text):
    """Runs of words that may be a name, longest first; within a run, its longer pieces before shorter ones."""
    words = re.findall(r"[A-Za-z][A-Za-z.'-]*", text)
    runs, run = [], []
    for w in words:
        if w.lower().strip(".'-") in FILLER | TOPIC_WORDS:
            if run:
                runs.append(run)
            run = []
        else:
            run.append(w.strip(".'-"))
    if run:
        runs.append(run)
    found = []
    for run in sorted(runs, key=len, reverse=True):
        for size in range(min(len(run), 4), 0, -1):
            for i in range(len(run) - size + 1):
                piece = " ".join(run[i:i + size])
                if size == 1 and len(piece) < 3:
                    continue
                if piece.lower() not in (f.lower() for f in found):
                    found.append(piece)
    return found


def _who(user, text):
    """(query, customers) for the first ID or name in the question that matches anyone, else (None, [])."""
    m = ID.search(text)
    if m:
        got = toolbox.find_customer(user, m.group(1))
        return m.group(1), got.get("customers") or []
    for piece in _candidates(text)[:MAX_TRIES]:
        got = toolbox.find_customer(user, piece)
        if got.get("customers"):
            return piece, got["customers"]
    return None, []


def spot(user, question):
    """A quick answer for a question that names one customer in any wording, or None."""
    from . import router

    text = " ".join(str(question or "").split())
    if not text or REASONING.search(text):
        return None
    query, found = _who(user, text)
    if not found:
        return None
    if len(found) > 1:
        lines = [f"- {c['person']}: {c['name']}" + (f" (trust {c['trust_score']}, {c.get('band') or 'no band'})"
                 if c.get("trust_score") is not None else f" ({c['found_in']})" if c.get("found_in") else "")
                 for c in found]
        return {"answer": f"Several customers match '{query}'. Ask again with the customer ID:\n" + "\n".join(lines),
                "tools": ["find_customer"], "people": [c["person"] for c in found], "quick": True}
    person = found[0]["person"]
    kind, match = next(((k, p.search(text)) for k, p in TOPICS if p.search(text)), ("details", None))
    if kind == "field":
        field = match.group("field").lower()
        field = {"phone": "mobile", "date of birth": "dob"}.get(field, field)
        if field in router.FIELD_LABELS:
            return {"answer": router._field(user, person, field), "tools": ["find_customer", "get_customer"],
                    "people": [person], "quick": True}
        kind = "details"
    if kind in ("complaints", "interactions"):
        answer, people = router._interactions_answer(user, person, "complaint" if kind == "complaints" else "")
        return {"answer": answer, "tools": ["find_customer", "customer_interactions"], "people": people or [person],
                "quick": True}
    build, tool = {"briefing": (router._briefing, "get_briefing"), "kyc": (router._kyc, "get_customer"),
                   "trust": (router._trust, "get_customer"), "details": (router._details, "get_customer")}[kind]
    return {"answer": build(user, person), "tools": ["find_customer", tool], "people": [person], "quick": True}
