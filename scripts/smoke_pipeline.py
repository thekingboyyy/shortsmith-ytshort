"""Run the real worker pipeline on a supplied video, without Redis.

Set DATA_DIR to a disposable test directory and HF_HOME to a model cache first.
Usage (backend dependencies installed): python scripts/smoke_pipeline.py video.mp4
"""
import json
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import db, storage
from app.config import settings
from app.media import probe
from app.pipeline import process
from app.schemas import Options


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python scripts/smoke_pipeline.py video.mp4")
    source = Path(sys.argv[1]).resolve()
    job_id = str(uuid4())
    key = f"{job_id}/source"
    metadata = probe(source, settings().max_video_seconds)
    storage.put(key, source)
    db.create({"id": job_id, "name": source.name, "source_key": key, "status": "queued", "metadata": metadata,
               "options": Options(clip_count=1, duration=30).model_dump(), "clips": []})
    process(job_id)
    result = db.get(job_id)
    assert result["status"] == "completed" and len(result["clips"]) == 1
    print(json.dumps({"status": result["status"], "language": result["language"], "segments": len(result["transcript"]), "clip": result["clips"][0]}, indent=2))
