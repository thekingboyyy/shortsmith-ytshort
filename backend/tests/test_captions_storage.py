import pytest

from app import db, storage
from app.captions import timestamp, write_ass


def test_captions_are_relative_clamped_and_escaped(tmp_path):
    output = tmp_path / "captions.ass"
    words = [{"start": 9.9, "end": 10.5, "word": r"{\pos(0,0)}Hello"}, {"start": 10.5, "end": 11.2, "word": "world"}, {"start": 40, "end": 41, "word": "outside"}]
    write_ass(output, words, 10, 11)
    content = output.read_text(encoding="utf-8")
    assert "0:00:00.00,0:00:01.00" in content
    assert r"\pos" not in content
    assert "outside" not in content
    assert timestamp(3600.25) == "1:00:00.25"


def test_storage_roundtrip_and_path_traversal(tmp_path):
    source = tmp_path / "video.mp4"
    source.write_bytes(b"video bytes")
    storage.put("job/clips/1.mp4", source)
    target = tmp_path / "restored.mp4"
    storage.fetch("job/clips/1.mp4", target)
    assert target.read_bytes() == source.read_bytes()
    with pytest.raises(ValueError):
        storage.local_path("../../outside.mp4")


def test_persistent_job_updates_preserve_fields():
    db.create({"id": "abc", "status": "queued", "name": "video"})
    db.update("abc", status="processing", progress=25)
    job = db.get("abc")
    assert job["name"] == "video" and job["progress"] == 25
    assert len(db.recent()) == 1
