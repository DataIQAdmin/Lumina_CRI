"""Where a customer lives, for questions like "how many customers are in Andhra Pradesh" or "customers in Pune".

Banks' systems rarely send a clean state: the state may be its own field, written inside the address line, or
missing with only a PIN code. So the state is taken from, in order: the State field, a state named in the city or
address text, then the PIN code's first two digits (India Post's postal regions; marked as from the PIN code,
since a few regions cross state borders). People type states every way ("andhrapradesh", "AP", "Andhra"); match()
understands those too.
"""

import re

STATES = {
    "Andhra Pradesh": ["ap", "andhra"], "Arunachal Pradesh": ["arunachal"], "Assam": [], "Bihar": [],
    "Chhattisgarh": ["chattisgarh", "cg"], "Goa": [], "Gujarat": ["gj"], "Haryana": ["hr"],
    "Himachal Pradesh": ["hp", "himachal"], "Jharkhand": ["jh"], "Karnataka": ["ka", "karnatak"],
    "Kerala": ["kl"], "Madhya Pradesh": ["mp"], "Maharashtra": ["mh", "maharastra"], "Manipur": [],
    "Meghalaya": [], "Mizoram": [], "Nagaland": [], "Odisha": ["orissa", "od"], "Punjab": ["pb"],
    "Rajasthan": ["rj"], "Sikkim": [], "Tamil Nadu": ["tn", "tamilnadu"], "Telangana": ["ts", "tg"],
    "Tripura": [], "Uttar Pradesh": ["up"], "Uttarakhand": ["uk", "uttaranchal"], "West Bengal": ["wb", "bengal"],
    "Delhi": ["new delhi", "nct of delhi", "dl"], "Jammu and Kashmir": ["j&k", "jk", "jammu", "kashmir"],
    "Ladakh": [], "Chandigarh": [], "Puducherry": ["pondicherry"],
}

# First two digits of an Indian PIN code -> state (India Post postal regions).
PIN_PREFIX = {
    "11": "Delhi", "12": "Haryana", "13": "Haryana", "14": "Punjab", "15": "Punjab", "16": "Chandigarh",
    "17": "Himachal Pradesh", "18": "Jammu and Kashmir", "19": "Jammu and Kashmir", "24": "Uttarakhand",
    "26": "Uttarakhand", "30": "Rajasthan", "31": "Rajasthan", "32": "Rajasthan", "33": "Rajasthan",
    "34": "Rajasthan", "36": "Gujarat", "37": "Gujarat", "38": "Gujarat", "39": "Gujarat", "40": "Maharashtra",
    "41": "Maharashtra", "42": "Maharashtra", "43": "Maharashtra", "44": "Maharashtra", "45": "Madhya Pradesh",
    "46": "Madhya Pradesh", "47": "Madhya Pradesh", "48": "Madhya Pradesh", "49": "Chhattisgarh",
    "50": "Telangana", "51": "Andhra Pradesh", "52": "Andhra Pradesh", "53": "Andhra Pradesh", "56": "Karnataka",
    "57": "Karnataka", "58": "Karnataka", "59": "Karnataka", "60": "Tamil Nadu", "61": "Tamil Nadu",
    "62": "Tamil Nadu", "63": "Tamil Nadu", "64": "Tamil Nadu", "67": "Kerala", "68": "Kerala", "69": "Kerala",
    "70": "West Bengal", "71": "West Bengal", "72": "West Bengal", "73": "West Bengal", "74": "West Bengal",
    "75": "Odisha", "76": "Odisha", "77": "Odisha", "78": "Assam", "80": "Bihar", "81": "Jharkhand",
    "82": "Jharkhand", "83": "Jharkhand", "84": "Bihar", "85": "Bihar",
}
for _p in ("20", "21", "22", "23", "25", "27", "28"):
    PIN_PREFIX[_p] = "Uttar Pradesh"

PIN = re.compile(r"(?<!\d)([1-9]\d{2})\s?(\d{3})(?!\d)")


def _squash(text):
    return re.sub(r"[^a-z&]", "", str(text or "").lower())


_ALIASES = {}
for _state, _others in STATES.items():
    for _alias in [_state, *_others]:
        _ALIASES[_squash(_alias)] = _state
# Longest first, so "westbengal" wins over "bengal" and short codes ("ap", "up") are only matched whole.
_IN_TEXT = sorted(((a, s) for a, s in _ALIASES.items() if len(a) > 3), key=lambda x: -len(x[0]))


def state_named(text):
    """The state a free-text value names: a whole value ("AP", "andhrapradesh") or a state inside an address."""
    squashed = _squash(text)
    if not squashed:
        return ""
    if squashed in _ALIASES:
        return _ALIASES[squashed]
    return next((state for alias, state in _IN_TEXT if alias in squashed), "")


def place_of(values):
    """{"state", "city", "pincode", "state_from"} of one customer from their field values (golden record or source
    record). state_from: "state field", "address" or "PIN code"."""
    city = str(values.get("city") or "").strip()
    pincode = str(values.get("pincode") or "")
    address = " ".join(str(values.get(f) or "") for f in ("address", "perm_address"))
    found = PIN.search(pincode) or PIN.search(address)
    pin = "".join(found.groups()) if found else ""
    state, source = state_named(values.get("state")), "state field"
    if not state:
        state, source = state_named(f"{city} {address}"), "address"
    if not state and pin:
        state, source = PIN_PREFIX.get(pin[:2], ""), "PIN code"
    # text: everything known about where they live, for "customers in Kothrud" when no City field was sent.
    return {"state": state, "city": city.title(), "pincode": pin, "state_from": source if state else "",
            "text": f"{city} {address}".lower()}


def match(place):
    """("state", name) or ("city", name) for what the user typed."""
    state = _ALIASES.get(_squash(place))
    return ("state", state) if state else ("city", str(place or "").strip().title())
