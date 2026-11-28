"""Corrections to a person's golden record: evidence, maker-checker, and an approved fix wins over every source."""

from matching import golden_store
from matching.models import GoldenRecord, PersonCorrection, Profile
from matching.tests.test_match_api import admin, client  # noqa: F401  (admin is a fixture)


def golden(c, person):
    return {g["field"]: g for g in c.get(f"/api/people/{person}/").json()["golden"]}


def test_an_approved_correction_wins_and_saves_a_new_version(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="AXC1").person
    maker = client("rm.user", group="Relationship manager")
    checker = client("steward.user", group="Data steward")

    made = maker.post(f"/api/people/{rohan}/corrections/", {"field": "email", "value": "Rohan.Kumar@Mail.com",
                                                            "evidence_ref": "KYC form #4471", "reason": "Customer called"},
                      format="json")
    assert made.status_code == 201, made.json()
    fix = made.json()
    assert fix["value"] == "rohan.kumar@mail.com" and fix["previous_value"] == "rohan@bank.in"
    assert golden(admin, rohan)["email"]["value"] == "rohan@bank.in"  # nothing changes until approved

    assert maker.post(f"/api/people/corrections/{fix['id']}/approve/").status_code == 403  # an RM cannot approve
    assert admin.post(f"/api/people/corrections/{fix['id']}/approve/").status_code == 200
    email = golden(admin, rohan)["email"]
    assert email["value"] == "rohan.kumar@mail.com" and email["rule"] == "Approved correction"
    assert email["record"] is None and "KYC form #4471" in email["why"]
    assert all(o["why"] == "Not chosen: an approved correction wins" for o in email["others"])
    assert [r.status for r in GoldenRecord.objects.filter(person=rohan).order_by("version")] == ["superseded", "draft"]

    # Matching again keeps the correction.
    admin.post("/api/match/run/")
    assert golden(admin, rohan)["email"]["value"] == "rohan.kumar@mail.com"
    assert checker.get(f"/api/people/{rohan}/corrections/").json()[0]["status"] == "approved"


def test_maker_checker_and_evidence_rules(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="AXC1").person
    post = lambda body: admin.post(f"/api/people/{rohan}/corrections/", body, format="json")  # noqa: E731
    assert "evidence" in post({"field": "email", "value": "a@b.com", "reason": "x"}).json()["detail"]
    assert "already the value" in post({"field": "email", "value": "ROHAN@bank.in", "evidence_ref": "e",
                                        "reason": "x"}).json()["detail"]
    assert "Aadhaar cannot" in post({"field": "aadhaar", "value": "1234", "evidence_ref": "e", "reason": "x"}).json()["detail"]
    fix = post({"field": "mobile", "value": "9822104521", "evidence_ref": "call 12", "reason": "new number"}).json()
    assert "already waiting" in post({"field": "mobile", "value": "9822104522", "evidence_ref": "e",
                                      "reason": "x"}).json()["detail"]
    assert "your own" in admin.post(f"/api/people/corrections/{fix['id']}/approve/").json()["detail"]
    steward = client("steward.two", group="Data steward")
    assert "why you are rejecting" in steward.post(f"/api/people/corrections/{fix['id']}/reject/").json()["detail"]
    assert steward.post(f"/api/people/corrections/{fix['id']}/reject/", {"note": "wrong"}, format="json").status_code == 200
    assert PersonCorrection.objects.get(id=fix["id"]).status == "rejected"
    assert golden(admin, rohan)["mobile"]["rule"] == "Most recent"


def test_a_corrected_pan_is_stored_encrypted_and_shown_masked(admin):
    admin.post("/api/match/run/")
    arjun = Profile.objects.get(key="usr_c").person
    fix = admin.post(f"/api/people/{arjun}/corrections/", {"field": "pan", "value": "abcpk1234f", "evidence_ref": "PAN card",
                                                           "reason": "missing"}, format="json").json()
    assert fix["value"] == "XXXXX1234X"
    assert "ABCPK1234F" not in PersonCorrection.objects.get(id=fix["id"]).value
    client("steward.three", group="Data steward").post(f"/api/people/corrections/{fix['id']}/approve/")
    assert golden_store.latest(arjun).items.get(field="pan").value == "XXXXX1234X"
