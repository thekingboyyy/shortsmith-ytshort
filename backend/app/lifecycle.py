"""Durable job state; RQ is transport, SQLite is the user-visible authority."""
from datetime import datetime, timezone
import time

from . import db

ACTIVE = {"queued", "processing", "retrying", "canceling", "pausing"}
TERMINAL = {"completed", "failed", "canceled"}


def now():
    return datetime.now(timezone.utc).isoformat()


class Interrupted(Exception):
    """The job was canceled or this execution no longer owns it."""


def checkpoint(job_id, attempt_id, run_id):
    job = db.get(job_id)
    if not job or job.get("attempt_id") != attempt_id or job.get("run_id") != run_id:
        raise Interrupted()
    if job["status"] == "pausing":
        db.update(job_id, expected={"attempt_id": attempt_id, "run_id": run_id, "status": "pausing"},
                  status="paused", stage="paused", message="Paused. Completed clips and transcript are saved.")
        raise Interrupted()
    if job["status"] == "canceling":
        db.update(job_id, expected={"attempt_id": attempt_id, "run_id": run_id, "status": "canceling"},
                  status="canceled", stage="canceled", message="Job canceled", finished_at=now())
        raise Interrupted()
    if job["status"] != "processing":
        raise Interrupted()


def elapsed(start):
    return round(time.monotonic() - start, 3)
