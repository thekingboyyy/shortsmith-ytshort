from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app import health


def test_idle_worker_uses_rq_ttl_and_ignores_stale_heartbeats(monkeypatch):
    now = datetime.now(timezone.utc)
    workers = [SimpleNamespace(last_heartbeat=now - timedelta(seconds=age), worker_ttl=420, hostname=host)
               for age, host in [(300, "this-host"), (500, "this-host"), (30, "other-host")]]
    monkeypatch.setattr(health.Worker, "all", lambda **kwargs: workers)
    monkeypatch.setattr(health.socket, "gethostname", lambda: "this-host")
    assert health.ready_workers() == 2
    assert health.worker_ready(True)
    workers.pop(0)
    assert not health.worker_ready(True)
