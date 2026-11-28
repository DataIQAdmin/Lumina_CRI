from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from rest_framework.test import APIClient

from ingestion.models import SourceRecord
from sources.models import Source


def add_record(source_code, record_id, name, mobile="", email="", dob=None):
    return SourceRecord.objects.create(
        source=Source.objects.get(code=source_code), source_record_id=record_id,
        name=name, mobile=mobile, email=email, dob=dob,
    )


@pytest.fixture
def client(db):
    user = User.objects.create_user("steward", password="pass-1234")
    user.groups.add(Group.objects.get(name="Data steward"))
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def data(db):
    dob = date(1984, 7, 12)
    add_record("flexcube", "FX1", "Suresh Kumar", "9822104521", "suresh.kumar@mail.example", dob)
    add_record("branch_csv", "BR1", "Suresh K", "9822107788", "suresh.kumar@mail.example", dob)
    add_record("flexcube", "FX6", "Nandini V Rao", "9741200765", "", date(1981, 9, 9))
    add_record("salesforce", "SF5", "Nandhini Rao", "9741255310", "", date(1981, 9, 9))


def test_everything_needs_login(db):
    anonymous = APIClient()
    for url in ["/api/sources/", "/api/people/", "/api/match/", "/api/auth/me/"]:
        assert anonymous.get(url).status_code == 403


def test_login_and_me(db):
    User.objects.create_user("steward", password="pass-1234")
    c = APIClient()
    assert c.post("/api/auth/login/", {"username": "steward", "password": "wrong"}).status_code == 400
    assert c.post("/api/auth/login/", {"username": "steward", "password": "pass-1234"}).status_code == 200
    assert c.get("/api/auth/me/").json()["username"] == "steward"


def test_sources_list(client, data):
    rows = {s["code"]: s for s in client.get("/api/sources/").json()["results"]}
    assert rows["flexcube"]["record_count"] == 2
    assert rows["flexcube"]["trust"] == "0.85"
