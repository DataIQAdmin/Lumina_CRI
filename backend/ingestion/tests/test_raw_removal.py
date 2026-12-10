"""Removing files, tables or a whole connector when its customers live only in the raw layer (no rows of the older
sync): the counts come from the profiles the raw tables build, and the removed raw tables go too."""

import pytest

from ingestion import files, tables
from ingestion.models import FieldMap, RawTable
from ingestion.raw import save_table
from ingestion.retire import plan
from matching.models import Profile
from sources.models import Source, UploadedFile

COLUMNS = ["Ref", "Full Name"]


def _table(source, name, ids):
    save_table(source, name, COLUMNS, [[i, f"Person {i}"] for i in ids])
    FieldMap.objects.create(source=source, table=name, field="customer_id", column="Ref")
    FieldMap.objects.create(source=source, table=name, field="name", column="Full Name")


def _profiles(source, people):
    for key, person in people.items():
        Profile.objects.create(source=source, key=key, person=person)


@pytest.fixture
def uploads(db):
    """A file connector whose two files are raw tables north (N1, S1) and south (S1, S2); nothing mapped the old way."""
    source = Source.objects.create(code="branch-raw", name="Branch raw", connector_type="file_upload", enabled=False,
                                   trust=0.5)
    ids = {}
    for name, keys in (("north", ["N1", "S1"]), ("south", ["S1", "S2"])):
        ids[name] = UploadedFile.objects.create(source=source, name=f"{name}.csv", content="Ref,Full Name\n",
                                                rows=len(keys)).id
        _table(source, name, keys)
    _profiles(source, {"N1": "C-10001", "S1": "C-10002", "S2": "C-10003"})
    return source, ids


def test_file_removal_counts_customers_from_the_raw_layer(uploads):
    source, ids = uploads
    removal = files.removal_plan(source, [ids["south"]])
    assert (removal.records, removal.customers) == (1, 1)  # S2; S1 is in north too
    files.remove_files(source, [ids["south"]], "admin")
    assert sorted(Profile.objects.values_list("key", flat=True)) == ["N1", "S1"]
    assert list(RawTable.objects.filter(source=source).values_list("name", flat=True)) == ["north"]
    assert not FieldMap.objects.filter(source=source, table="south").exists()


def test_table_removal_counts_customers_from_the_raw_layer(db):
    source = Source.objects.create(code="core-raw", name="Core raw", connector_type="postgres", enabled=False, trust=0.5,
                                   mapping={"object": "core.customers", "id_column": "Ref",
                                            "tables": [{"key": "t2", "object": "crm.leads", "id_column": "Ref"}]})
    _table(source, "core.customers", ["A1", "A2"])
    _table(source, "crm.leads", ["A2", "L1", "L2"])
    _profiles(source, {"A1": "C-10001", "A2": "C-10002", "L1": "C-10003", "L2": "C-10004"})
    removal = tables.removal_plan(source, ["t2"])
    assert (removal.records, removal.customers) == (2, 2)  # L1, L2; A2 is in the main table too
    tables.remove_tables(source, ["t2"], "admin")
    assert sorted(Profile.objects.values_list("key", flat=True)) == ["A1", "A2"]
    assert list(RawTable.objects.filter(source=source).values_list("name", flat=True)) == ["core.customers"]


def test_connector_delete_counts_profiles(uploads):
    source, _ = uploads
    impact = plan([source])
    assert (impact.records, impact.customers_removed) == (3, 3)
