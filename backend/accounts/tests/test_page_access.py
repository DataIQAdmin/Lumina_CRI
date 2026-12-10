from accounts.tests.test_user_admin import client_for, staff


def test_admin_limits_a_roles_pages(db):
    admin = client_for(staff("admin.axis", admin=True))
    steward_user = staff("steward.x", "Data steward")
    steward = client_for(steward_user)

    listed = admin.get("/api/studio/page-access/").json()
    assert {"key": "approvals", "label": "Review queue", "needs": "view_matches"} in listed["pages"]
    agent_row = next(r for r in listed["roles"] if r["role"] == "agent")
    assert "approvals" not in agent_row["allowed"] and "data-quality" in agent_row["allowed"]
    assert all(r["role"] != "admin" for r in listed["roles"])
    assert steward.get("/api/auth/me/").json()["pages"] is None  # no limit yet: every page

    saved = admin.put("/api/studio/page-access/", {"role": "steward", "pages": ["home", "customers"]}, format="json")
    assert saved.status_code == 200
    assert client_for(steward_user).get("/api/auth/me/").json()["pages"] == ["home", "customers"]

    admin.put("/api/studio/page-access/", {"role": "steward", "pages": None}, format="json")
    assert client_for(steward_user).get("/api/auth/me/").json()["pages"] is None


def test_page_access_checks(db):
    admin = client_for(staff("admin.axis", admin=True))
    bad = [{"role": "admin", "pages": ["home"]}, {"role": "steward", "pages": ["nope"]}, {"role": "steward", "pages": []}]
    for body in bad:
        assert admin.put("/api/studio/page-access/", body, format="json").status_code == 400
    assert client_for(staff("steward.x", "Data steward")).get("/api/studio/page-access/").status_code == 403


def test_person_gets_extra_pages_on_top_of_role(db):
    admin = client_for(staff("admin.axis", admin=True))
    agent = staff("agent.x", "Contact centre agent")
    admin.put("/api/studio/page-access/", {"role": "agent", "pages": ["home", "customers"]}, format="json")

    detail = admin.get(f"/api/users/{agent.pk}/").json()
    assert detail["role_pages"] == ["home", "customers"] and detail["pages_count"] == 2

    saved = admin.patch(f"/api/users/{agent.pk}/", {"extra_pages": ["data-quality"]}, format="json")
    assert saved.status_code == 200 and saved.json()["extra_pages"] == ["data-quality"]
    assert client_for(agent).get("/api/auth/me/").json()["pages"] == ["home", "customers", "data-quality"]
    assert admin.patch(f"/api/users/{agent.pk}/", {"extra_pages": ["nope"]}, format="json").status_code == 400
    assert admin.get("/api/studio/page-access/").json()["roles"][1]["users"] >= 0
