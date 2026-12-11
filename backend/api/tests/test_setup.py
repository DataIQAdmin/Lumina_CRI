"""The setup checklist of one source: each step turns done as the source is read, mapped, given rules and matched."""

import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from ingestion.models import ColumnRule, FieldMap
from ingestion.raw import save_table
from matching.models import Profile
from sources.models import Source


@pytest.fixture
def admin(db):
    c = APIClient()
    c.force_authenticate(User.objects.create_user("setup.admin", password="Strong-pass-123", is_superuser=True))
    return c


def test_steps_turn_done_in_order(admin):
    source = Source.objects.create(code="crm-setup", name="CRM", connector_type="postgres", trust=0.5)
    steps = admin.get("/api/setup/crm-setup/").json()
    assert steps["connected"]["done"] and not steps["tables"]["done"] and not steps["mapped"]["done"]

    save_table(source, "people", ["id", "full_name"], [["P1", "Asha Rao"], ["P2", ""]])
    assert admin.get("/api/setup/crm-setup/").json()["tables"] == {"done": True, "count": 1}

    FieldMap.objects.create(source=source, table="people", field="customer_id", column="id")
    FieldMap.objects.create(source=source, table="people", field="name", column="full_name")
    steps = admin.get("/api/setup/crm-setup/").json()
    assert steps["mapped"]["done"] and "Name" not in steps["mapped"]["missing"]
    assert not steps["rules"]["done"] and not steps["silver"]["done"]

    ColumnRule.objects.create(source=source, table="people", column="full_name", pattern=r"^\S.*$")
    steps = admin.get("/api/setup/crm-setup/").json()
    assert steps["rules"] == {"done": True, "tables": 1, "of": 1}
    assert steps["silver"] == {"done": True, "rows": 1}  # the empty name is held back

    Profile.objects.create(source=source, key="P1", person="C-10001")
    assert admin.get("/api/setup/crm-setup/").json()["matched"] == {"done": True, "profiles": 1, "people": 1}


def test_unknown_source(admin):
    assert admin.get("/api/setup/nope/").status_code == 404
