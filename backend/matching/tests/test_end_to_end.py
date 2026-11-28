"""End to end on the demo data (matching/golden_demo.py): raw tables, column rules and mapping, then matching,
golden records, the six quality scores, the review queue and approval."""

from matching import golden_demo, golden_store, service
from matching.models import GoldenRecord, MatchPair, Profile
from matching.quality import DIMENSIONS
from matching.tests.test_match_api import client

N = 60


def person_of(key):
    return Profile.objects.get(key=key).person


def test_raw_data_to_approved_golden_records(db):
    _, _, answer = golden_demo.load(N)
    summary = service.run("test")
    assert summary["profiles"] == Profile.objects.count() and summary["review"] and summary["conflicts"]

    # The app records the answer key links to a core customer join that customer, duplicates included. Kept
    # apart until a person decides: a different date of birth (i % 10 == 3), no PAN or email (i % 10 == 7: too
    # little to be sure), and a core row held back by its rule, which gives matching nothing to compare (i % 20 == 9).
    for core_id, users in answer.items():
        i = int(core_id[3:]) - 100000
        together = len({person_of(u) for u in users} | {person_of(core_id)}) == 1
        assert together is not (i % 10 in (3, 7) or i % 20 == 9), core_id

    # A bad mobile holds the core row back: validity says so.
    bad = golden_store.latest(person_of("AXC100009"))
    assert bad.dq["validity"] == 0 and bad.dq["detail"]["rows"] == {"total": 1, "clean": 0}

    # No PAN and no email: completeness says so.
    thin = golden_store.latest(person_of("AXC100007"))
    assert {"pan", "email"} <= set(thin.dq["detail"]["missing"]) and thin.dq["completeness"] < 100

    # Every person has a saved golden record with all six scores.
    people = set(Profile.objects.values_list("person", flat=True))
    assert set(GoldenRecord.objects.values_list("person", flat=True)) == people
    assert all(set(DIMENSIONS) <= set(r.dq) for r in GoldenRecord.objects.all())

    # A different date of birth for the same PAN waits for review; confirming it makes a conflict in the queue.
    pair = MatchPair.objects.filter(status=MatchPair.REVIEW, a__key="AXC100003").first() or \
        MatchPair.objects.get(status=MatchPair.REVIEW, b__key="AXC100003")
    steward = client("e2e.steward", group="Data steward")
    assert steward.post(f"/api/match/pairs/{pair.id}/decide/", {"same": True}, format="json").status_code == 200
    rohan = person_of("AXC100003")
    queued = {x["person"]: x for x in steward.get("/api/people/review/").json()["results"]}
    assert "conflict" in queued[rohan]["reasons"] and queued[rohan]["conflicts"] == ["Date of birth"]
    assert steward.post(f"/api/people/{rohan}/approve/").status_code == 400  # settle the conflict first

    # A clean customer: approve, and it leaves the queue.
    clean = person_of("AXC100000")
    assert steward.post(f"/api/people/{clean}/approve/").status_code == 200
    assert golden_store.latest(clean).status == GoldenRecord.APPROVED
    assert clean not in {x["person"] for x in steward.get("/api/people/review/").json()["results"]}

    # Running again on the same data keeps IDs, decisions and the approval, and adds no version.
    versions = GoldenRecord.objects.count()
    service.run("test")
    assert person_of("AXC100000") == clean and golden_store.latest(clean).status == GoldenRecord.APPROVED
    assert MatchPair.objects.filter(status=MatchPair.CONFIRMED).count() == 1
    assert GoldenRecord.objects.count() == versions
