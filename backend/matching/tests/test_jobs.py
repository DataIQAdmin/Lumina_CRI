"""Matching as a background job (matching/jobs.py): one at a time, its result kept for the screen, failures and lost
runs reported instead of hanging. The tests run jobs in the foreground (conftest MATCH_IN_BACKGROUND = False)."""

from datetime import timedelta

from django.utils import timezone

from audit.models import AuditEvent
from matching import jobs, service
from matching.models import MatchJob, MatchRun
from matching.tests.test_match_api import admin, settings_body  # noqa: F401  (admin is a fixture)


def test_run_returns_the_job_and_what_matching_found(admin):
    got = admin.post("/api/match/run/")
    assert got.status_code == 200
    body = got.json()
    assert body["started"] is True and body["job"]["status"] == "done" and body["people"] >= 1
    assert body["job"]["summary"]["people"] == body["people"]
    assert admin.get("/api/match/job/").json()["job"]["id"] == body["job"]["id"]
    assert AuditEvent.objects.filter(action=AuditEvent.SYNC_SOURCE, target="matching").count() == 1


def test_saving_settings_runs_matching_as_a_job(admin):
    admin.post("/api/match/run/")
    saved = admin.put("/api/settings/matching/", settings_body(admin, quality_min=60), format="json").json()
    assert saved["job"]["reason"] == "settings" and saved["job"]["status"] == "done"
    assert saved["summary"]["people"] >= 1
    assert MatchRun.objects.count() == 2


def test_a_second_start_while_running_returns_the_running_job(admin):
    running = MatchJob.objects.create(reason="run", started_by="someone")
    body = admin.post("/api/match/run/")
    assert body.status_code == 202
    assert body.json()["started"] is False and body.json()["job"]["id"] == running.id
    assert MatchRun.objects.count() == 0  # nothing ran twice


def test_a_lost_job_is_marked_failed_and_a_new_one_may_start(admin):
    lost = MatchJob.objects.create(reason="run", started_by="someone")
    MatchJob.objects.filter(id=lost.id).update(started_at=timezone.now() - jobs.STALE_AFTER - timedelta(minutes=1))
    body = admin.post("/api/match/run/").json()
    assert body["started"] is True and body["job"]["status"] == "done"
    lost.refresh_from_db()
    assert lost.status == MatchJob.FAILED and "restarted" in lost.error


def test_a_failing_run_is_reported_not_left_running(admin, monkeypatch):
    def broken(user="", full=False):
        raise RuntimeError("database went away")

    monkeypatch.setattr(service, "run", broken)
    body = admin.post("/api/match/run/").json()
    assert body["job"]["status"] == "failed" and "RuntimeError" in body["job"]["error"]
    assert "database went away" not in body["job"]["error"]  # details stay in the server log
    assert not AuditEvent.objects.filter(action=AuditEvent.SYNC_SOURCE, target="matching").exists()
