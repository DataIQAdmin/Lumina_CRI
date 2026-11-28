"""The steward's review queue (Phase 4): conflicts, low data quality and corrections waiting for a second person
are listed until a person clears them; nobody approves their own fix; every decision is in the audit log."""

from audit.models import AuditEvent
from matching import golden_store
from matching.models import GoldenRecord, MatchPair, MatchSettings, Profile
from matching.settings import DEFAULTS
from matching.tests.test_match_api import admin, client  # noqa: F401  (admin is a fixture)


def queue(c, reason=""):
    return c.get("/api/people/review/", {"reason": reason} if reason else {}).json()


def in_queue(c, person):
    return next((x for x in queue(c)["results"] if x["person"] == person), None)


def priya_in_conflict(admin):
    admin.post("/api/match/run/")
    pair = MatchPair.objects.get(status="review")
    admin.post(f"/api/match/pairs/{pair.id}/decide/", {"same": True}, format="json")  # two different dates of birth
    return Profile.objects.get(key="usr_b").person


def test_a_conflict_waits_in_the_queue_first(admin):
    priya = priya_in_conflict(admin)
    body = queue(admin)
    assert body["results"][0]["person"] == priya  # conflicts come first
    item = body["results"][0]
    assert "conflict" in item["reasons"] and item["conflicts"] == ["Date of birth"]
    assert body["counts"]["conflict"] == 1
    assert [x["person"] for x in queue(admin, "conflict")["results"]] == [priya]


def test_low_quality_is_listed_by_the_setting_and_approving_clears_it(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="AXC1").person
    record = golden_store.latest(rohan)
    MatchSettings.objects.update_or_create(pk=1, defaults={"values": {"quality_min": 100}})
    low = [d for d, v in record.dq.items() if isinstance(v, int) and d != "overall" and v < 100]
    item = in_queue(admin, rohan)
    if low:
        assert "quality" in item["reasons"] and set(item["low"]) == set(low)
    MatchSettings.objects.update_or_create(pk=1, defaults={"values": {"quality_min": 1}})
    assert in_queue(admin, rohan) is None or "quality" not in in_queue(admin, rohan)["reasons"]

    MatchSettings.objects.update_or_create(pk=1, defaults={"values": {"quality_min": 100}})
    assert admin.post(f"/api/people/{rohan}/approve/").status_code == 200
    assert in_queue(admin, rohan) is None  # approved: the steward has looked at it
    assert AuditEvent.objects.filter(action=AuditEvent.MERGE, target=f"golden {rohan}").exists()


def test_a_correction_waits_for_someone_else_and_every_decision_is_audited(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="AXC1").person
    maker = client("steward.maker", group="Data steward")
    made = maker.post(f"/api/people/{rohan}/corrections/", {"field": "email", "value": "rohan.k@mail.com",
                                                            "evidence_ref": "KYC form #9", "reason": "Customer called"},
                      format="json").json()
    item = in_queue(admin, rohan)
    assert "correction" in item["reasons"] and item["corrections"][0]["id"] == made["id"]
    assert maker.get("/api/people/corrections/").json()["count"] == 1

    refused = maker.post(f"/api/people/corrections/{made['id']}/approve/")
    assert refused.status_code == 400  # self-approval is blocked
    assert admin.post(f"/api/people/corrections/{made['id']}/approve/").status_code == 200
    assert admin.get("/api/people/corrections/").json()["count"] == 0
    item = in_queue(admin, rohan)
    assert item is None or "correction" not in item["reasons"]
    actions = set(AuditEvent.objects.filter(target=rohan).values_list("action", flat=True))
    assert {AuditEvent.CORRECTION_PROPOSED, AuditEvent.CORRECTION_APPROVED} <= actions


def test_who_may_see_the_queue_and_set_the_floor(admin):
    assert client("rm.q", group="Relationship manager").get("/api/people/review/").status_code == 403
    assert client("st.q", group="Data steward").get("/api/people/review/").status_code == 200
    assert client("rm.c", group="Relationship manager").get("/api/people/corrections/").status_code == 403
    body = admin.get("/api/settings/matching/").json()["settings"]
    assert body["quality_min"] == DEFAULTS["quality_min"]
    bad = admin.put("/api/settings/matching/", {**body, "quality_min": 0}, format="json")
    assert bad.status_code == 400
    good = admin.put("/api/settings/matching/", {**body, "quality_min": 80}, format="json")
    assert good.status_code == 200 and good.json()["settings"]["quality_min"] == 80
    assert queue(admin)["quality_min"] == 80
    assert GoldenRecord.objects.exists()  # saving settings ran matching again
