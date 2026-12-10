"""Home dashboard (GET /api/home/): golden record counts and the three places customers are held back, for every
role, with no customer details and nothing about connectors."""

import json

from matching.models import MatchPair, Profile
from matching.tests.test_match_api import admin, client  # noqa: F401  (admin is a fixture)


def test_home_counts_the_funnel_and_what_is_held_back(admin):
    admin.post("/api/match/run/")
    body = admin.get("/api/home/").json()

    funnel = {x["key"]: x["count"] for x in body["funnel"]}
    assert funnel["profiles"] == Profile.objects.count()
    assert funnel["rows"] >= funnel["clean"]
    assert body["held"]["rules"]["rows"] == funnel["rows"] - funnel["clean"]
    assert body["customers"] == funnel["customers"] > 0
    assert body["golden"] == funnel["golden"] >= body["approved"]

    in_review = MatchPair.objects.filter(status=MatchPair.REVIEW).count()
    matching = body["held"]["matching"]
    assert matching["review"] + matching["conflict"] == in_review
    assert body["held"]["approval"]["draft"] == body["golden"] - body["approved"]
    assert len(body["months"]) == 12
    assert sum(x["count"] for x in body["bands"]) == body["customers"]


def test_approving_moves_a_record_out_of_held_back(admin):
    admin.post("/api/match/run/")
    before = admin.get("/api/home/").json()
    person = Profile.objects.get(key="AXC1").person
    assert admin.post(f"/api/people/{person}/approve/").status_code == 200
    after = admin.get("/api/home/").json()
    assert after["approved"] == before["approved"] + 1
    assert after["held"]["approval"]["draft"] == before["held"]["approval"]["draft"] - 1


def test_every_role_sees_counts_only(admin):
    admin.post("/api/match/run/")
    rm = client("rm.home", group="Relationship manager")
    response = rm.get("/api/home/")
    assert response.status_code == 200
    text = json.dumps(response.json())
    for secret in ("Rohan", "Priya", "ABCDE1234F", "9876543210", "rohan@bank.in"):
        assert secret not in text
    for source in Profile.objects.values_list("source__name", flat=True).distinct():
        assert source not in text  # connectors stay off the home page
