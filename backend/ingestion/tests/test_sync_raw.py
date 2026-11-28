"""Synced and pushed customers land in the raw layer, mapped from the connector, and reach matching once rules
say what a good value looks like."""

from types import SimpleNamespace

import pytest

from ingestion.models import ColumnRule, FieldMap, RawTable
from ingestion.sync import ingest_records
from ingestion.sync_raw import connector_mapping
from matching import service
from matching.models import Profile
from sources.models import Source

ROWS = [
    {"id": "APP-1", "name": "Rohan Kumar", "dob": "1990-05-12", "pan": "ABCDE1234F", "mobile": "9876543210",
     "country": "UAE", "updated_at": "2026-11-01T10:00:00Z"},
    {"id": "APP-2", "name": "Priya Sharma", "dob": "1985-02-01", "mobile": "9123456780"},
]


@pytest.fixture
def app(db):
    return Source.objects.create(code="app-raw", name="Mobile app", category="App", trust="0.60",
                                 connector_type="push_api")


def test_pushed_records_land_in_the_raw_layer_mapped(app):
    ingest_records(app, ROWS, "test")
    table = RawTable.objects.get(source=app, name="customers")
    assert table.rows == 2 and table.columns[:3] == ["id", "name", "dob"]
    assert "pan" in table.sensitive
    assert "ABCDE1234F" not in str(list(table.row_set.values_list("values", flat=True)))  # kept masked
    mapped = dict(FieldMap.objects.filter(source=app, table="customers").values_list("field", "column"))
    assert mapped["customer_id"] == "id" and mapped["name"] == "name" and mapped["country"] == "country"
    assert mapped["updated_at"] == "updated_at"


def test_nothing_reaches_matching_until_a_rule_is_set_then_it_does(app):
    ingest_records(app, ROWS, "test")
    service.run()
    assert Profile.objects.filter(source=app).count() == 2  # every customer is scored ...
    assert Profile.objects.get(key="APP-1").values == {}  # ... but no clean row gives values yet
    ColumnRule.objects.create(source=app, table="customers", column="id", pattern=".+")
    service.run()
    rohan = Profile.objects.get(key="APP-1")
    assert rohan.values["name"] == "Rohan Kumar" and rohan.values["country"] == "UAE"
    assert rohan.person.startswith("C-")


def test_a_person_s_mapping_is_kept_on_the_next_sync(app):
    ingest_records(app, ROWS, "test")
    FieldMap.objects.filter(source=app, field="country").delete()
    ingest_records(app, ROWS, "test")
    assert not FieldMap.objects.filter(source=app, field="country").exists()


def test_a_connector_s_own_columns_are_found_by_asking_it():
    flex = SimpleNamespace(
        record_id=lambda raw: raw["CUST_ID"],
        to_standard=lambda raw: {"name": raw["CUST_NAME"], "pan": raw.get("PAN_NO"), "source_updated_at": raw["LAST_UPD_DT"]})
    got = connector_mapping(flex, ["CUST_ID", "CUST_NAME", "PAN_NO", "LAST_UPD_DT"])
    assert got == {"customer_id": "CUST_ID", "name": "CUST_NAME", "pan": "PAN_NO", "updated_at": "LAST_UPD_DT"}
