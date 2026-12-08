import json
from fastapi.testclient import TestClient
import httpx
import pytest

from app import db, main, pipeline
from app.config import settings
from app.metadata import publishing_metadata
from app.schemas import Options

client = TestClient(main.app)


def completed():
    return db.create({"id": "edit", "status": "completed", "source_key": "edit/source", "metadata": {"duration": 90},
                      "options": Options().model_dump(), "words": [{"start": 1, "end": 2, "word": "hello"}],
                      "clips": [{"id": "1", "key": "edit/one", "start": 0, "end": 30, "title": "First"},
                                {"id": "2", "key": "edit/two", "start": 40, "end": 70, "title": "Second"}]})


def test_edit_validation_and_sibling_preservation(monkeypatch):
    completed()
    queued = []
    monkeypatch.setattr(main, "enqueue", lambda job: queued.append(job))
    assert client.post("/api/jobs/edit/clips/1/render", json={"start": 0, "end": 100}).status_code == 422
    assert client.post("/api/jobs/edit/clips/1/render", json={"start": 0, "end": 30, "word_edits": {"50": "bad"}}).status_code == 422
    response = client.post("/api/jobs/edit/clips/1/render", json={"start": 0, "end": 25, "word_edits": {"0": "corrected"}})
    assert response.status_code == 202
    saved = db.get("edit")
    assert len(saved["clips"]) == 2 and saved["clips"][1]["key"] == "edit/two"
    assert saved["pending_edit"]["word_edits"] == {"0": "corrected"}
    assert len(queued) == 1


def test_single_clip_worker_retains_sibling(monkeypatch):
    job = completed()
    job["clips"][0].update(custom_thumbnail=True, thumbnail_key="edit/custom.jpg")
    edit = {"clip_id": "1", "start": 0, "end": 25, "title": "Revised", "description": "Description", "word_edits": {"0": "corrected"}, "options": Options().model_dump()}
    db.update("edit", status="queued", attempt_id="attempt", pending_edit=edit, clips=job["clips"])
    monkeypatch.setattr(pipeline.storage, "fetch", lambda *a: None)
    monkeypatch.setattr(pipeline.storage, "put", lambda *a: None)
    monkeypatch.setattr(pipeline, "probe", lambda *a: {"duration": 90})
    def render(source, target, words, *args):
        assert words[0]["word"] == "corrected"
        target.write_bytes(b"video")
        return {"duration": 25}
    monkeypatch.setattr(pipeline, "render_clip", render)
    monkeypatch.setattr(pipeline, "decorate", lambda *a: {})
    pipeline.process("edit", "attempt")
    result = db.get("edit")
    assert result["status"] == "completed" and result["pending_edit"] is None
    assert result["clips"][1] == job["clips"][1]
    assert result["clips"][0]["title"] == "Revised"
    assert result["clips"][0]["custom_thumbnail"] and result["clips"][0]["thumbnail_key"] == "edit/custom.jpg"


def test_metadata_fallback_and_untrusted_response(monkeypatch):
    moment = {"start": 0, "end": 30, "title": "A useful idea"}
    words = [{"start": 1, "end": 2, "word": "hello"}]
    assert publishing_metadata(moment, words, True)["metadata_method"] == "local"
    monkeypatch.setenv("LLM_API_KEY", "test")
    settings.cache_clear()
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: httpx.Response(200, request=httpx.Request("POST", "https://example.test"), json={"choices": [{"message": {"content": json.dumps({"title": "title", "description": "text", "hashtags": ["#Shorts"], "thumbnail_time": 99999})}}]}))
    result = publishing_metadata(moment, words, True)
    assert result["metadata_method"] == "local" and result["thumbnail_time"] == 15
    assert "metadata_warning" in result


def test_youtube_disabled_and_duplicate_guard(monkeypatch):
    assert client.post("/api/jobs/absent/clips/1/youtube").status_code == 404
    job = completed()
    job["clips"][0]["youtube"] = {"status": "uncertain"}
    db.update("edit", clips=job["clips"])
    monkeypatch.setenv("YOUTUBE_ENABLED", "true")
    settings.cache_clear()
    assert client.post("/api/jobs/edit/clips/1/youtube").status_code == 409


def test_resume_uses_saved_transcript_and_completed_clips(monkeypatch):
    job = completed()
    moments = [{"start": 0, "end": 30, "title": "First"}, {"start": 40, "end": 70, "title": "Second"}]
    db.update("edit", status="queued", attempt_id="resume", checkpoint_ready=True, moments=moments, checkpoint_clips=[job["clips"][0]])
    monkeypatch.setattr(pipeline.storage, "fetch", lambda *a: None)
    monkeypatch.setattr(pipeline.storage, "put", lambda *a: None)
    monkeypatch.setattr(pipeline, "probe", lambda *a: {"duration": 90})
    monkeypatch.setattr(pipeline, "whisper", lambda *a: pytest.fail("Resume must reuse the transcript"))
    rendered = []
    def render(source, target, words, moment, *args):
        rendered.append(moment["title"])
        target.write_bytes(b"video")
        return {"duration": 30}
    monkeypatch.setattr(pipeline, "render_clip", render)
    monkeypatch.setattr(pipeline, "decorate", lambda *a: {})
    pipeline.process("edit", "resume")
    assert rendered == ["Second"]
    assert db.get("edit")["clips"][0] == job["clips"][0]
    assert db.get("edit")["status"] == "completed"
