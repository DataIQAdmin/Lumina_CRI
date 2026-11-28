"""Removing the built-in demo sources (DEMO_SOURCES=off on the hosted demo), and deleting one connector."""

import pytest
from django.contrib.auth.models import User
from django_tenants.utils import schema_context
from rest_framework.test import APIClient

from ingestion.models import SourceRecord
from ingestion.retire import plan, remove_demo_sources
from ingestion.sync import ingest_records
from matching.models import GoldenRecord, PersonCorrection, Profile
from sources.models import Source

SURESH = {"id": "1", "name": "Suresh Kumar", "pan": "ABCPK1234F", "mobile": "9822104521", "dob": "1984-07-12"}
ONLY_DEMO = {"id": "2", "name": "Meera Pillai", "pan": "BDEPD2345G", "mobile": "9890012345", "dob": "1990-03-05"}
LOOKALIKE = {"id": "3", "name": "Meera Pilai", "mobile": "9123456780", "dob": "1990-03-05"}


@pytest.fixture
def mixed(db):
    """Suresh (C-10001) is in a demo source and a real one; Meera only in demo sources, as two people waiting for
    review (C-10002, C-10003), with a correction."""
    flexcube = Source.objects.get(code="flexcube")
    cloud = Source.objects.create(code="cloud-core", name="Cloud core", category="Core banking", trust="0.80",
                                  connector_type="push_api")
    ingest_records(flexcube, [SURESH, ONLY_DEMO], started_by="test")
    ingest_records(Source.objects.get(code="salesforce"), [LOOKALIKE], started_by="test")
    ingest_records(cloud, [{**SURESH, "id": "C1"}], started_by="test")
    salesforce = Source.objects.get(code="salesforce")
    for source, key, person in [(flexcube, "1", "C-10001"), (cloud, "C1", "C-10001"), (flexcube, "2", "C-10002"),
                                (salesforce, "3", "C-10003")]:
        Profile.objects.create(source=source, key=key, person=person)
    PersonCorrection.objects.create(person="C-10002", field="email", value="m@mail.example", evidence_ref="form 1",
                                    reason="test", proposed_by_name="steward")
    GoldenRecord.objects.create(person="C-10002", version=1, fingerprint="x")
    return cloud


def test_dry_run_changes_nothing(mixed):
    before = (Source.objects.count(), SourceRecord.objects.count(), Profile.objects.count())
    result = plan()
    assert (result.sources, result.records, result.corrections_removed) == (3, 3, 1)
    assert result.customers_removed == 2  # Meera's two records were not merged: they wait for review
    assert (Source.objects.count(), SourceRecord.objects.count(), Profile.objects.count()) == before


def test_removes_demo_sources_and_keeps_real_ones(mixed):
    result = remove_demo_sources()
    assert result.sources == 3 and result.records == 3
    assert not Source.objects.filter(connector_type__startswith="demo_").exists()
    assert list(SourceRecord.objects.values_list("source__code", flat=True)) == ["cloud-core"]
    # Suresh survives, now described by the real source only; Meera, her review and her correction are gone.
    assert list(Profile.objects.values_list("person", "key")) == [("C-10001", "C1")]
    assert not GoldenRecord.objects.exists() and not PersonCorrection.objects.exists()
    assert remove_demo_sources().sources == 0  # running again changes nothing


@pytest.fixture
def platform(db):
    with schema_context("public"):
        User.objects.create_user("ops", password="Platform-pass-2026", is_superuser=True, is_staff=True)
    c = APIClient()
    assert c.post("/api/platform/auth/login/", {"username": "ops", "password": "Platform-pass-2026"}).status_code == 200
    return c


def test_new_organization_has_no_demo_sources_when_they_are_off(platform, settings):
    settings.DEMO_SOURCES = False
    made = platform.post("/api/platform/organizations/", {"code": "kotak", "name": "Kotak Bank",
                                                          "admin_username": "kotak.admin"})
    assert made.status_code == 201, made.json()
    with schema_context("kotak"):
        assert not Source.objects.exists()


def test_admin_deletes_one_connector_after_seeing_what_goes(mixed, admin_client_for_delete):
    admin = admin_client_for_delete
    preview = admin.get("/api/connectors/salesforce/delete/").json()
    assert preview == {"name": "Salesforce", "records": 1, "products": 0, "customers": 1, "conversations": 0,
                       "corrections": 0}  # Meera's look-alike record exists only in Salesforce
    assert admin.post("/api/connectors/salesforce/delete/", {"confirm": "salesforce"}, format="json").status_code == 400
    done = admin.post("/api/connectors/salesforce/delete/", {"confirm": "Salesforce"}, format="json")
    assert done.status_code == 200 and done.json()["records"] == 1
    assert not Source.objects.filter(code="salesforce").exists()
    assert Source.objects.filter(code="flexcube").exists() and Source.objects.filter(code="cloud-core").exists()
    assert Profile.objects.filter(person="C-10001").count() == 2
    from audit.models import AuditEvent

    event = AuditEvent.objects.get(action="connector_deleted")
    assert event.target == "source salesforce" and event.detail["customers"] == 1


def test_only_admins_delete_connectors(mixed):
    steward = User.objects.create_user("st.del", password="Strong-pass-123")
    from django.contrib.auth.models import Group

    steward.groups.add(Group.objects.get(name="Data steward"))
    c = APIClient()
    c.force_authenticate(steward)
    assert c.get("/api/connectors/salesforce/delete/").status_code == 403
    assert c.post("/api/connectors/salesforce/delete/", {"confirm": "Salesforce"}, format="json").status_code == 403
    assert Source.objects.filter(code="salesforce").exists()


@pytest.fixture
def admin_client_for_delete(db):
    c = APIClient()
    c.force_authenticate(User.objects.create_user("del.admin", password="Strong-pass-123", is_superuser=True))
    return c
