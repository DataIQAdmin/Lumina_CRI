"""Saved golden records: one version per change, approvals that go stale when the record changes, history kept."""

from matching import golden_store
from matching.models import GoldenApproval, GoldenRecord, GoldenValue, MatchPair, Profile
from matching.tests.test_match_api import admin, settings_body  # noqa: F401  (admin is a fixture)


def versions(person):
    return list(GoldenRecord.objects.filter(person=person).order_by("version").values_list("version", "status"))


def test_matching_saves_one_golden_record_per_person(admin):
    admin.post("/api/match/run/")
    people = set(Profile.objects.values_list("person", flat=True))
    assert set(GoldenRecord.objects.values_list("person", flat=True)) == people
    rohan = Profile.objects.get(key="usr_a").person
    record = golden_store.latest(rohan)
    assert record.version == 1 and record.status == GoldenRecord.DRAFT and record.conflicts == 0
    name = record.items.get(field="name")
    assert (name.value, name.source_key, name.rule) == ("Rohan Kumar", "AXC1", "Source order")
    assert name.others[0]["key"] == "usr_a" and name.others[0]["value"] == "Rohan K"
    assert "ABCDE1234F" not in str(list(GoldenValue.objects.values_list("value", "others")))  # PAN stays masked


def test_running_again_on_the_same_data_adds_no_version(admin):
    admin.post("/api/match/run/")
    before = GoldenRecord.objects.count()
    admin.post("/api/match/run/")
    assert GoldenRecord.objects.count() == before


def test_a_change_adds_a_version_and_an_approval_goes_stale(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="usr_a").person
    assert admin.post(f"/api/people/{rohan}/approve/").json() == {"approved": True}
    assert versions(rohan) == [(1, "approved")]

    # The mobile app first in source order: the golden name changes, so a new version replaces the approved one.
    app = next(s["code"] for s in admin.get("/api/settings/matching/").json()["sources"] if s["name"] == "Mobile app")
    admin.put("/api/settings/matching/", settings_body(admin, source_order=[app]), format="json")
    assert versions(rohan) == [(1, "stale"), (2, "draft")]
    got = admin.get(f"/api/people/{rohan}/").json()
    assert got["version"] == 2 and got["status"] == "draft"
    assert got["approval"]["current"] is False and got["approval"]["by"] == "match.admin"
    assert [v["status"] for v in got["versions"]] == ["draft", "stale"]
    assert next(g for g in got["golden"] if g["field"] == "name")["value"] == "Rohan K"
    assert admin.get("/api/people/", {"q": "AXC1"}).json()["results"][0]["approved"] is False

    assert admin.post(f"/api/people/{rohan}/approve/").status_code == 200
    assert versions(rohan) == [(1, "stale"), (2, "approved")]


def test_a_conflict_is_saved_and_blocks_approval(admin):
    admin.post("/api/match/run/")
    pair = MatchPair.objects.get(status="review")
    admin.post(f"/api/match/pairs/{pair.id}/decide/", {"same": True}, format="json")
    priya = Profile.objects.get(key="usr_b").person
    record = golden_store.latest(priya)
    assert record.conflicts == 1 and record.items.get(field="dob").conflict
    assert admin.post(f"/api/people/{priya}/approve/").status_code == 400
    assert golden_store.latest(priya).status == GoldenRecord.DRAFT


def test_a_person_who_is_gone_is_retired(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="usr_a").person
    app = Profile.objects.get(key="usr_a")
    admin.post(f"/api/people/{rohan}/keep-apart/", {"record": app.id}, format="json")
    persons = set(Profile.objects.values_list("person", flat=True))
    live = set(GoldenRecord.objects.filter(status__in=golden_store.LIVE).values_list("person", flat=True))
    assert live == persons  # every person has one live golden record, and only people who exist
    for person in set(GoldenRecord.objects.values_list("person", flat=True)) - persons:
        assert golden_store.latest(person).status == GoldenRecord.RETIRED


def test_an_approval_made_before_records_were_saved_carries_over(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="usr_a").person
    fingerprint = golden_store.latest(rohan).fingerprint
    GoldenRecord.objects.all().delete()  # as before this change: nothing saved, only the old approval
    GoldenApproval.objects.create(person=rohan, fingerprint=fingerprint, approved_by="old.steward")
    golden_store.save_all()
    record = golden_store.latest(rohan)
    assert record.status == GoldenRecord.APPROVED and record.approved_by == "old.steward"
