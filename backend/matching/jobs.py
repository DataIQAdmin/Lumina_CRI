"""Matching in the background (matching/service.py, run).

A run takes minutes on a large bank: longer than a browser, a proxy or the web server will wait for one request.
start() records a MatchJob and runs matching in a thread of the web process, inside this organization's schema;
the screen asks latest() until the job is done or failed. Only one run at a time per organization: starting while
one runs returns the running one. A job still "running" after STALE_AFTER is taken as lost (the server restarted)
and a new one may start.

Settings MATCH_IN_BACKGROUND = False runs the job before start() returns (the tests do, so their database
transaction sees it).
"""

import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections, connection
from django.utils import timezone

from .models import MatchJob

log = logging.getLogger(__name__)
STALE_AFTER = timedelta(minutes=30)


def latest():
    """The newest job, or None."""
    return MatchJob.objects.first()


def running():
    """The job running now, or None. A job running for longer than STALE_AFTER is marked failed first."""
    job = MatchJob.objects.filter(status=MatchJob.RUNNING).first()
    if job and timezone.now() - job.started_at > STALE_AFTER:
        job.status, job.finished_at = MatchJob.FAILED, timezone.now()
        job.error = "Matching stopped without finishing (the server restarted). Run it again."
        job.save(update_fields=["status", "finished_at", "error"])
        return None
    return job


def start(user, reason, after=None):
    """Start matching unless it already runs. Returns (job, started). after(summary) runs once matching is done,
    in the same schema, e.g. to write the audit event."""
    current = running()
    if current:
        return current, False
    job = MatchJob.objects.create(reason=reason, started_by=user)
    if getattr(settings, "MATCH_IN_BACKGROUND", True):
        tenant = getattr(connection, "tenant", None)
        threading.Thread(target=_work, args=(job.id, user, after, tenant), daemon=True,
                         name=f"matching-{job.id}").start()
    else:
        _run(job.id, user, after)
    job.refresh_from_db()
    return job, True


def _work(job_id, user, after, tenant):
    """The thread: its own database connection, set to the organization's schema, closed at the end."""
    close_old_connections()
    try:
        if tenant is not None:
            connection.set_tenant(tenant)
        _run(job_id, user, after)
    finally:
        connection.close()


def _run(job_id, user, after):
    from . import service

    job = MatchJob.objects.get(id=job_id)
    try:
        summary = service.run(user)
        if after:
            after(summary)
        job.status, job.summary = MatchJob.DONE, summary
    except Exception as exc:  # the screen says it failed; the details go to the server log
        log.exception("Matching job %s failed", job_id)
        job.status, job.error = MatchJob.FAILED, f"Matching failed: {exc.__class__.__name__}. Try again."
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "summary", "error", "finished_at"])


def as_json(job):
    if job is None:
        return None
    return {"id": job.id, "status": job.status, "reason": job.reason, "started_by": job.started_by,
            "started_at": job.started_at, "finished_at": job.finished_at, "summary": job.summary, "error": job.error}
