"""Run with python -m app.cleanup [--dry-run]. Never deletes active jobs."""
import argparse
from datetime import datetime, timedelta, timezone
import json

from . import db, storage
from .config import settings
from .lifecycle import ACTIVE, TERMINAL, now
from .workspace import remove_stale


def cleanup(dry_run=False, at=None):
    at = at or datetime.now(timezone.utc)
    config = settings()
    result = {"expired_jobs": [], "temporary_directories": [], "errors": []}
    for job in db.all_jobs():
        if any((clip.get("youtube") or {}).get("status") == "uploading" for clip in job.get("clips", [])):
            continue
        if job["status"] != "expiring":
            if not config.retention_days or job["status"] not in TERMINAL:
                continue
            timestamp = job.get("finished_at") or job.get("updated_at") or job["created_at"]
            if datetime.fromisoformat(timestamp) > at - timedelta(days=config.retention_days):
                continue
        if dry_run:
            result["expired_jobs"].append(job["id"])
            continue
        claimed = db.update(job["id"], expected={"revision": job.get("revision"), "status": job["status"]},
                            status="expiring", stage="expiring", message="Removing expired media")
        if not claimed:
            continue
        try:
            storage.delete_job(job["id"])
            db.update(job["id"], expected={"status": "expiring"}, status="expired", stage="expired",
                      clips=[], transcript=[], words=[], moments=[], checkpoint_clips=[], checkpoint_ready=False,
                      pending_edit=None, source_key=None, expired_at=now(), message="Media expired under the retention policy")
            result["expired_jobs"].append(job["id"])
        except Exception:
            # Remains expiring: retry idempotent deletion on the next run.
            result["errors"].append(job["id"])
    active_ids = {j["id"] for j in db.all_jobs() if j["status"] in ACTIVE}
    root = config.data_dir.resolve()
    for directory in root.iterdir():
        if directory.is_symlink() or not directory.is_dir() or not directory.name.startswith(("job-", "upload-", "preview-")):
            continue
        if not directory.resolve().is_relative_to(root):
            continue
        if any(directory.name.startswith(f"job-{job_id}-") for job_id in active_ids):
            continue
        if directory.stat().st_mtime > (at - timedelta(days=1)).timestamp():
            continue
        if remove_stale(directory, dry_run):
            result["temporary_directories"].append(directory.name)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    report = cleanup(parser.parse_args().dry_run)
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if report["errors"] else 0)
