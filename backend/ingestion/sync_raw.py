"""Synced customers land in the raw layer too, so they go the same way as uploaded files: column rules, mapping,
matching and golden records (matching/).

Built-in connectors and the push API know their own columns, so their mapping is set for them the first time:
each column is worked out by asking the connector what it does with it. A person can change it on the mapping
screen like any other; later syncs keep what they chose. Column rules are never set for them: a table with no
rule has no clean rows, so nothing reaches matching until someone says what a good value looks like.

Database connectors that map their own tables already read them into the raw layer; a sync reads again the tables
read before, so matching sees the newest rows.
"""

from datetime import date, datetime

from .connectors.adapters import FILE_KEY
from .connectors.generic import TABLE_KEY, MappedConnector
from .models import FieldMap, RawTable

TABLE = "customers"  # the raw table a built-in or push connector's rows are kept in
MAPPED_BY = "Lumina (from the connector)"


def _plain(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _columns(rows):
    """Every column the rows carry, in the order first seen."""
    seen = {}
    for row in rows:
        for column in row:
            if column not in (TABLE_KEY, FILE_KEY):
                seen.setdefault(column, None)
    return list(seen)


def connector_mapping(connector, columns):
    """{field: column} the connector uses, found by giving it a row whose every value names its column."""
    probe = {c: f"§{c}" for c in columns}
    found = {}
    try:
        key = connector.record_id(probe)
    except Exception:  # noqa: BLE001  a connector that cannot read the probe maps nothing for this field
        key = None
    if isinstance(key, str) and key.startswith("§"):
        found["customer_id"] = key[1:]
    try:
        std = connector.to_standard(probe)
    except Exception:  # noqa: BLE001
        std = {}
    for field, value in (std or {}).items():
        target = "updated_at" if field == "source_updated_at" else field
        if isinstance(value, str) and value.startswith("§") and value[1:] in columns:
            found[target] = value[1:]
    if "updated_at" not in found:
        found.update({"updated_at": c for c in columns if c.lower() in ("updated_at", "last_upd_dt", "lastupdated")})
    return found


def store(source, connector, rows):
    """Keep a sync's rows in the raw layer. Returns the raw table, or None when there is nothing to keep."""
    from .raw import read_table, save_table

    if isinstance(connector, MappedConnector):
        for name in RawTable.objects.filter(source=source).values_list("name", flat=True):
            read_table(source, name)
        return None
    if not rows:
        return None
    columns = _columns(rows)
    table = save_table(source, TABLE, columns, [[_plain(row.get(c)) for c in columns] for row in rows],
                       identity_columns=set(connector.sensitive_columns))
    if not FieldMap.objects.filter(source=source, table=TABLE).exists():
        FieldMap.objects.bulk_create(FieldMap(source=source, table=TABLE, field=field, column=column,
                                              mapped_by=MAPPED_BY)
                                     for field, column in connector_mapping(connector, columns).items())
    return table
