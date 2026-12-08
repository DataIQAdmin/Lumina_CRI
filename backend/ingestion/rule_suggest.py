"""Suggested rules: a regex for each mapped column of a table, taken from the regex library.

Field mapping (FieldMap) already says what a column holds, e.g. core.customers.pan_no is the PAN. Each standard
field with a fixed format has one or more ready regexes (READY_REGEXES, by name). Every candidate is tried on the
column's real values and the one that fits most filled values is suggested. Nothing is applied here: the Rules
screen shows the suggestions and a person applies them.

Free-text fields (name, address, occupation...) get no suggestion: any shape is valid there, so a regex would only
hold good rows back.
"""

from .fields import FIELDS
from .models import FieldMap
from .regex_library import READY_REGEXES
from .rules import Clock, compile_rule, rows_of, table_rules, text_of

# Standard field: the ready regexes (by name) that may fit it, the usual one first.
FIELD_REGEXES = {
    "customer_id": ["Not empty"],
    "pan": ["PAN"],
    "aadhaar": ["Aadhaar (12 digits)"],
    "ckyc": ["Numbers only"],
    "mobile": ["Mobile number (10 digits)", "Mobile number with optional +91"],
    "email": ["Email address"],
    "pincode": ["PIN code (6 digits)"],
    "dob": ["Date, YYYY-MM-DD", "Date, DD-MM-YYYY"],
}

_READY = {r["name"]: r for r in READY_REGEXES}
_LABELS = {f["key"]: f["label"] for f in FIELDS}


def suggest(table):
    """[{column, field, label, name, pattern, matched, filled, empty, current}] for the mapped columns of a table that
    have a fixed format, in the table's column order. matched/filled: how many filled values the suggested regex
    fits. current: the rule the column has now ("" when none). Raises RuleError when a regex runs too long."""
    maps = {m.column: m.field for m in FieldMap.objects.filter(source=table.source, table=table.name)
            if m.field in FIELD_REGEXES and m.column in table.columns}
    if not maps:
        return []
    rows = rows_of(table)  # read once for every column and candidate
    clock = Clock()
    applied = table_rules(table)
    out = []
    for column in table.columns:
        field = maps.get(column)
        if not field:
            continue
        i = table.columns.index(column)
        filled = [v for v in (text_of(plain[i]) for _, plain, _ in rows) if v.strip()]
        best = None
        for name in FIELD_REGEXES[field]:
            ready = _READY.get(name)
            if ready is None:
                continue
            compiled = compile_rule(ready["pattern"])
            matched = sum(clock.matches(compiled, v) for v in filled)
            if best is None or matched > best[1]:  # ties keep the usual one (listed first)
                best = (ready, matched)
        if best is None:
            continue
        ready, matched = best
        out.append({"column": column, "field": field, "label": _LABELS.get(field, field), "name": ready["name"],
                    "pattern": ready["pattern"], "matched": matched, "filled": len(filled),
                    "empty": len(rows) - len(filled), "current": applied.get(column, "")})
    return out
