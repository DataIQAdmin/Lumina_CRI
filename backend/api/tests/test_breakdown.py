import pytest
from django.contrib.auth.models import Group, User
from rest_framework.test import APIClient



def client_for(group):
    """A signed-in client. "Admin" is a superuser (superusers act as administrators)."""
    if group == "Admin":
        user = User.objects.create_superuser("user.admin", password="Strong-pass-123")
    else:
        user = User.objects.create_user(f"user.{group[:4].lower()}", password="Strong-pass-123")
        user.groups.add(Group.objects.get(name=group))
    c = APIClient()
    c.force_authenticate(user)
    return c


CORE = (b"CustomerID,CustomerName,DateOfBirth,PAN,Gender,Country,Residency,LastUpdated\n"
        b"AXC1,Asha Rao,01-01-1990,ABCDE1234F,F,India,R,2026-01-10 10:00:00\n"
        b"AXC2,Ravi Menon,05-05-1975,PQRST5678K,M,U.A.E.,NR,2026-01-10 10:00:00\n"
        b"AXC3,Meera Iyer,02-02-1955,LMNOP4321Z,F,,,2026-01-10 10:00:00\n")
APP = (b"userId,fullName,dob,gender,country,updatedAt\n"
       b"usr_d,Daniel Lee,03-03-2005,M,Singapore,2026-11-01T10:00:00Z\n")


@pytest.fixture
def golden_people(db):
    """Four people built by matching from two systems, with gender, country and residency in their golden records."""
    from matching.tests.test_match_api import source

    admin = client_for("Admin")
    source(admin, "Core banking", "customers", CORE, "CustomerID",
           {"name": "CustomerName", "dob": "DateOfBirth", "pan": "PAN", "gender": "Gender", "country": "Country",
            "residency": "Residency"}, {"customer_id": "CustomerID", "updated_at": "LastUpdated"})
    source(admin, "Mobile app", "users", APP, "userId",
           {"name": "fullName", "dob": "dob", "gender": "gender", "country": "country"},
           {"customer_id": "userId", "updated_at": "updatedAt"})
    assert admin.post("/api/match/run/").json()["people"] == 4
    return admin


def test_breakdown_counts_people_by_country_and_residency(golden_people):
    body = golden_people.get("/api/customers/breakdown/", {"by": "country"}).json()
    counts = {g["key"]: g["count"] for g in body["groups"]}
    assert body["total"] == 4 and body["all"] == 4
    assert counts == {"India": 1, "United Arab Emirates": 1, "Singapore": 1, "unknown": 1}
    residency = {g["key"]: g["count"] for g in golden_people.get("/api/customers/breakdown/", {"by": "residency"}).json()["groups"]}
    assert residency == {"Resident": 1, "NRI": 1, "Foreign national": 0, "unknown": 2}


def test_default_is_the_trust_band_of_people(golden_people):
    body = golden_people.get("/api/customers/breakdown/").json()
    assert body["by"] == "score"
    assert [g["key"] for g in body["groups"]] == ["high", "good", "review", "low", "none"]
    assert sum(g["count"] for g in body["groups"]) == 4


def test_chart_filters_combine(golden_people):
    body = golden_people.get("/api/customers/breakdown/", {"by": "gender", "country": ["India", "Singapore"]}).json()
    assert body["total"] == 2 and body["filters"] == {"country": ["India", "Singapore"]}
    assert {g["key"]: g["count"] for g in body["groups"]} == {"Male": 1, "Female": 1, "Other": 0, "unknown": 0}
    body = golden_people.get("/api/customers/breakdown/", {"by": "gender", "country": "India", "gender": "Male"}).json()
    assert body["total"] == 0


def test_age_bands(golden_people):
    groups = golden_people.get("/api/customers/breakdown/", {"by": "age"}).json()["groups"]
    assert {g["key"]: g["count"] for g in groups} == {"under_25": 1, "25_39": 1, "40_59": 1, "60_plus": 1,
                                                       "unknown": 0}


def test_breakdown_is_for_administrators_only(golden_people):
    for group in ("Contact centre agent", "Relationship manager", "Data steward", "Compliance officer"):
        assert client_for(group).get("/api/customers/breakdown/", {"by": "country"}).status_code == 403
    assert "risk" in [d["key"] for d in golden_people.get("/api/customers/breakdown/").json()["dimensions"]]


def test_counts_only_no_personal_details(golden_people):
    text = golden_people.get("/api/customers/breakdown/", {"by": "source"}).content.decode()
    assert "Asha" not in text and "AXC1" not in text
