"""Instant regexes for formats Lumina already knows, so the regex helper does not wait for the AI model.

A request that names a known format ("PAN", "IFSC code", "mobile with +91") gets the ready-made regex from the
library at once. A request that gives an example ID ("customer ID like C-10001") gets a regex built from that
example: digits become [0-9]{n}, everything else stays as written. Anything else goes to the model as before.
"""

import re

from .regex_library import READY_REGEXES

_BY_NAME = {r["name"]: r for r in READY_REGEXES}

# (words that must appear, library name). Checked in order; the first hit for each format wins.
KNOWN = [
    (r"\bpan\b", "PAN"),
    (r"\baadh?aar\b|\buid\b", "Aadhaar (12 digits)"),
    (r"\bifsc\b", "IFSC code"),
    (r"\bpassport\b", "Passport number"),
    (r"\bvoter\b", "Voter ID"),
    (r"\bdriving\b|\blicen[cs]e\b", "Driving licence"),
    (r"\bpin ?code\b|\bpostal\b|\bzip\b", "PIN code (6 digits)"),
    (r"(?<!mail )\baddress\b|\baddr\b|\bstreet\b", "Address line"),  # not "email address"
    (r"\bcity\b|\btown\b|\bdistrict\b", "City or place name"),
    (r"\b(?:person|customer|full|first|last)?\s*name\b", "Person name (letters and spaces)"),
    (r"\buuid\b|\bguid\b", "Long ID (UUID)"),
    (r"(?:mobile|phone).*(?:\+ ?91|country code)|(?:\+ ?91|country code).*(?:mobile|phone)",
     "Mobile number with optional +91"),
    (r"\bmobile\b|\bphone\b", "Mobile number (10 digits)"),
    (r"e-?mail.*\b50\b", "Email address, up to 50 characters"),
    (r"\be-?mail\b", "Email address"),
    (r"yyyy-mm-dd", "Date, YYYY-MM-DD"),
    (r"dd-mm-yyyy", "Date, DD-MM-YYYY"),
]
_SAME = {"Mobile number (10 digits)": "Mobile number with optional +91", "Email address": "Email address, up to 50 characters"}

# "like C-10001", "e.g. CUST0042", "such as AX/2024/001": an example value with at least one digit.
EXAMPLE = re.compile(r"(?:like|e\.?g\.?|such as|for example|example|format)[:\s]+[\"']?([A-Za-z0-9][\w/.\-]{2,30})",
                     re.I)


def _known(wish):
    found = []
    for words, name in KNOWN:
        if re.search(words, wish, re.I) and name not in found and _SAME.get(name) not in found:
            found.append(name)
    return found


def from_example(value):
    """A regex for IDs shaped like value: each run of digits becomes [0-9]{n}; letters and marks stay as written."""
    parts = []
    for run in re.findall(r"\d+|[^\d]+", value):
        parts.append(f"[0-9]{{{len(run)}}}" if run.isdigit() else re.escape(run).replace("\\-", "-"))
    return "^" + "".join(parts) + "$"


def _changed(value):
    """A made-up value of the same shape that does not match: one digit fewer."""
    return re.sub(r"\d(?=\D*$)", "", value, count=1)


# A bank's own ID (customer ID, account number) has no standard shape: it needs an example.
OWN_ID = re.compile(r"\b(?:customer|cust|client|account|acct|member)\s*(?:id|no|number|ref|code)\b", re.I)
ASK_EXAMPLE = ("Customer IDs look different in every bank's system. Give one example, e.g. "
               "\"customer ID like C-10001\", and I will write its regex at once.")


# A follow-up that changes the last regex ("make +91 optional") goes to the model, which sees the chat so far.
REFINE = re.compile(r"^(?:make|allow|also|now|change|but|without|add|remove|instead|and|same|it should|can you)\b",
                    re.I)


def quick_regex(wish):
    """{pattern, explanation, valid_examples, invalid_examples} without the model, or None."""
    if REFINE.search(wish):
        return None
    names = _known(wish)
    example = EXAMPLE.search(wish)
    if OWN_ID.search(wish) and not (example and re.search(r"\d", example.group(1))):
        lines = [f"{n}: {_BY_NAME[n]['pattern']}" for n in names]
        return {"pattern": "", "explanation": "\n".join([*lines, ASK_EXAMPLE])}
    if example and re.search(r"\d", example.group(1)):
        value = example.group(1).rstrip(".")
        pattern = from_example(value)
        if not names:
            return {"pattern": pattern, "explanation": f"IDs shaped like {value}: the same letters and marks, "
                                                       "with the same number of digits in each place.",
                    "valid_examples": [value], "invalid_examples": [{"value": _changed(value), "why": "one digit missing"}]}
    if len(names) == 1:
        r = _BY_NAME[names[0]]
        return {"pattern": r["pattern"], "explanation": f"{r['name']}, from Lumina's regex library.",
                "valid_examples": [r["example"]], "invalid_examples": [{"value": r["bad"][0], "why": r["bad"][1]}]}
    if len(names) > 1 or (names and example):
        lines = [f"{n}: {_BY_NAME[n]['pattern']}" for n in names]
        if example and re.search(r"\d", example.group(1)):
            lines.append(f"IDs like {example.group(1)}: {from_example(example.group(1))}")
        return {"pattern": "", "explanation": "One regex checks one column, so here is one for each:\n" + "\n".join(lines)
                + "\nAsk for one of them to get it with examples and a Copy button."}
    return None
