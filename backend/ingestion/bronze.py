"""Bronze-layer data profiling: plain counts for every column of a table, nothing more.

Every column shows how many values are filled, empty and unique. On top of that:
- number-like columns (phone, Aadhaar, PAN, pincode, IDs) show how many values have each length,
  e.g. phone: 10 digits 430, 9 digits 40, 7 digits 30;
- email columns show how many stay within EMAIL_LIMIT characters and how many go over it;
- free text such as names has no length count: a name can be any length;
- columns with only a few different values (PhoneType, Gender) count each value. Identity numbers never do.

Every column also gets `stats` (see column_stats): distinct and repeated counts and shares, the inferred data
type, value patterns ("AAAAA9999A"), shortest and longest length, and for numbers and dates the smallest and
largest value; numbers add sum, average, standard deviation and outliers. Values that could show one person
(identity numbers, phone-like and ID columns, emails, free text, and any table under ENOUGH_ROWS rows) never
appear as a smallest or largest value: only their lengths and patterns do.
"""

import math
import re
import statistics
from collections import Counter
from datetime import datetime

from .raw import _words, is_identity, shape

EMAIL_LIMIT = 50
MOST_LENGTHS = 6  # lengths listed per column; the rest are added up as "Other lengths"
COUNTED_WORDS = {"id", "no", "number", "num", "code", "phone", "mobile", "contact", "fax", "std", "aadhaar", "aadhar",
                 "pan", "pincode", "pin", "zip", "postal", "ifsc", "card", "passport", "voter", "licence", "license",
                 "ckyc", "uid"}
# A column named for a number but holding something about it: PhoneType, PhoneRiskScore, CardStatus...
NOT_COUNTED_WORDS = {"type", "flag", "status", "provider", "time", "date", "score", "frequency", "category",
                     "preference", "method", "name", "timestamp"}
NUMBER_MARKS = re.compile(r"[\s+()-]")
FEW_VALUES = 8  # a column with this many different values or fewer shows a count for each
ENOUGH_ROWS = 20  # below this a value could point at one person, so values are not listed


def _text(value):
    return "" if value is None else str(value).strip()


def _is_counted(column):
    words = set(_words(column))
    return bool(words & COUNTED_WORDS) and not words & NOT_COUNTED_WORDS


def _is_email(filled):
    return bool(filled) and sum("@" in v for v in filled) * 2 >= len(filled)


def _length_label(text):
    number = NUMBER_MARKS.sub("", text)
    if number.isdigit():
        return f"{len(number)} digit{'' if len(number) == 1 else 's'}"
    return f"{len(text)} character{'' if len(text) == 1 else 's'}"


def _counts(column, filled):
    """[{label, count}] for the column, most common first; [] for free text."""
    if _is_email(filled):
        over = sum(len(v) > EMAIL_LIMIT for v in filled)
        return [{"label": f"Up to {EMAIL_LIMIT} characters", "count": len(filled) - over},
                {"label": f"Over {EMAIL_LIMIT} characters", "count": over}]
    if not _is_counted(column):
        return []
    lengths = Counter(_length_label(v) for v in filled).most_common()
    out = [{"label": label, "count": count} for label, count in lengths[:MOST_LENGTHS]]
    rest = sum(count for _, count in lengths[MOST_LENGTHS:])
    return out + ([{"label": "Other lengths", "count": rest}] if rest else [])


def _values(column, filled):
    """[{label, count}] of each value for a column with few of them, most common first."""
    if len(filled) < ENOUGH_ROWS or is_identity(column) or _is_email(filled):
        return []
    found = Counter(filled)
    if len(found) > FEW_VALUES:
        return []
    return [{"label": label, "count": count} for label, count in found.most_common()]


MOST_PATTERNS = 5  # patterns listed per column, most common first
NUMBER = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")
BOOLEANS = {"true", "false", "yes", "no", "y", "n", "t", "f"}
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y")


def _number(text):
    return float(text.replace(",", "")) if NUMBER.match(text) else None


def _date(text):
    head = text[:19].replace("T", " ")
    try:
        return datetime.fromisoformat(head).date()
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _inferred_type(filled):
    """The type most values have: Integer, Decimal, Date, Boolean, Email or Text ("Empty" with no values).
    A type is chosen when at least 95% of the filled values fit it."""
    if not filled:
        return "Empty"
    need = math.ceil(len(filled) * 0.95)
    numbers = [_number(v) for v in filled]
    if sum(x is not None for x in numbers) >= need:
        whole = all(x is None or x.is_integer() for x in numbers) and not any("." in v for v in filled)
        return "Integer" if whole else "Decimal"
    if sum(v.lower() in BOOLEANS for v in filled) >= need:
        return "Boolean"
    if sum(_date(v) is not None for v in filled) >= need:
        return "Date"
    if _is_email(filled):
        return "Email"
    return "Text"


def _share(part, whole):
    return round(100 * part / whole, 1) if whole else 0.0


PERSONAL_WORDS = {"dob", "birth", "birthday", "born", "age", "salary", "income"}  # one value can describe a person


def _private(column, filled, kind):
    """True when a single value could point at a person, so smallest and largest values are not stored."""
    return (len(filled) < ENOUGH_ROWS or is_identity(column) or _is_counted(column)
            or bool(set(_words(column)) & PERSONAL_WORDS) or kind in ("Text", "Email", "Boolean", "Empty"))


def _outliers(numbers):
    """How many values lie beyond 1.5 times the interquartile range, and those bounds. None under 4 values."""
    if len(numbers) < 4:
        return None
    q1, _, q3 = statistics.quantiles(numbers, n=4)
    spread = q3 - q1
    low, high = q1 - 1.5 * spread, q3 + 1.5 * spread
    return {"count": sum(x < low or x > high for x in numbers), "low": round(low, 4), "high": round(high, 4)}


def column_stats(column, values, filled, documented=None):
    rows = len(values)
    found = Counter(filled)
    distinct = len(found)
    repeated = sum(count for count in found.values() if count > 1)  # filled values that share their value
    lengths = [len(v) for v in filled]
    patterns = Counter(shape(v) for v in filled).most_common()
    kind = _inferred_type(filled)
    out = {
        "type": kind,
        "documented_type": documented or None,  # the source system's own type, when its connector reports one
        "null": rows - len(filled), "null_pct": _share(rows - len(filled), rows),
        "distinct": distinct, "distinct_pct": _share(distinct, len(filled)),
        "non_distinct": repeated, "non_distinct_pct": _share(repeated, len(filled)),
        "pattern_count": len(patterns),
        "patterns": [{"pattern": p, "count": c, "pct": _share(c, len(filled))} for p, c in patterns[:MOST_PATTERNS]],
        "top_pattern_pct": _share(patterns[0][1], len(filled)) if patterns else 0.0,
        "min_length": min(lengths) if lengths else None, "max_length": max(lengths) if lengths else None,
        "min": None, "max": None, "sum": None, "mean": None, "stdev": None, "outliers": None,
    }
    if _private(column, filled, kind):
        return out
    if kind in ("Integer", "Decimal"):
        numbers = [x for x in (_number(v) for v in filled) if x is not None]
        tidy = (lambda x: int(x)) if kind == "Integer" else (lambda x: round(x, 4))
        out.update(min=tidy(min(numbers)), max=tidy(max(numbers)), sum=tidy(math.fsum(numbers)),
                   mean=round(statistics.fmean(numbers), 4),
                   stdev=round(statistics.stdev(numbers), 4) if len(numbers) > 1 else 0.0,
                   outliers=_outliers(numbers))
    elif kind == "Date":
        dates = [d for d in (_date(v) for v in filled) if d is not None]
        out.update(min=min(dates).isoformat(), max=max(dates).isoformat())
    return out


def profile_column(column, values, documented=None):
    filled = [t for t in (_text(v) for v in values) if t]
    return {"name": column, "filled": len(filled), "empty": len(values) - len(filled), "unique": len(set(filled)),
            "counts": _counts(column, filled), "values": _values(column, filled),
            "stats": column_stats(column, values, filled, documented)}


def label_of(column_profile, text):
    """Which count of a profiled column a value falls in: "Empty", a length ("10 digits"), "Up to 50 characters",
    one of the listed values, or "Other lengths". None when the column has no counts (free text)."""
    text = _text(text)
    if not text:
        return "Empty"
    counts = [c["label"] for c in column_profile.get("counts", [])]
    if counts and counts[0].startswith("Up to "):
        return counts[0] if len(text) <= EMAIL_LIMIT else counts[1]
    if counts:
        label = _length_label(text)
        return label if label in counts else "Other lengths"
    values = {v["label"] for v in column_profile.get("values") or []}
    return text if text in values else None


def profile_table(columns, rows, types=None):
    """The profile of one table from its readable rows (lists in column order). types: {column: the source
    system's own data type}, when its connector reports them."""
    types = types or {}
    return {"rows": len(rows), "columns": [
        profile_column(column, [row[i] if i < len(row) else None for row in rows], types.get(column))
        for i, column in enumerate(columns)]}
