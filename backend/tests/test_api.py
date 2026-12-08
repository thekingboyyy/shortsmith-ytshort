from fastapi.testclient import TestClient

from app import db, main, storage


client = TestClient(main.app)


def test_invalid_options_rejected_before_queue_access():
    response = client.post("/api/jobs", files={"file": ("video.mp4", b"fake", "video/mp4")}, data={"clip_count": "99"})
    assert response.status_code == 422


def test_unknown_job_is_404():
    assert client.get("/api/jobs/missing").status_code == 404


def test_completed_job_does_not_expose_internal_storage_keys(tmp_path):
    file = tmp_path / "clip.mp4"
    file.write_bytes(b"0123456789")
    storage.put("a/clips/1.mp4", file)
    db.create({"id": "a", "status": "completed", "source_key": "private/source", "transcript": ["private transcript"], "clips": [{"id": "1", "key": "a/clips/1.mp4"}]})
    response = client.get("/api/jobs/a")
    assert response.status_code == 200
    assert "source_key" not in response.json() and "transcript" not in response.json()
    assert "key" not in response.json()["clips"][0]
    response = client.get("/api/jobs/a/clips/1", headers={"Range": "bytes=2-5"})
    assert response.status_code == 206 and response.content == b"2345"
    assert "inline" in response.headers["content-disposition"]
    response = client.get("/api/jobs/a/clips/1?download=true")
    assert "attachment" in response.headers["content-disposition"]


def test_upload_validates_stores_and_enqueues(monkeypatch):
    class FakeRedis:
        def ping(self): return True
    queued = []
    class FakeQueue:
        def __init__(self, *args, **kwargs): pass
        def enqueue(self, *args, **kwargs): queued.append((args, kwargs))
    monkeypatch.setattr(main, "redis", FakeRedis)
    monkeypatch.setattr(main, "Queue", FakeQueue)
    monkeypatch.setattr(main, "probe", lambda *args: {"duration": 90, "width": 1920, "height": 1080})
    response = client.post("/api/jobs", files={"file": ("test.mp4", b"test video", "video/mp4")}, data={"duration": 30})
    assert response.status_code == 202
    job = db.get(response.json()["id"])
    assert queued[0][1]["job_id"] == job["id"]
    assert storage.local_path(job["source_key"]).read_bytes() == b"test video"
    assert job["options"]["duration"] == 30
