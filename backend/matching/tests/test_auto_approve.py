"""The auto_approve setting: off by default, every golden record waits for a person; on, matching approves the
drafts that need nobody's look and leaves conflicts, low quality and records waiting for review to a person."""

from audit.models import AuditEvent
from matching.golden_store import AUTO
from matching.models import GoldenRecord, MatchPair, MatchSettings
from matching.tests.test_match_api import admin, settings_body  # noqa: F401  (admin is a fixture)


def newest():
    out = {}
    for r in GoldenRecord.objects.order_by("person", "-version"):
        out.setdefault(r.person, r)
    return out


def waiting_for_review():
    people = set()
    for a, b in MatchPair.objects.filter(status=MatchPair.REVIEW).values_list("a__person", "b__person"):
        people |= {a, b}
    return people


def test_off_by_default_nothing_is_approved(admin):
    assert admin.get("/api/settings/matching/").json()["settings"]["auto_approve"] is False
    admin.post("/api/match/run/")
    assert not any(r.status == GoldenRecord.APPROVED for r in newest().values())
    assert not AuditEvent.objects.filter(target="golden auto-approve").exists()


def test_on_approves_only_clean_records(admin):
    admin.post("/api/match/run/")
    saved = admin.put("/api/settings/matching/", settings_body(admin, auto_approve=True, quality_min=1), format="json")
    assert saved.status_code == 200, saved.json()

    records = newest().values()
    approved = [r for r in records if r.status == GoldenRecord.APPROVED]
    assert approved, "with quality_min 1, the clean records are approved"
    review = waiting_for_review()
    for r in approved:
        assert r.approved_by == AUTO and r.approved_at is not None
        assert r.conflicts == 0 and r.person not in review
    for r in records:
        if r.status == GoldenRecord.DRAFT:
            assert r.conflicts or r.person in review or (r.dq or {}).get("overall") is None
    event = AuditEvent.objects.get(target="golden auto-approve")
    assert event.actor_name == "system" and event.detail["approved"] == len(approved)


def test_records_below_the_quality_target_wait_for_a_person(admin):
    admin.post("/api/match/run/")
    admin.put("/api/settings/matching/", settings_body(admin, auto_approve=True, quality_min=100), format="json")
    for r in newest().values():
        if r.status == GoldenRecord.APPROVED:
            assert r.dq["overall"] == 100


def test_settings_refuse_a_non_boolean(admin):
    bad = admin.put("/api/settings/matching/", settings_body(admin, auto_approve="yes"), format="json")
    assert bad.status_code == 400
    assert not MatchSettings.objects.filter(values__auto_approve="yes").exists()
