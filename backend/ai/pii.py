"""Take personal data out of text before it is given to the language model.

People sometimes paste a real value into the chat ("make a regex for ABCDE1234F"). Each identity number, phone
number, email or long account-like number found is replaced by its shape, so the model still sees the format it
needs but not the value: "ABCDE1234F" becomes "AAAAA9999A", "ravi.k@bank.in" becomes "aaaa.a@aaaa.aa".

This is defence in depth: the model runs on our own servers (see ai/guard.py), but the prompt is also written to
the audit log, which must not become a second copy of customer data.
"""

import re

# Most specific first, so an email is not half-eaten by the number patterns.
PATTERNS = [
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("pan", re.compile(r"\b[A-Za-z]{5}[0-9]{4}[A-Za-z]\b")),
    ("gstin", re.compile(r"\b[0-9]{2}[A-Za-z]{5}[0-9]{4}[A-Za-z][0-9A-Za-z]Z[0-9A-Za-z]\b", re.I)),
    ("ifsc_or_passport", re.compile(r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b|\b[A-Za-z][0-9]{7}\b")),
    ("upi", re.compile(r"\b[\w.-]{2,}@[A-Za-z]{2,}\b")),
    ("aadhaar", re.compile(r"\b[2-9][0-9]{3}[ -]?[0-9]{4}[ -]?[0-9]{4}\b")),
    ("mobile", re.compile(r"(?:\+91[ -]?|\b0)?\b[6-9][0-9]{4}[ -]?[0-9]{5}\b")),
    ("number", re.compile(r"\b[0-9]{9,18}\b")),  # account, CKYC, card and other long numbers
]


def shape(text):
    """Capitals become A, small letters a, digits 9; everything else stays."""
    return re.sub(r"[0-9]", "9", re.sub(r"[a-z]", "a", re.sub(r"[A-Z]", "A", text)))


def scrub(text):
    """(clean text, {kind: how many}) with every personal value replaced by its shape."""
    found = {}
    for kind, pattern in PATTERNS:
        def replace(match, kind=kind):
            value = match.group()
            if value != shape(value):  # already a shape (from an earlier pattern or typed as one): leave it
                found[kind] = found.get(kind, 0) + 1
            return shape(value)
        text = pattern.sub(replace, text)
    return text, found
