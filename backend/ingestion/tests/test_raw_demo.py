"""The 11-table demo data: which rows each connector gets, and loading them into PostgreSQL."""

import csv
import io
import uuid

import psycopg
import pytest
from django.conf import settings as django_settings
from django.core.management import call_command
from django.db import connection

from ingestion.raw_demo import TABLES, customer_positions, sample, write_csv_folder

N = 100  # customers in the fake files


@pytest.fixture
def folder(tmp_path):
    """Tiny versions of the 11 files: customer C0..C99, account A0..A99 (not linked to customers, like the real
    files), one product per account, one contact row of each kind per customer and per product."""
    def write(name, header, rows):
        with open(tmp_path / name, "w", encoding="utf-8", newline="") as handle:
            w = csv.writer(handle)
            w.writerow(header)
            w.writerows(rows)

    write("customer_master_final.csv", ["CustomerID", "CustomerName", "PAN", "Note"],
          [[f"C{i}", f"Person {i}", "", ""] for i in range(N)])
    for file in ["Customer_Address_Test_Data.csv", "Customer_Email_Test_Data.csv", "Customer_Phone_Test_Data.csv",
                 "Customer_Employer_Test_Data.csv", "AML_Test_Data.csv"]:
        write(file, ["RowID", "CustomerID", "Value"], [[f"R{i}", f"C{i}", f"v{i}"] for i in range(N)])
    write("account_master_final_combined_1M.csv", ["AccountID", "CustomerID"], [[f"A{i}", f"X{i}"] for i in range(N)])
    write("Product_Account_Test_Data.csv", ["ProductAccountID", "AccountID"], [[f"P{i}", f"A{i}"] for i in range(N)])
    for file in ["Product_Account_Address_Test_Data.csv", "Product_Account_Email_Test_Data.csv",
                 "Product_Account_Phone_Test_Data.csv"]:
        write(file, ["RowID", "ProductAccountID"], [[f"Q{i}", f"P{i}"] for i in range(N)])
    return tmp_path


def ids(tables, name="customer_master"):
    return {r[0] for r in tables[name][1]}


def test_every_connector_of_a_bank_shares_70_percent():
    one, two = customer_positions(N, "axis", 1, 10), customer_positions(N, "axis", 2, 10)
    assert len(one) == len(two) == 10
    assert len(set(one) & set(two)) == 7  # 70% the same customers
    assert not set(one) & set(customer_positions(N, "hdfc", 1, 10))  # banks use different halves


def test_sample_keeps_every_linked_row_and_all_11_tables(folder):
    tables = sample(folder, "axis", 1, 10)
    assert set(tables) == {t[0] for t in TABLES}
    customers = ids(tables)
    assert len(customers) == 10
    for name in ["customer_address", "customer_email", "customer_phone", "customer_employer", "customer_aml"]:
        assert {r[1] for r in tables[name][1]} == customers  # only rows of the chosen customers, all of them
    accounts = ids(tables, "account_master")
    assert len(accounts) == 10 and {r[1] for r in tables["product_account"][1]} == accounts
    products = ids(tables, "product_account")
    assert {r[1] for r in tables["product_account_phone"][1]} == products
    first = tables["customer_master"][1][0]
    assert first[0] == "C0" and first[1] != "Person 0" and first[3] == ""  # people are fake, the rest as in the file


def test_too_many_customers_is_refused(folder):
    with pytest.raises(ValueError):
        sample(folder, "axis", 3, 40)  # 28 shared + 3 x 12 own does not fit in 50


def test_csv_export(folder, tmp_path):
    out = write_csv_folder(sample(folder, "hdfc", 4, 10), tmp_path / "out")
    assert len(list(out.glob("*.csv"))) == 11


@pytest.fixture
def pg_url(db):
    cfg = django_settings.DATABASES["default"]
    return (f"postgresql://{cfg['USER']}:{cfg['PASSWORD']}@{cfg['HOST']}:{cfg['PORT']}/"
            f"{connection.settings_dict['NAME']}")


def test_postgres_load_replaces_the_old_demo_tables(folder, pg_url, monkeypatch, settings):
    params = dict(conninfo=pg_url, autocommit=True)
    with psycopg.connect(**params) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS core")
        conn.execute("CREATE TABLE IF NOT EXISTS core.customers (id text)")
    monkeypatch.setattr("getpass.getpass", lambda prompt="": pg_url)
    out = io.StringIO()
    call_command("seed_raw_source", "postgres", "--bank", "axis", "--data", str(folder), "--customers", "10", stdout=out)
    with psycopg.connect(**params) as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'core'").fetchall()}
        assert {t[0] for t in TABLES} <= tables and "customers" not in tables  # old demo table gone
        assert conn.execute('SELECT count(*) FROM core.customer_master').fetchone()[0] == 10
        assert conn.execute('SELECT "Note" FROM core.customer_master LIMIT 1').fetchone()[0] is None  # empty stays empty
        conn.execute("DROP SCHEMA core CASCADE")
    assert "customer_master" in out.getvalue()


def test_core_banking_uses_cif_numbers_everywhere(folder):
    from ingestion.bank_demo import core_tables

    tables, people = core_tables(folder, "axis", 10)
    cifs = {p["cif"] for p in people}
    assert len(cifs) == 10 and all(c.startswith("AXC") for c in cifs)
    for name in ["customer_address", "customer_email", "customer_phone"]:
        assert {r[1] for r in tables[name][1]} == cifs  # linked tables point at the same CIF numbers
    header, rows = tables["customer_master"]
    stamp = header.index("LastUpdatedTimestamp")
    assert all(r[stamp][:4] in {"2023", "2024", "2025"} for r in rows)  # core banking was updated long ago


def test_mobile_app_overlaps_core_banking_like_a_real_bank(folder, monkeypatch):
    from ingestion import bank_demo

    # The tiny test files hold 50 customers per bank, so the app shares 20 of 30 instead of 70 of 100.
    monkeypatch.setattr(bank_demo, "SHARED", 20)
    monkeypatch.setattr(bank_demo, "APP_ONLY", 7)
    SHARED, APP_ONLY, DUPLICATES = 20, 7, bank_demo.DUPLICATES
    _, people = bank_demo.core_tables(folder, "hdfc", 30)
    collections, key = bank_demo.app_collections("hdfc", people)
    app_collections = bank_demo.app_collections
    users = collections["app_users"]
    assert len(users) == SHARED + APP_ONLY + DUPLICATES
    assert all(u["userId"].startswith("usr_") and "profile" in u for u in users)  # its own IDs and nested shape
    linked = sum("cifRef" in u for u in users)
    assert 10 < linked < SHARED  # most shared customers carry their CIF number, some must be matched another way
    assert sum(1 for k in key if k["core"]) == SHARED and sum(1 for k in key if not k["core"]) == APP_ONLY
    assert sum(1 for k in key if len(k["app"]) == 2) == DUPLICATES
    assert sorted(k["conflict"] for k in key if k["conflict"]) == ["dob", "pan"]
    assert {len(d) for d in [collections["app_addresses"], collections["app_devices"]]} == {len(users)}
    again, _ = app_collections("hdfc", people)
    assert again == collections  # the same data every time


def test_mobile_app_grows_with_core_banking(folder, monkeypatch):
    from ingestion import bank_demo

    monkeypatch.setattr(bank_demo, "SHARED", 20)
    monkeypatch.setattr(bank_demo, "APP_ONLY", 7)
    _, people = bank_demo.core_tables(folder, "axis", 45)
    one, _ = bank_demo.app_collections("axis", people)
    two, key = bank_demo.app_collections("axis", people, scale=2)
    assert len(two["app_users"]) == 2 * len(one["app_users"]) == 2 * (20 + 7 + bank_demo.DUPLICATES)
    assert sum(1 for k in key if k["core"]) == 40 and sum(1 for k in key if not k["core"]) == 14
    assert sum(1 for k in key if len(k["app"]) == 2) == 2 * bank_demo.DUPLICATES
    assert sorted(k["conflict"] for k in key if k["conflict"]) == ["dob", "dob", "pan", "pan"]
    assert len({u["userId"] for u in two["app_users"]}) == len(two["app_users"])  # no user ID twice
    try:
        bank_demo.app_collections("axis", people, scale=3)  # 60 shared, only 45 in core banking
    except ValueError:
        pass
    else:
        raise AssertionError("Sharing more customers than core banking has must fail.")
