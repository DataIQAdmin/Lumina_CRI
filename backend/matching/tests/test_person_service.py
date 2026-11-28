"""Conversations, the "Before you speak" briefing, KYC and consent for people matching built (customer ID C-...)."""

from datetime import date, timedelta

from compliance.models import KycRecord
from matching.models import Profile
from matching.tests.test_match_api import admin, client  # noqa: F401  (admin is a fixture)
from security import crypto


def rohan(admin):
    admin.post("/api/match/run/")
    return Profile.objects.get(key="AXC1").person


def test_conversations_are_logged_listed_and_closed_on_a_person(admin):
    person = rohan(admin)
    agent = client("agent.one", group="Contact centre agent")
    made = agent.post(f"/api/people/{person}/interactions/", {"channel": "call", "kind": "complaint", "outcome": "escalated",
                                                               "summary": "Card 4111 1111 1111 1234 charged twice"},
                      format="json")
    assert made.status_code == 201, made.json()
    item = made.json()
    assert "XXXX1234" in item["summary"] and item["state"] == "open"
    assert [i["id"] for i in agent.get(f"/api/people/{person}/interactions/").json()] == [item["id"]]
    listed = agent.get("/api/interactions/open/").json()
    assert listed[0]["customer"] == {"id": None, "code": person, "name": "Rohan Kumar"}
    assert agent.post(f"/api/interactions/{item['id']}/close/", {"note": "Refund issued"}, format="json").status_code == 200
    assert agent.get("/api/interactions/open/").json() == []
    assert agent.get("/api/people/C-99999/interactions/").status_code == 404


def test_briefing_and_kyc_are_found_by_the_golden_pan(admin):
    person = rohan(admin)
    KycRecord.objects.create(pan_hash=crypto.fingerprint("ABCDE1234F"), risk=KycRecord.HIGH, risk_reason="Cash deposits",
                             last_kyc=date.today() - timedelta(days=3000))  # re-KYC long overdue
    agent = client("agent.two", group="Contact centre agent")
    agent.post(f"/api/people/{person}/interactions/", {"channel": "call", "kind": "complaint", "outcome": "escalated",
                                                        "summary": "Branch was rude to the customer"}, format="json")
    seen = agent.get(f"/api/people/{person}/briefing/").json()
    kinds = [a["kind"] for a in seen["alerts"]]
    assert "complaint" in kinds and "kyc" in kinds and "compliance" not in kinds  # no tipping off
    assert seen["open_items"] == 1 and seen["last_contact"]["channel"] == "Phone call"
    assert "compliance" in [a["kind"] for a in admin.get(f"/api/people/{person}/briefing/").json()["alerts"]]

    assert agent.get(f"/api/people/{person}/").json()["compliance"]["kyc"]["status"] == "overdue"
    assert "risk" not in agent.get(f"/api/people/{person}/").json()["compliance"]["kyc"]
    assert admin.get(f"/api/people/{person}/").json()["compliance"]["kyc"]["risk"] == "high"


def test_consent_is_recorded_by_pan_and_a_person_without_pan_is_refused(admin):
    person = rohan(admin)
    agent = client("agent.three", group="Contact centre agent")
    got = agent.post(f"/api/people/{person}/consent/", {"purpose": "marketing", "status": "revoked", "channel": "call"},
                     format="json")
    assert got.status_code == 201, got.json()
    assert agent.get(f"/api/people/{person}/").json()["compliance"]["consents"]["marketing"]["status"] == "revoked"
    assert "Do not offer" in str(agent.get(f"/api/people/{person}/briefing/").json()["alerts"])

    arjun = Profile.objects.get(key="usr_c").person  # no PAN anywhere
    refused = agent.post(f"/api/people/{arjun}/consent/", {"purpose": "marketing", "status": "granted", "channel": "call"},
                         format="json")
    assert refused.status_code == 400 and "no PAN" in refused.json()["detail"]


def test_full_pan_is_revealed_with_a_reason_and_audited(admin):
    from audit.models import AuditEvent

    person = rohan(admin)
    assert admin.post(f"/api/people/{person}/reveal/", {"field": "pan", "reason": ""}, format="json").status_code == 400
    assert admin.post(f"/api/people/{person}/reveal/", {"field": "name", "reason": "Verify call"},
                      format="json").status_code == 400
    got = admin.post(f"/api/people/{person}/reveal/", {"field": "pan", "reason": "Verify on call"}, format="json")
    assert got.status_code == 200 and got.json()["value"] == "ABCDE1234F"
    assert AuditEvent.objects.filter(action=AuditEvent.REVEAL, target=person).exists()


def test_people_export_is_csv_without_contact_data(admin):
    person = rohan(admin)
    got = admin.get("/api/people/export/")
    assert got.status_code == 200 and got["Content-Type"].startswith("text/csv")
    text = got.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Customer ID,Name") and person in text
    assert "9876543210" not in text and "ABCDE1234F" not in text
