"""Running matching again builds golden records only for the people whose records changed."""

from ingestion.models import RawTable
from ingestion.raw import save_table
from matching import golden_demo, golden_store, service
from matching.models import GoldenRecord, Profile


def test_second_run_rebuilds_only_what_changed(db):
    core, _, _ = golden_demo.load(20)
    first = service.run("test")
    assert first["rebuilt"] == len(set(Profile.objects.values_list("person", flat=True)))
    versions = GoldenRecord.objects.count()

    assert service.run("test")["rebuilt"] == 0  # same data: nothing to build
    assert GoldenRecord.objects.count() == versions

    # One customer moves city in core banking: only that person is built again, and gets a new version.
    rows, columns = golden_demo.customers(20)[0], golden_demo.CORE_COLUMNS
    rows[0][columns.index("City")] = "Pune"
    save_table(core, "customer_master", columns, rows)
    moved = Profile.objects.get(key="AXC100000").person
    again = service.run("test")
    assert again["rebuilt"] == 1
    assert GoldenRecord.objects.count() == versions + 1
    assert golden_store.latest(moved).items.get(field="city").value == "Pune"


def test_full_run_rebuilds_everyone(db):
    golden_demo.load(10)
    service.run("test")
    people = len(set(Profile.objects.values_list("person", flat=True)))
    assert service.run("test", full=True)["rebuilt"] == people
