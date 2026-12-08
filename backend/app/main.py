import logging
import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import shutil
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import ValidationError
from redis import Redis
from redis.exceptions import RedisError
from rq import Queue
from rq.job import Job
from rq.exceptions import NoSuchJobError
from starlette.background import BackgroundTask

from . import db, storage
from .config import settings
from .media import probe, run
from .schemas import Options, ClipEdit, ClipSelection, EditingOptions
from .lifecycle import ACTIVE, now
from .workspace import workspace
from . import accounts

app = FastAPI(title="Shortsmith", version="1.0.0")
logger = logging.getLogger(__name__)
app.include_router(accounts.router)


@app.exception_handler(db.CapacityError)
async def capacity_error(request, error):
    return JSONResponse({"detail": str(error)}, status_code=429)


def redis():
    return Redis.from_url(settings().redis_url, socket_connect_timeout=3, socket_timeout=5)


def public(job):
    result = {k: v for k, v in job.items() if k not in {"source_key", "transcript", "words", "attempt_id", "run_id", "queue_id", "pending_edit", "checkpoint_clips", "checkpoint_ready", "moments"}}
    result["clips"] = [{**{k: v for k, v in clip.items() if k not in {"key", "thumbnail_key", "word_edits"}}, "url": f"/api/jobs/{job['id']}/clips/{clip['id']}", "thumbnail_url": f"/api/jobs/{job['id']}/clips/{clip['id']}/thumbnail" if clip.get("thumbnail_key") else None} for clip in job.get("clips", [])]
    return result


def find(job_id):
    job = db.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job.get("owner_id", "local") != accounts.actor.get()["id"]:
        raise HTTPException(404, "Job not found")
    if job["status"] in ACTIVE:
        failure = None
        try:
            queued = Job.fetch(job.get("queue_id", job_id), connection=redis(), serializer="rq.serializers.JSONSerializer")
            status = queued.get_status(refresh=True)
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(job.get("updated_at", job["created_at"]))).total_seconds()
            if status in {"failed", "stopped", "canceled"} or (status == "finished" and age > 60):
                failure = "The worker stopped or the job timed out. You can retry this source."
        except NoSuchJobError:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(job.get("queued_at", job["created_at"]))).total_seconds()
            if age > 60:
                failure = "The queue entry is unavailable. You can retry this source."
        except RedisError:
            pass
        if failure:
            canceled = job["status"] == "canceling"
            changed = db.update(job_id, expected={"revision": job.get("revision"), "status": job["status"]},
                                status="canceled" if canceled else "failed", stage="canceled" if canceled else "failed",
                                error=None if canceled else failure, message="Job canceled" if canceled else failure, finished_at=now())
            job = changed or db.get(job_id)
    return job


@app.middleware("http")
async def upload_limit(request: Request, call_next):
    if request.method == "POST" and request.url.path == "/api/jobs":
        length = request.headers.get("content-length")
        if not length or not length.isdigit():
            return JSONResponse({"detail": "Upload requires a Content-Length header."}, status_code=411)
        if int(length) > (settings().max_upload_mb + 1) * 1024 * 1024:
            return JSONResponse({"detail": "Video exceeds the upload size limit."}, status_code=413)
    return await call_next(request)


@app.get("/api/health")
def health():
    queue_ok, workers = False, 0
    from .health import check_storage, ready_workers
    try:
        client = redis()
        queue_ok = client.ping()
        workers = ready_workers()
    except RedisError:
        pass
    config = settings()
    storage_ready = check_storage()
    return {"status": "ready" if queue_ok and workers and shutil.which("ffmpeg") and shutil.which("ffprobe") and storage_ready else "degraded", "queue": queue_ok, "workers": workers,
            "ffmpeg": bool(shutil.which("ffmpeg")), "ffprobe": bool(shutil.which("ffprobe")), "storage_ready": storage_ready, "storage": config.storage_backend, "llm": bool(config.llm_api_key),
            "youtube_enabled": config.youtube_enabled, "max_upload_mb": config.max_upload_mb, "max_video_seconds": config.max_video_seconds}


@app.get("/api/jobs")
def list_jobs():
    return [public(find(job["id"])) for job in db.recent(accounts.actor.get()["id"])]


def event_frame(jobs):
    payload = json.dumps(jobs, separators=(",", ":"))
    revision = hashlib.sha256(payload.encode()).hexdigest()
    return revision, f"id: {revision}\nevent: jobs\ndata: {payload}\n\n"


async def job_events(request):
    # Always send a fresh snapshot, even with Last-Event-ID. Reconnects recover
    # from missed events without depending on an in-memory replay buffer.
    previous = None
    heartbeat = 0.0
    while not await request.is_disconnected():
        if settings().auth_enabled and not accounts.session(request.cookies.get("shortsmith_session")):
            return
        jobs = await asyncio.to_thread(list_jobs)
        revision, frame = event_frame(jobs)
        if revision != previous:
            yield frame
            previous = revision
        if time.monotonic() - heartbeat >= 15:
            value = await asyncio.to_thread(health)
            yield f"event: health\ndata: {json.dumps(value)}\n\n: heartbeat\n\n"
            heartbeat = time.monotonic()
        await asyncio.sleep(1)


@app.get("/api/events")
async def events(request: Request):
    return StreamingResponse(job_events(request), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def enqueue(job):
    Queue("video", connection=redis(), serializer="rq.serializers.JSONSerializer").enqueue(
        "app.pipeline.process", job["id"], job.get("attempt_id"), job_id=job.get("queue_id", job["id"]),
        job_timeout=14400, result_ttl=86400, failure_ttl=604800)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    job = find(job_id)
    if job["status"] in {"canceled", "canceling"}:
        return public(job)
    if job["status"] not in ACTIVE | {"paused"}:
        raise HTTPException(409, "Only queued or running jobs can be canceled")
    status = "canceling" if job["status"] in {"processing", "pausing"} else "canceled"
    changed = db.update(job_id, expected={"attempt_id": job.get("attempt_id"), "status": job["status"]},
                        status=status, stage=status, message="Stopping processing" if status == "canceling" else "Job canceled",
                        finished_at=now() if status == "canceled" else None)
    if not changed:
        raise HTTPException(409, "Job changed; refresh and try again")
    # Queued entries are harmless: the worker checks durable state before work.
    # Running jobs stop cooperatively, allowing FFmpeg and temporary file cleanup.
    return public(changed)


@app.post("/api/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str):
    job = find(job_id)
    if job["status"] != "failed" or not job.get("source_key"):
        raise HTTPException(409, "Only failed jobs with retained sources can be retried")
    try:
        redis().ping()
    except RedisError:
        raise HTTPException(503, "The processing queue is offline")
    attempt_id = str(uuid4())
    changed = db.update(job_id, expected={"revision": job.get("revision"), "status": "failed"},
                        attempt_id=attempt_id, queue_id=attempt_id, run_id=None, status="queued", stage="queued",
                        progress=0, error=None, clips=job.get("clips", []) if job.get("pending_edit") else [], queued_at=now(), started_at=None, finished_at=None,
                        automatic_retries=0, checkpoint_ready=False, checkpoint_clips=[], requeue_count=job.get("requeue_count", 0) + 1, message="Waiting for the video worker")
    if not changed:
        raise HTTPException(409, "Job changed; refresh and try again")
    try:
        enqueue(changed)
    except Exception:
        db.update(job_id, expected={"attempt_id": attempt_id, "status": "queued"}, status="failed", stage="failed",
                  error="Could not enqueue retry", message="Could not enqueue retry", finished_at=now())
        raise HTTPException(503, "Could not queue retry. Please try again.")
    return public(changed)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    return public(find(job_id))


@app.post("/api/jobs", status_code=202)
def upload(file: UploadFile = File(...), clip_count: int = Form(3), duration: int = Form(45), captions: bool = Form(True), reframe: str = Form("face"), selection: str = Form("auto"), min_duration: int = Form(30), max_duration: int = Form(60), remove_pauses: bool = Form(False), caption_style: str = Form("highlight"), whisper_model: str = Form(""), compute_type: str = Form(""), generate_metadata: bool = Form(False)):
    try:
        options = Options(clip_count=clip_count, duration=duration, captions=captions, reframe=reframe, selection=selection, min_duration=min_duration, max_duration=max_duration, remove_pauses=remove_pauses, caption_style=caption_style, whisper_model=whisper_model, compute_type=compute_type, generate_metadata=generate_metadata)
    except ValidationError:
        raise HTTPException(422, "Invalid clip options")
    config = settings()
    if config.storage_backend not in {"local", "azure"}:
        raise HTTPException(503, "Invalid storage configuration")
    try:
        redis().ping()
    except RedisError:
        raise HTTPException(503, "The processing queue is offline. Start Redis and the video worker.")
    job_id = str(uuid4())
    source_key = f"{job_id}/source"
    stored = False
    try:
        with workspace(prefix="upload-") as directory:
            source = Path(directory) / "upload.video"
            size = 0
            with source.open("wb") as target:
                while chunk := file.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > config.max_upload_mb * 1024 * 1024:
                        raise HTTPException(413, f"Maximum upload size is {config.max_upload_mb} MB")
                    target.write(chunk)
            try:
                metadata = probe(source, config.max_video_seconds)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            except FileNotFoundError:
                raise HTTPException(503, "FFmpeg is missing. Start the app using Docker Compose.")
            except Exception:
                raise HTTPException(422, "Unable to read this video. Try a valid MP4, MOV, MKV, or WebM file.")
            try:
                stored = True
                storage.put(source_key, source, accounts.actor.get()["id"])
            except ValueError as exc:
                raise HTTPException(413, str(exc))
            except Exception:
                logger.exception("Upload storage failed")
                raise HTTPException(503, "Storage is unavailable. Check the storage configuration and permissions.")
        job = db.create({"id": job_id, "owner_id": accounts.actor.get()["id"], "name": (file.filename or "Untitled video")[:240], "source_key": source_key, "size": size, "metadata": metadata, "options": options.model_dump(), "status": "queued", "stage": "queued", "progress": 0, "message": "Waiting for the video worker", "clips": [], "attempt_id": job_id, "queue_id": job_id, "queued_at": now(), "attempts": 0, "requeue_count": 0, "automatic_retries": 0})
        try:
            enqueue(job)
        except Exception:
            db.update(job_id, expected={"status": "queued"}, status="failed", stage="failed", error="Could not enqueue video. Start the worker and retry.", finished_at=now())
            raise HTTPException(503, "Could not queue video. Please try again.")
        return public(job)
    except Exception:
        if stored and not db.get(job_id):
            try:
                storage.delete_job(job_id)
            except Exception:
                logger.exception("Could not remove uncommitted upload %s", job_id)
        raise
    finally:
        file.file.close()


@app.get("/api/jobs/{job_id}/clips/{clip_id}")
def get_clip(job_id: str, clip_id: str, download: bool = Query(False)):
    job = find(job_id)
    clip = next((clip for clip in job.get("clips", []) if clip["id"] == clip_id), None)
    if not clip:
        raise HTTPException(404, "Clip not found")
    extension = clip.get("options", {}).get("export_format", "mp4")
    return media_response(clip["key"], f"shortsmith-{job_id[:8]}-{clip_id}.{extension}", download,
                          media_type="video/webm" if extension == "webm" else "video/mp4")


def media_response(key, filename, download=False, media_type="video/mp4"):
    cleanup = None
    if settings().storage_backend == "azure":
        temporary = workspace(prefix="preview-")
        directory = temporary.__enter__()
        path = Path(directory) / "clip.mp4"
        try:
            storage.fetch(key, path)
        except Exception:
            temporary.__exit__(None, None, None)
            raise HTTPException(503, "Clip storage is unavailable")
        cleanup = BackgroundTask(temporary.__exit__, None, None, None)
    else:
        path = storage.local_path(key)
    if not path.exists():
        raise HTTPException(404, "Clip file is missing")
    return FileResponse(path, media_type=media_type, filename=filename, content_disposition_type="attachment" if download else "inline", background=cleanup)


@app.get("/api/jobs/{job_id}/source")
def source_video(job_id: str):
    job = find(job_id)
    if not job.get("source_key"):
        raise HTTPException(410, "Source has expired")
    return media_response(job["source_key"], job.get("name", "source.mp4"))


@app.get("/api/jobs/{job_id}/clips/{clip_id}/thumbnail")
def thumbnail(job_id: str, clip_id: str):
    clip = next((c for c in find(job_id).get("clips", []) if c["id"] == clip_id), None)
    if not clip or not clip.get("thumbnail_key"):
        raise HTTPException(404, "Thumbnail not found")
    return media_response(clip["thumbnail_key"], "thumbnail.jpg", media_type="image/jpeg")


@app.get("/api/jobs/{job_id}/clips/{clip_id}/editor")
def editor(job_id: str, clip_id: str):
    job = find(job_id)
    clip = next((c for c in job.get("clips", []) if c["id"] == clip_id), None)
    if not clip:
        raise HTTPException(404, "Clip not found")
    if not job.get("words"):
        raise HTTPException(409, "This older job needs a new upload to enable word editing")
    return {"words": job["words"], "word_edits": clip.get("word_edits", {}), "options": clip.get("options", job["options"])}


@app.post("/api/jobs/{job_id}/clips/{clip_id}/thumbnail")
def save_thumbnail(job_id: str, clip_id: str, file: UploadFile = File(...)):
    job = find(job_id)
    clip = next((c for c in job.get("clips", []) if c["id"] == clip_id), None)
    if not clip:
        raise HTTPException(404, "Clip not found")
    if job["status"] != "completed":
        raise HTTPException(409, "Wait for rendering to finish before saving a thumbnail")
    try:
        content = file.file.read(2 * 1024 * 1024 + 1)
        if len(content) > 2 * 1024 * 1024 or not content.startswith(b"\xff\xd8\xff"):
            raise HTTPException(422, "Choose a JPEG thumbnail smaller than 2 MB")
        with workspace(prefix="thumbnail-") as directory:
            source, target = Path(directory) / "upload.jpg", Path(directory) / "thumbnail.jpg"
            source.write_bytes(content)
            try:
                data = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(source)], timeout=15))
                stream = data["streams"][0]
                if stream.get("codec_name") != "mjpeg" or max(stream["width"], stream["height"]) > 4096:
                    raise ValueError()
                run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(source), "-frames:v", "1", "-vf", "scale=1280:720", str(target)], timeout=30)
            except Exception:
                raise HTTPException(422, "The thumbnail could not be decoded. Choose a valid JPEG up to 4096 pixels.")
            key = f"{job_id}/thumbnails/{uuid4()}.jpg"
            try:
                storage.put(key, target, job.get("owner_id", "local"))
            except ValueError:
                raise HTTPException(413, "Thumbnail storage quota exceeded. Free storage and retry.")
            except Exception:
                raise HTTPException(503, "Thumbnail storage is unavailable. Please retry.")
            clips = [{**c, "thumbnail_key": key, "custom_thumbnail": True} if c["id"] == clip_id else c for c in job["clips"]]
            changed = db.update(job_id, expected={"revision": job.get("revision"), "status": "completed"}, clips=clips)
            if not changed:
                raise HTTPException(409, "Job changed. Please retry saving the thumbnail.")
        return {"saved": True}
    finally:
        file.file.close()


@app.post("/api/jobs/{job_id}/clips/{clip_id}/metadata")
def clip_metadata(job_id: str, clip_id: str, selection: ClipSelection):
    from .metadata import publishing_metadata
    job = find(job_id)
    clip = next((c for c in job.get("clips", []) if c["id"] == clip_id), None)
    if not clip:
        raise HTTPException(404, "Clip not found")
    if selection.end > job["metadata"]["duration"]:
        raise HTTPException(422, "Selection exceeds source bounds")
    words = [w for w in job.get("words", []) if w["end"] > selection.start and w["start"] < selection.end]
    if not words:
        raise HTTPException(422, "No transcript is available for this selection")
    if not settings().llm_api_key:
        raise HTTPException(503, "Configure LLM_API_KEY, LLM_BASE_URL and LLM_MODEL to generate AI suggestions")
    accounts.rate_limit("metadata:" + accounts.actor.get()["id"], 30, 3600)
    result = publishing_metadata({**clip, **selection.model_dump()}, words, True)
    if result["metadata_method"] != "llm":
        raise HTTPException(502, result.get("metadata_warning", "AI generation failed. Please try again."))
    return result


@app.post("/api/jobs/{job_id}/clips/{clip_id}/render", status_code=202)
def edit_clip(job_id: str, clip_id: str, edit: ClipEdit):
    job = find(job_id)
    if job["status"] != "completed" or not job.get("words") or not job.get("source_key"):
        raise HTTPException(409, "A completed job with retained word timestamps is required")
    clip = next((c for c in job["clips"] if c["id"] == clip_id), None)
    if not clip:
        raise HTTPException(404, "Clip not found")
    if edit.end > job["metadata"]["duration"] or any(i >= len(job["words"]) for i in edit.word_edits):
        raise HTTPException(422, "Edit exceeds source bounds")
    if any((c.get("youtube") or {}).get("status") == "uploading" for c in job["clips"]):
        raise HTTPException(409, "Wait for the YouTube upload before editing")
    options = {**clip.get("options", job["options"]), **edit.model_dump(include=set(EditingOptions.model_fields) | {"reframe", "caption_style", "captions", "remove_pauses"})}
    options["preserve_trim"] = True
    options["generate_metadata"] = False
    attempt = str(uuid4())
    changed = db.update(job_id, expected={"status": "completed", "revision": job.get("revision")},
                        status="queued", stage="queued", progress=0, error=None, queued_at=now(), attempt_id=attempt, queue_id=attempt,
                        automatic_retries=0, pending_edit={**edit.model_dump(), "clip_id": clip_id, "options": options}, message="Waiting to render the edited clip")
    if not changed:
        raise HTTPException(409, "Job changed; reload before editing")
    try:
        enqueue(changed)
    except Exception:
        db.update(job_id, expected={"attempt_id": attempt, "status": "queued"}, status="failed", stage="failed", error="Could not queue edit", finished_at=now())
        raise HTTPException(503, "Could not queue edit; retry from the job screen")
    return public(changed)


@app.post("/api/jobs/{job_id}/clips/{clip_id}/youtube")
def publish_clip(job_id: str, clip_id: str):
    from .youtube import upload_video
    if not settings().youtube_enabled:
        raise HTTPException(404, "YouTube upload is disabled")
    job = find(job_id)
    if job["status"] != "completed":
        raise HTTPException(409, "Only completed clips can be uploaded")
    if any((c.get("youtube") or {}).get("status") == "uploading" for c in job["clips"]):
        raise HTTPException(409, "An upload is already in progress for this job")
    clip = next((c for c in job["clips"] if c["id"] == clip_id), None)
    if not clip:
        raise HTTPException(404, "Clip not found")
    if clip.get("youtube"):
        raise HTTPException(409, "This clip has an upload record. Check YouTube Studio before attempting another upload.")
    clips = [{**c, "youtube": {"status": "uploading"}} if c["id"] == clip_id else c for c in job["clips"]]
    claimed = db.update(job_id, expected={"revision": job["revision"], "status": "completed"}, clips=clips)
    if not claimed:
        raise HTTPException(409, "Job changed; try again")
    try:
        with workspace("upload-youtube-") as directory:
            path = directory / "clip.mp4"
            storage.fetch(clip["key"], path)
            video_id = upload_video(path, clip, job.get("owner_id", "local"))
        record = {"status": "uploaded", "video_id": video_id, "url": f"https://www.youtube.com/watch?v={video_id}"}
    except Exception:
        logger.exception("YouTube upload failed for %s/%s", job_id, clip_id)
        record = {"status": "uncertain", "message": "Upload failed or completion is uncertain. Check YouTube Studio before uploading again."}
    db.update(job_id, clips=[{**c, "youtube": record} if c["id"] == clip_id else c for c in clips])
    if record["status"] != "uploaded":
        raise HTTPException(502, record["message"])
    return record


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    job = find(job_id)
    if job["status"] in ACTIVE or job["status"] in {"paused", "pausing"} or any((c.get("youtube") or {}).get("status") == "uploading" for c in job.get("clips", [])):
        raise HTTPException(409, "Cancel active work before deleting the job")
    claimed = db.update(job_id, expected={"revision": job.get("revision")}, status="expiring", stage="expiring")
    if not claimed:
        raise HTTPException(409, "Job changed; try again")
    storage.delete_job(job_id)
    return public(db.update(job_id, status="expired", stage="expired", source_key=None, clips=[], transcript=[], words=[],
                            moments=[], checkpoint_clips=[], checkpoint_ready=False, pending_edit=None, message="Media deleted", expired_at=now()))


@app.post("/api/jobs/{job_id}/pause")
def pause_job(job_id: str):
    job = find(job_id)
    if job["status"] not in {"queued", "processing", "retrying"}:
        raise HTTPException(409, "Only queued/running jobs can be paused")
    status = "pausing" if job["status"] == "processing" else "paused"
    changed = db.update(job_id, expected={"attempt_id": job.get("attempt_id"), "status": job["status"]},
                        status=status, stage=status, message="Saving progress before pausing" if status == "pausing" else "Job paused")
    if not changed:
        raise HTTPException(409, "Job changed; try again")
    return public(changed)


@app.post("/api/jobs/{job_id}/resume", status_code=202)
def resume_job(job_id: str):
    job = find(job_id)
    if job["status"] != "paused":
        raise HTTPException(409, "Only paused jobs can be resumed")
    attempt = str(uuid4())
    changed = db.update(job_id, expected={"status": "paused", "revision": job["revision"]}, status="queued", stage="queued",
                        attempt_id=attempt, queue_id=attempt, automatic_retries=0, queued_at=now(), message="Resuming from saved transcript and completed clips")
    if not changed:
        raise HTTPException(409, "Job changed; try again")
    try:
        enqueue(changed)
    except Exception:
        db.update(job_id, expected={"attempt_id": attempt, "status": "queued"}, status="paused", stage="paused", message="Queue unavailable; resume again when Redis is ready")
        raise HTTPException(503, "Could not queue resume")
    return public(changed)


@app.get("/api/queue")
def queue_summary():
    jobs = [j for j in db.all_jobs() if j.get("owner_id", "local") == accounts.actor.get()["id"]]
    states = {}
    for job in jobs:
        states[job["status"]] = states.get(job["status"], 0) + 1
    finished = [j for j in jobs if j["status"] in {"completed", "failed"}]
    return {**accounts.usage(accounts.actor.get()["id"]), "states": states, "failure_rate": sum(j["status"] == "failed" for j in finished) / max(1, len(finished)),
            "requeues": sum(j.get("requeue_count", 0) for j in jobs),
            "processing_seconds": sum(j.get("processing_seconds", 0) or 0 for j in jobs),
            "recent_errors": [{"id": j["id"], "reason": j.get("error")} for j in jobs if j["status"] == "failed"][-10:]}


@app.middleware("http")
async def access_control(request: Request, call_next):
    import hmac
    from urllib.parse import urlsplit
    reservation, token = None, None
    try:
        config = settings()
        origin = request.headers.get("origin")
        expected_origin = config.public_origin.rstrip("/") or str(request.base_url).rstrip("/")
        if origin and request.method not in {"GET", "HEAD", "OPTIONS"} and origin != expected_origin:
            raise HTTPException(403, "Cross-origin mutation rejected")
        if config.public_origin and request.url.path != "/api/health" and urlsplit(config.public_origin).netloc != request.headers.get("host"):
            raise HTTPException(400, "Unexpected Host header")
        user = accounts.LOCAL
        if config.auth_enabled:
            accounts.bootstrap()
            if config.public_origin.startswith("https://") and not config.session_secure:
                raise HTTPException(503, "HTTPS deployments require SESSION_SECURE=true")
            user = accounts.session(request.cookies.get("shortsmith_session"))
            public_paths = {"/api/auth/login", "/api/auth/me", "/api/health"}
            if request.url.path not in public_paths:
                if not user:
                    raise HTTPException(401, "Login required")
                if request.method not in {"GET", "HEAD", "OPTIONS"}:
                    if not hmac.compare_digest(request.headers.get("x-csrf-token", ""), user["csrf"]):
                        raise HTTPException(403, "Invalid CSRF token")
                    if user["role"] == "viewer" and request.url.path != "/api/auth/logout":
                        raise HTTPException(403, "Viewer accounts cannot modify media")
        token = accounts.actor.set(user)
        if request.method == "POST" and request.url.path == "/api/jobs":
            reservation = accounts.reserve_upload(user["id"])
        from .telemetry import span
        with span("http.request", method=request.method) as trace:
            response = await call_next(request)
            if trace:
                trace.set_attribute("http.status_code", response.status_code)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response
    except HTTPException as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    finally:
        if reservation:
            accounts.release_upload(reservation)
        if token is not None:
            accounts.actor.reset(token)
