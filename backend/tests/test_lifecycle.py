import asyncio
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app import db, main, pipeline, storage
from app.cleanup import cleanup
from app.config import settings
from app.lifecycle import Interrupted, checkpoint, now
from app.schemas import Options
from app.workspace import workspace

client = TestClient(main.app)


def job(status="queued", **fields):
    return db.create({"id": "one", "status": status, "stage": status, "attempt_id": "one",
                      "source_key": "one/source", "options": Options(clip_count=1).model_dump(),
                      "clips": [], **fields})


@pytest.fixture
def queue(monkeypatch):
    items = []
    monkeypatch.setattr(main, "redis", lambda: SimpleNamespace(ping=lambda: True))
    monkeypatch.setattr(main.Job, "fetch", lambda *a, **k: SimpleNamespace(get_status=lambda **kw: "started"))
    monkeypatch.setattr(main, "enqueue", lambda value: items.append(value))
    return items


def test_cancel_queued_is_idempotent_and_worker_skips(queue, monkeypatch):
    job()
    monkeypatch.setattr(pipeline.storage, "fetch", lambda *a: pytest.fail("Canceled job read source"))
    assert client.post("/api/jobs/one/cancel").json()["status"] == "canceled"
    assert client.post("/api/jobs/one/cancel").json()["status"] == "canceled"
    pipeline.process("one", "one")
    assert db.get("one")["status"] == "canceled"
    assert client.post("/api/jobs/one/retry").status_code == 409


def test_cancel_running_blocks_publication(queue):
    job("processing", run_id="run")
    assert client.post("/api/jobs/one/cancel").json()["status"] == "canceling"
    assert db.update("one", expected={"status": "processing"}, status="completed") is None
    with pytest.raises(Interrupted):
        checkpoint("one", "one", "run")
    assert db.get("one")["status"] == "canceled"


def test_retry_uses_new_attempt_and_rejects_duplicates(queue):
    job("failed", run_id="old", error="broken", requeue_count=1)
    response = client.post("/api/jobs/one/retry")
    assert response.status_code == 202
    assert len(queue) == 1
    saved = db.get("one")
    assert saved["attempt_id"] != "one" and saved["queue_id"] == saved["attempt_id"]
    assert saved["requeue_count"] == 2 and saved["error"] is None
    assert "attempt_id" not in response.json()
    assert client.post("/api/jobs/one/retry").status_code == 409
    with pytest.raises(Interrupted):
        checkpoint("one", "one", "old")
    pipeline.process("one", "one")
    assert db.get("one")["status"] == "queued"
    pipeline.process("one")  # A pre-migration queue entry cannot adopt this retry.
    assert db.get("one")["status"] == "queued"


def test_failed_enqueue_can_be_retried_again(queue, monkeypatch):
    job("failed")
    def fail(_):
        raise ConnectionError("secret connection details")
    monkeypatch.setattr(main, "enqueue", fail)
    assert client.post("/api/jobs/one/retry").status_code == 503
    assert db.get("one")["status"] == "failed"
    assert "secret" not in db.get("one")["error"]


def test_queue_reconciliation_cannot_overwrite_newer_state(queue, monkeypatch):
    job("processing")
    def status(**kwargs):
        db.update("one", status="completed")
        return "failed"
    monkeypatch.setattr(main.Job, "fetch", lambda *a, **k: SimpleNamespace(get_status=status))
    assert main.find("one")["status"] == "completed"


def test_transient_retries_are_bounded_and_sanitized(monkeypatch):
    job()
    monkeypatch.setattr(pipeline, "get_current_job", lambda: object())
    def fail(*args):
        raise ConnectionError("secret token")
    monkeypatch.setattr(pipeline.storage, "fetch", fail)
    for count in range(1, settings().job_max_retries + 1):
        retry = pipeline.process("one", "one")
        assert retry.intervals == [settings().job_retry_delay_seconds * 2 ** (count - 1)]
        saved = db.get("one")
        assert saved["status"] == "retrying" and saved["automatic_retries"] == count
        assert "secret" not in saved["error"]
    with pytest.raises(ConnectionError):
        pipeline.process("one", "one")
    saved = db.get("one")
    assert saved["status"] == "failed" and saved["attempts"] == 3
    assert saved["finished_at"] and saved["processing_seconds"] >= 0


def test_invalid_media_is_not_retried(monkeypatch):
    job()
    monkeypatch.setattr(pipeline, "get_current_job", lambda: object())
    def fail(*args):
        raise ValueError("No speech detected")
    monkeypatch.setattr(pipeline.storage, "fetch", fail)
    with pytest.raises(ValueError):
        pipeline.process("one", "one")
    assert db.get("one")["status"] == "failed"


def test_cancel_during_render_cleans_work_and_does_not_publish(monkeypatch):
    job()
    monkeypatch.setattr(pipeline.storage, "fetch", lambda *a: None)
    monkeypatch.setattr(pipeline, "probe", lambda *a: {"duration": 45})
    monkeypatch.setattr(pipeline, "extract_audio", lambda *a: None)
    word = SimpleNamespace(start=0, end=45, word="Hello")
    segment = SimpleNamespace(start=0, end=45, text="Hello", words=[word])
    monkeypatch.setattr(pipeline, "whisper", lambda *a: SimpleNamespace(transcribe=lambda *a, **k: ([segment], SimpleNamespace(language="en"))))
    monkeypatch.setattr(pipeline, "audio_energy", lambda *a: [])
    monkeypatch.setattr(pipeline, "select_moments", lambda *a: ([{"start": 0, "end": 45}], "local", None))
    def render(*args):
        db.update("one", status="canceling")
        args[-1](0.5)
    monkeypatch.setattr(pipeline, "render_clip", render)
    monkeypatch.setattr(pipeline.storage, "put", lambda *a: pytest.fail("Published canceled clip"))
    pipeline.process("one", "one")
    assert db.get("one")["status"] == "canceled"
    assert not list(settings().data_dir.glob("job-*"))


def test_retention_dry_run_boundary_and_active_protection(monkeypatch, tmp_path):
    monkeypatch.setenv("RETENTION_DAYS", "7")
    settings.cache_clear()
    at = datetime.now(timezone.utc)
    old = (at - timedelta(days=7)).isoformat()
    job("failed", finished_at=old, checkpoint_clips=[{"title": "private"}], moments=[{"text": "private"}], checkpoint_ready=True)
    source = tmp_path / "source"
    source.write_bytes(b"source")
    storage.put("one/source", source)
    storage.put("one/attempts/partial.mp4", source)
    db.create({"id": "active", "status": "processing", "finished_at": old})
    db.create({"id": "recent", "status": "completed", "finished_at": now()})
    assert cleanup(True, at)["expired_jobs"] == ["one"]
    assert storage.local_path("one/source").exists()
    assert cleanup(False, at)["expired_jobs"] == ["one"]
    assert not storage.local_path("one").exists()
    assert db.get("one")["status"] == "expired"
    assert db.get("one")["checkpoint_clips"] == [] and db.get("one")["moments"] == []
    assert db.get("one")["checkpoint_ready"] is False
    assert db.get("active")["status"] == "processing"
    assert db.get("recent")["status"] == "completed"
    assert client.post("/api/jobs/one/retry").status_code == 409


def test_retention_disabled_by_default_and_failed_deletion_resumes(monkeypatch):
    job("failed", finished_at="2000-01-01T00:00:00+00:00")
    assert cleanup()["expired_jobs"] == []
    monkeypatch.setenv("RETENTION_DAYS", "1")
    settings.cache_clear()
    def fail(_):
        raise ConnectionError()
    monkeypatch.setattr(storage, "delete_job", fail)
    assert cleanup()["errors"] == ["one"]
    assert db.get("one")["status"] == "expiring"
    monkeypatch.setattr(storage, "delete_job", lambda _: None)
    assert cleanup()["expired_jobs"] == ["one"]


def test_cleanup_skips_live_temp_lease_and_unknown_directories():
    future = datetime.now(timezone.utc) + timedelta(days=2)
    unknown = settings().data_dir / "unrelated"
    unknown.mkdir()
    with workspace("upload-") as path:
        assert cleanup(at=future)["temporary_directories"] == []
        assert path.exists()
    stale = settings().data_dir / "upload-abandoned"
    stale.mkdir()
    (stale / ".lease").write_bytes(b"1")
    assert cleanup(True, future)["temporary_directories"] == [stale.name]
    assert stale.exists()
    assert cleanup(False, future)["temporary_directories"] == [stale.name]
    assert not stale.exists() and unknown.exists()


def test_sse_snapshots_reconnect_and_disconnect(monkeypatch):
    job("completed")
    monkeypatch.setattr(main, "health", lambda: {"status": "ready"})
    class Request:
        disconnected = False
        async def is_disconnected(self):
            return self.disconnected
    async def verify():
        request = Request()
        stream = main.job_events(request)
        first = await anext(stream)
        assert "event: jobs" in first and "id: " in first
        payload = json.loads(first.split("data: ")[1])
        assert payload[0]["status"] == "completed" and "source_key" not in payload[0]
        assert "heartbeat" in await anext(stream)
        db.update("one", message="changed")
        second = await anext(stream)
        assert first != second and "changed" in second
        request.disconnected = True
        with pytest.raises(StopAsyncIteration):
            await anext(stream)
        reconnect = main.job_events(Request())
        assert await anext(reconnect) == second
        await reconnect.aclose()
        response = await main.events(Request())
        assert response.media_type == "text/event-stream"
        assert response.headers["X-Accel-Buffering"] == "no"
    asyncio.run(verify())


def test_media_subprocess_is_reaped_on_cancel(monkeypatch):
    import sys
    from app import media
    children = []
    original = media.subprocess.Popen
    def capture(*args, **kwargs):
        child = original(*args, **kwargs)
        children.append(child)
        return child
    monkeypatch.setattr(media.subprocess, "Popen", capture)
    calls = 0
    def cancel():
        nonlocal calls
        calls += 1
        if calls > 1:
            raise Interrupted()
    token = media.control.set(cancel)
    try:
        with pytest.raises(Interrupted):
            media.run([sys.executable, "-c", "import time; time.sleep(60)"])
    finally:
        media.control.reset(token)
    assert len(children) == 1 and children[0].poll() is not None
