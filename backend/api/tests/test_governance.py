"""AI governance: AI questions and their ratings, read back for compliance officers and administrators."""

import pytest
from django.contrib.auth.models import Group, User
from rest_framework.test import APIClient

from audit.models import AuditEvent


def _client(name, group=None, superuser=False):
    user = User.objects.create_user(name, password="Strong-pass-123", is_superuser=superuser)
    if group:
        user.groups.add(Group.objects.get(name=group))
    c = APIClient()
    c.force_authenticate(user)
    return c, user


def _asked(user, **detail):
    return AuditEvent.objects.create(actor=user, actor_name=user.username, role="agent", action=AuditEvent.AI_REQUEST,
                                     target="assistant", detail={"feature": "assistant", "outcome": "ok", **detail})


@pytest.fixture
def people(db):
    admin, _ = _client("gov.admin", superuser=True)
    agent, agent_user = _client("gov.agent", group="Contact centre agent")
    return admin, agent, agent_user


def test_summary_counts_questions_models_people_and_refusals(people):
    admin, _, agent_user = people
    _asked(agent_user, model="none (quick answer)", tools=["find_customer"], people=["C-10001"], ms=40,
           question="find rohan")
    _asked(agent_user, model="qwen2.5:7b", tools=["get_briefing"], people=["C-10001", "C-10002"], ms=900)
    _asked(agent_user, model="qwen2.5:7b", outcome="error",
           error="The AI server api.example.com is outside the company network.")
    got = admin.get("/api/governance/?days=7").json()
    assert got["usage"] | {"per_day": None, "tools": None} == {
        "questions": 3, "model": 1, "quick": 1, "errors": 1, "avg_ms": 470, "slowest_ms": 900, "per_day": None,
        "features": [{"feature": "assistant", "count": 3}], "tools": None,
        "models": [{"model": "qwen2.5:7b", "count": 2}, {"model": "none (quick answer)", "count": 1}]}
    assert sorted(t["tool"] for t in got["usage"]["tools"]) == ["find_customer", "get_briefing"]
    assert len(got["usage"]["per_day"]) == 7
    assert got["exposure"]["customers"] == 2 and got["exposure"]["top"][0] == {"person": "C-10001", "count": 2}
    assert got["exposure"]["blocked"] == 1
    assert got["users"][0]["user"] == "gov.agent" and got["users"][0]["questions"] == 3
    assert got["policy"]


def test_thumbs_down_shows_up_with_its_question_and_only_the_asker_rates(people):
    admin, agent, agent_user = people
    event = _asked(agent_user, model="qwen2.5:7b", question="why is trust low")
    assert agent.post("/api/assistant/feedback/", {"event": event.id, "rating": "up"}, format="json").status_code == 200
    got = agent.post("/api/assistant/feedback/", {"event": event.id, "rating": "down", "note": "wrong band"},
                     format="json")
    assert got.status_code == 200  # rating again: the newest counts
    assert admin.post("/api/assistant/feedback/", {"event": event.id, "rating": "up"},
                      format="json").status_code == 404  # not their answer
    assert agent.post("/api/assistant/feedback/", {"event": event.id, "rating": "meh"},
                      format="json").status_code == 400
    quality = admin.get("/api/governance/").json()["quality"]
    assert (quality["up"], quality["down"]) == (0, 1)
    assert quality["latest_down"][0] | {"at": None} == {"event": event.id, "note": "wrong band", "at": None,
                                                         "question": "why is trust low", "user": "gov.agent"}
    row = admin.get("/api/governance/log/").json()["results"][0]
    assert row["rating"] == "down" and row["question"] == "why is trust low"


def test_log_filters_pages_and_exports(people):
    admin, _, agent_user = people
    _asked(agent_user, question="find rohan", people=["C-10001"])
    _asked(agent_user, question="bad one", outcome="error", error="boom")
    assert admin.get("/api/governance/log/?outcome=error").json()["total"] == 1
    assert admin.get("/api/governance/log/?user=nobody").json()["total"] == 0
    csv_text = admin.get("/api/governance/log/?export=csv").content.decode()
    assert csv_text.splitlines()[0].startswith("time,user,role,feature") and "find rohan" in csv_text


def test_only_compliance_and_admins_see_it(people):
    _, agent, _ = people
    assert agent.get("/api/governance/").status_code == 403
    assert agent.get("/api/governance/log/").status_code == 403
    compliance, _ = _client("gov.compliance", group="Compliance officer")
    assert compliance.get("/api/governance/").status_code == 200
