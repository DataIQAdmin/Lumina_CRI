"""The demo sources behave like any file upload: their tables are listed and read again from the uploaded CSVs."""

from ingestion.raw import _fetch, list_tables
from matching import golden_demo


def test_demo_sources_read_from_their_files(db):
    core, app, _ = golden_demo.load(12)
    assert list_tables(core) == ["customer_master"] and list_tables(app) == ["app_users"]
    columns, rows = _fetch(core, "customer_master", 1000)
    assert columns == golden_demo.CORE_COLUMNS and rows == golden_demo.customers(12)[0]
    golden_demo.load(12)  # loading again replaces the files, it does not add more
    assert core.uploads.count() == 1 and app.uploads.count() == 1
