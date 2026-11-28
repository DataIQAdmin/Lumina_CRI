"""Stable customer IDs (C-10001) that survive matching again, keep-apart and merges; the new golden fields."""

from types import SimpleNamespace

from matching import golden, normalize
from matching.models import MatchPair, Person, Profile
from matching.settings import DEFAULTS, GOLDEN_FIELDS
from matching.tests.test_match_api import admin, settings_body  # noqa: F401  (admin is a fixture)


def person_of(key):
    return Profile.objects.get(key=key).person


def test_every_person_gets_a_c_number(admin):
    admin.post("/api/match/run/")
    codes = set(Profile.objects.values_list("person", flat=True))
    assert len(codes) == 5 and all(c.startswith("C-1") for c in codes)
    assert codes == {p.code for p in Person.objects.all()}
    assert person_of("AXC1") == person_of("usr_a")


def test_ids_stay_the_same_when_matching_runs_again(admin):
    admin.post("/api/match/run/")
    before = dict(Profile.objects.values_list("key", "person"))
    admin.post("/api/match/run/")
    assert dict(Profile.objects.values_list("key", "person")) == before
    assert Person.objects.count() == 5  # no new IDs


def test_a_merge_keeps_one_id_and_a_split_keeps_the_bigger_part(admin):
    admin.post("/api/match/run/")
    core, app = person_of("AXC2"), person_of("usr_b")
    assert core != app
    pair = MatchPair.objects.get(status="review")
    admin.post(f"/api/match/pairs/{pair.id}/decide/", {"same": True}, format="json")
    merged = person_of("AXC2")
    assert merged == person_of("usr_b") and merged in (core, app)

    rohan = person_of("AXC1")
    app_profile = Profile.objects.get(key="usr_a")
    admin.post(f"/api/people/{rohan}/keep-apart/", {"record": app_profile.id}, format="json")
    assert person_of("usr_a") != person_of("AXC1")
    assert rohan in (person_of("AXC1"), person_of("usr_a"))  # one part keeps the ID
    assert len(set(Person.objects.values_list("number", flat=True))) == Person.objects.count()


def test_new_golden_fields_are_chosen_and_settings_saved_before_them_still_work(admin):
    assert {"country", "residency", "ckyc", "father_name", "perm_address", "occupation", "income"} <= set(GOLDEN_FIELDS)
    old_screen = settings_body(admin)
    old_screen["field_rules"] = {f: r for f, r in old_screen["field_rules"].items() if f in DEFAULTS["field_rules"]
                                 and f not in ("country", "residency")}
    assert admin.put("/api/settings/matching/", old_screen, format="json").status_code == 200

    src = SimpleNamespace(name="Core", trust=0.9)
    rec = SimpleNamespace(id=1, source=src, source_id=1, key="K1", updated_at=None,
                          values={"country": "U.A.E.", "residency": "NRE"},
                          keys={"country": normalize.country("U.A.E."), "residency": normalize.residency("NRE")})
    other = SimpleNamespace(id=2, source=SimpleNamespace(name="App", trust=0.5), source_id=2, key="K2", updated_at=None,
                            values={"country": "United Arab Emirates"}, keys={})
    rows = {r["field"]: r for r in golden.build([rec, other])}
    assert rows["country"]["value"] == "U.A.E." and rows["country"]["others"][0]["same"] is True
    assert rows["residency"]["value"] == "NRE"
