import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import settings


class CapacityError(ValueError):
    pass


@contextmanager
def connection():
    db = sqlite3.connect(settings().data_dir / "jobs.sqlite3", timeout=30)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, created TEXT, payload TEXT)")
        with db:
            yield db
    finally:
        db.close()


def create(job: dict):
    job["created_at"] = datetime.now(timezone.utc).isoformat()
    job.setdefault("updated_at", job["created_at"])
    job.setdefault("revision", 1)
    with connection() as db:
        db.execute("INSERT INTO jobs VALUES (?, ?, ?)", (job["id"], job["created_at"], json.dumps(job)))
    return job


def get(job_id: str):
    with connection() as db:
        row = db.execute("SELECT payload FROM jobs WHERE id=?", (job_id,)).fetchone()
    return json.loads(row[0]) if row else None


def update(job_id: str, *, expected: dict | None = None, **fields):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT payload FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise KeyError(job_id)
        job = json.loads(row[0])
        for key, value in (expected or {}).items():
            matches = job.get(key) in value if isinstance(value, set) else job.get(key) == value
            if not matches:
                return None
        active = {"queued", "processing", "retrying", "canceling", "pausing", "paused"}
        if fields.get("status") == "queued" and job["status"] not in active:
            owner = job.get("owner_id", "local")
            other_jobs = [json.loads(r[0]) for r in db.execute("SELECT payload FROM jobs WHERE id<>?", (job_id,)).fetchall()]
            count = sum(j.get("owner_id", "local") == owner and j["status"] in active for j in other_jobs)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='upload_reservations'").fetchone():
                import time
                count += db.execute("SELECT count(*) FROM upload_reservations WHERE owner=? AND expires>?", (owner, time.time())).fetchone()[0]
            if count >= settings().user_active_jobs:
                raise CapacityError("Active-job quota reached")
        job.update(fields)
        job["updated_at"] = datetime.now(timezone.utc).isoformat()
        job["revision"] = job.get("revision", 0) + 1
        db.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps(job), job_id))
    return job


def recent(owner=None):
    with connection() as db:
        if owner is None:
            rows = db.execute("SELECT payload FROM jobs ORDER BY created DESC LIMIT 50").fetchall()
        else:
            rows = db.execute("SELECT payload FROM jobs WHERE COALESCE(json_extract(payload,'$.owner_id'),'local')=? ORDER BY created DESC LIMIT 50", (owner,)).fetchall()
    return [json.loads(row[0]) for row in rows]


def all_jobs():
    with connection() as db:
        rows = db.execute("SELECT payload FROM jobs ORDER BY created").fetchall()
    return [json.loads(row[0]) for row in rows]
