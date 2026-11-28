import pytest
from django.contrib.auth.models import Group, User
from rest_framework.test import APIClient

from accounts.masking import mask_dob, mask_email, mask_mobile
from audit.models import AuditEvent


def client_for(role_group):
    user = User.objects.create_user(f"user-{role_group or 'none'}", password="pass-1234")
    if role_group:
        user.groups.add(Group.objects.get(name=role_group))
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_maskers():
    assert mask_mobile("9822104521") == "98xxxx4521"
    assert mask_email("suresh.kumar@mail.example") == "s•••@mail.example"
    assert mask_dob("1984-07-12") == "1984-••-••"
    assert mask_mobile("") == ""


def test_account_without_role_sees_nothing_but_itself(db):
    c = client_for(None)
    assert c.get("/api/people/").status_code == 403
    me = c.get("/api/auth/me/").json()
    assert me["role"] is None and me["capabilities"] == []


@pytest.mark.parametrize(
    "group, sync_ok, review_ok, audit_ok, export_ok",
    [
        ("Relationship manager", False, False, False, False),
        ("Contact centre agent", False, False, False, False),
        ("Data steward", True, True, False, True),
        ("Compliance officer", False, True, True, True),
    ],
)
def test_capabilities_per_role(db, monkeypatch, group, sync_ok, review_ok, audit_ok, export_ok):
    import api.views
    from ingestion.sync import SyncResult

    monkeypatch.setattr(api.views, "sync_source", lambda code, **kwargs: SyncResult(fetched=0))
    c = client_for(group)
    assert (c.post("/api/sources/flexcube/sync/").status_code == 200) is sync_ok
    assert (c.get("/api/match/pairs/").status_code == 200) is review_ok
    assert (c.get("/api/audit/").status_code == 200) is audit_ok
    assert (c.get("/api/people/export/").status_code == 200) is export_ok


def test_actions_are_audited(db):
    User.objects.create_user("rm", password="pass-1234").groups.add(Group.objects.get(name="Relationship manager"))
    c = APIClient()
    c.post("/api/auth/login/", {"username": "rm", "password": "wrong"})
    c.post("/api/auth/login/", {"username": "rm", "password": "pass-1234"})
    c.post("/api/sources/flexcube/sync/")  # not allowed for this role
    c.post("/api/auth/logout/")

    actions = list(AuditEvent.objects.order_by("id").values_list("action", flat=True))
    assert actions == ["login_failed", "login", "denied", "logout"]
    denied = AuditEvent.objects.get(action="denied")
    assert denied.actor_name == "rm" and denied.role == "relationship_manager"


def test_audit_events_cannot_be_changed_or_deleted(db):
    event = AuditEvent.objects.create(actor_name="x", action=AuditEvent.LOGIN)
    event.target = "edited"
    with pytest.raises(ValueError):
        event.save()
    with pytest.raises(ValueError):
        event.delete()


