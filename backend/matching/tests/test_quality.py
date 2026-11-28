"""The six data quality dimensions of a golden record (matching/quality.py)."""

from types import SimpleNamespace

from matching import golden_store
from matching.models import GoldenRecord, MatchPair, Profile
from matching.quality import DIMENSIONS, score
from matching.tests.test_match_api import admin, client  # noqa: F401  (admin is a fixture)

A, B = SimpleNamespace(id=1, rows={"total": 3, "clean": 2}), SimpleNamespace(id=2, rows={"total": 1, "clean": 1})


def row(field, value="", record=A, others=(), conflict=False, correction=None):
    return {"field": field, "value": value, "record": record if value else None, "others": list(others),
            "conflict": conflict, "correction": correction}


def same(yes=True):
    return {"record": B, "value": "x", "same": yes}


def test_each_dimension_counts_what_it_says():
    rows = [
        row("name", "Rohan Kumar", others=[same()]),  # two sources agree
        row("dob", "1990-05-12", others=[same(False)], conflict=True),  # identity conflict
        row("pan", "XXXXX1234X"),  # one source: nothing to compare
        row("mobile", "9876543210", others=[same(False)]),  # sources differ, no conflict for contact data
        row("email"), row("aadhaar"), row("address"),  # missing
    ]
    dq = score(rows, [A, B], pending_duplicates=False)
    assert dq["completeness"] == 57  # 4 of the 7 needed fields
    assert dq["validity"] == 75  # 3 of 4 rows passed their rules
    assert dq["accuracy"] == 33 and dq["detail"]["unconfirmed"] == ["dob", "mobile"]
    assert dq["consistency"] == 33 and dq["detail"]["disagree"] == ["dob", "mobile"]
    assert dq["uniqueness"] == 100
    assert dq["integrity"] == 50 and dq["detail"]["conflicts"] == ["dob"]  # dob and pan held; dob conflicts
    assert dq["overall"] == round((57 + 75 + 33 + 33 + 100 + 50) / 6)
    assert dq["detail"]["missing"] == ["aadhaar", "email", "address"]


def test_an_approved_correction_counts_as_confirmed_and_a_pending_duplicate_as_not_unique():
    fix = SimpleNamespace(id=9)
    rows = [row("name", "Rohan Kumar", record=None, correction=fix, others=[same(False)])]
    dq = score(rows, [A], pending_duplicates=True)
    assert dq["accuracy"] == 100 and dq["uniqueness"] == 0
    assert dq["consistency"] == 0  # the sources still disagree with each other


def test_a_single_source_has_no_agreement_to_judge():
    dq = score([row("name", "Asha Rao")], [A], pending_duplicates=False)
    assert dq["accuracy"] is None and dq["consistency"] is None
    assert dq["overall"] == round(sum(dq[d] for d in DIMENSIONS if dq[d] is not None)
                                  / sum(1 for d in DIMENSIONS if dq[d] is not None))


def test_scores_are_saved_with_each_version_and_shown_on_the_person(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="usr_a").person
    record = golden_store.latest(rohan)
    assert set(DIMENSIONS) <= set(record.dq) and record.dq["overall"] is not None
    body = admin.get(f"/api/people/{rohan}/").json()
    assert body["dq"]["overall"] == record.dq["overall"]
    listed = next(x for x in admin.get("/api/people/").json()["results"] if x["person"] == rohan)
    assert listed["quality"] == record.dq["overall"]


def test_a_duplicate_waiting_for_review_lowers_uniqueness_without_a_new_version(admin):
    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="usr_a").person
    mine = Profile.objects.filter(person=rohan).first()
    other = Profile.objects.exclude(person=rohan).first()
    MatchPair.objects.create(a=mine, b=other, score=60, status=MatchPair.REVIEW)
    before = GoldenRecord.objects.filter(person=rohan).count()
    golden_store.save_all([rohan])
    assert GoldenRecord.objects.filter(person=rohan).count() == before
    assert golden_store.latest(rohan).dq["uniqueness"] == 0


def test_people_list_filters_by_a_dimension_below_a_score(admin):
    admin.post("/api/match/run/")
    everyone = admin.get("/api/people/").json()
    assert everyone["quality_min"] == 70 and set(DIMENSIONS) <= set(everyone["results"][0]["dq"])
    for dim in [*DIMENSIONS, "overall"]:
        low = admin.get("/api/people/", {"dim": dim, "below": 101}).json()["results"]
        scored = [x for x in everyone["results"]
                  if (x["quality"] if dim == "overall" else x["dq"][dim]) is not None]
        assert len(low) == len(scored)  # every scored person is below 101
        assert admin.get("/api/people/", {"dim": dim, "below": 0}).json()["count"] == 0
    assert admin.get("/api/people/", {"dim": "nonsense", "below": 0}).json()["count"] == everyone["count"]


def test_quality_dashboard_counts_without_customer_data(admin):
    admin.post("/api/match/run/")
    body = client("agent.q", group="Contact centre agent").get("/api/people/quality/").json()
    assert body["records"] == GoldenRecord.objects.values("person").distinct().count()
    assert [d["key"] for d in body["dimensions"]] == [*DIMENSIONS, "overall"]
    assert all(set(f) == {"field", "label", "missing", "unconfirmed", "disagree", "conflicts"} for f in body["fields"])
    assert "Rohan" not in str(body) and "ABCDE1234F" not in str(body)


def test_versions_say_what_changed(admin):
    from matching.tests.test_match_api import client as make

    admin.post("/api/match/run/")
    rohan = Profile.objects.get(key="AXC1").person
    made = make("rm.v", group="Relationship manager").post(
        f"/api/people/{rohan}/corrections/", {"field": "email", "value": "rohan.v@mail.com",
                                              "evidence_ref": "KYC form #1", "reason": "Customer called"},
        format="json").json()
    admin.post(f"/api/people/corrections/{made['id']}/approve/")
    versions = admin.get(f"/api/people/{rohan}/").json()["versions"]
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["changed"] == ["Email"] and versions[1]["changed"] == []
