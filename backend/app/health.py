import shutil
import socket
from datetime import datetime, timezone

from redis import Redis
from rq import Queue, Worker

from . import db, storage
from .config import settings
from .workspace import workspace


def check_storage():
    try:
        with workspace("health-") as directory:
            (directory / "write-check").write_bytes(b"ok")
        with db.connection() as connection:
            connection.execute("SELECT 1").fetchone()
        if settings().storage_backend == "azure":
            storage.container().get_container_properties()
        return True
    except Exception:
        return False


def ready_workers(own_host=False):
    client = Redis.from_url(settings().redis_url, socket_connect_timeout=2, socket_timeout=2)
    count = 0
    for worker in Worker.all(connection=client, queue=Queue("video", connection=client)):
        heartbeat = worker.last_heartbeat
        # Idle RQ workers can block on dequeue for almost their entire TTL.
        if heartbeat and (datetime.now(timezone.utc) - heartbeat.replace(tzinfo=timezone.utc)).total_seconds() < worker.worker_ttl:
            if not own_host or worker.hostname == socket.gethostname():
                count += 1
    return count


def worker_ready(own_host=False):
    return ready_workers(own_host) > 0


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "worker":
        raise SystemExit(0 if worker_ready(True) and check_storage() and shutil.which("ffmpeg") else 1)
    import json
    from urllib.request import urlopen
    with urlopen("http://127.0.0.1:8000/api/health", timeout=5) as response:
        result = json.load(response)
    raise SystemExit(0 if result["storage_ready"] and result["ffmpeg"] and result["ffprobe"] and result["queue"] else 1)
