"""Hindi and Telugu questions, typed in English letters or in their own script, turned into the English the quick
answers understand: "Pune mein kitne customers hain?" -> "how many customers in Pune?". Only common question words
are changed; names and places stay as typed. Anything not recognised still goes to the model, which reads both
languages."""

import re

# (pattern, English). Order matters: longer phrases first.
WORDS = [
    # Hindi, English letters
    (r"\bkitne\s+(?:log|grahak|customers?)\s+(?:hain|he|hai)\b", "how many customers"),
    (r"\bkitne\b", "how many"), (r"\bkitna\b", "how many"),
    (r"\b(?:grahak|graahak|log)\b", "customers"),
    (r"\b(?:ka|ki|ke)\s+(?:details|jankari|jaankari|vivaran)\b", "details"),
    (r"\b(?:jankari|jaankari|vivaran)\b", "details"),
    (r"\bdikhao\b|\bbatao\b", "show"),
    (r"\b([\w-]+)\s+(?:mein|me|main)\b", r"in \1"),
    (r"\b(?:unme se|unmein se|inme se)\b", "which of them"),
    (r"\b(?:mahila|aurat|auraten)\b", "female"), (r"\b(?:purush|aadmi)\b", "male"),
    (r"\b(?:hain|hai|he|kya|ke|ka|ki)\b", ""),
    # Telugu, English letters
    (r"\benta\s+mandi\b|\bentha\s+mandi\b", "how many"),
    (r"\b(\w+)\s*lo\b", r"in \1"),
    (r"\b(?:vivaralu|details\s+cheppandi)\b", "details"),
    (r"\bcheppandi\b|\bchupinchandi\b|\bchupinchu\b", "show"),
    (r"\b(?:vallalo|varilo)\b", "which of them"),
    (r"\b(?:unnaru|unnayi|undi)\b", ""),
    # Hindi script
    ("कितने", "how many"), ("ग्राहक", "customers"), (r"(\S+)\s*में", r"in \1"), ("जानकारी", "details"), ("दिखाओ", "show"),
    ("बताओ", "show"), ("महिला", "female"), ("पुरुष", "male"), ("उनमें से", "which of them"), ("हैं", ""), ("है", ""),
    # Telugu script
    ("ఎంత మంది", "how many"), ("కస్టమర్లు", "customers"), ("వినియోగదారులు", "customers"), ("వివరాలు", "details"),
    ("చూపించు", "show"), ("చెప్పండి", "show"), ("మహిళలు", "female"), ("పురుషులు", "male"), ("ఉన్నారు", ""),
]
COMPILED = [(re.compile(p, re.I), e) for p, e in WORDS]
HINTS = re.compile(r"[\u0900-\u097F\u0C00-\u0C7F]|\b(?:kitne|kitna|grahak|mein|dikhao|batao|hain|enta|entha|mandi|"
                   r"cheppandi|chupinchandi|vivaralu|unnaru|jankari|vallalo|unme)\b", re.I)


def to_english(question):
    """The question with Hindi or Telugu question words in English, or unchanged when it has none."""
    text = str(question or "")
    if not HINTS.search(text):
        return text
    for pattern, english in COMPILED:
        text = pattern.sub(english, text)
    text = " ".join(text.replace("?", " ").split())
    # "in Pune how many customers" -> "how many customers in Pune"
    m = re.match(r"^(?P<where>in \S[^?]*?)\s+(?P<ask>how many customers|how many|show details|show)(?P<rest>.*)$", text, re.I)
    if m:
        ask = "how many customers" if m.group("ask") == "how many" and "customer" not in m.group("rest") else m.group("ask")
        text = f"{ask}{m.group('rest')} {m.group('where')}".strip()
    m = re.match(r"^(?P<who>[\w .-]+?)\s+(?:ka |ki |ke )?details\s*(?:show)?[?.!]*$", text, re.I)
    if m and not m.group("who").lower().startswith(("show", "how")):
        text = f"show details of {m.group('who')}"
    text = re.sub(r"\bhow many(?! customers)\s+(.*?)\bcustomers\b", r"how many customers \1", text, flags=re.I)
    return " ".join(text.split()) + ("?" if "?" in str(question) else "")
