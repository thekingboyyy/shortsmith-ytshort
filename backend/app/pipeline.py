from functools import lru_cache
import logging
from pathlib import Path
import time
from uuid import uuid4

from rq import Retry, get_current_job
from redis.exceptions import ConnectionError as RedisConnectionError, TimeoutError as RedisTimeoutError
from azure.core.exceptions import ServiceRequestError, ServiceResponseError

from .lifecycle import Interrupted, checkpoint, elapsed, now
from .workspace import workspace
from .media import control

from . import db, storage
from .rendering import render_clip
from .metadata import publishing_metadata
from .media import run
from .timeline import sentences
from .telemetry import traced
from .config import settings
from .media import audio_energy, extract_audio, probe, reframe
from .schemas import Options
from .selection import select_moments

logger = logging.getLogger(__name__)


@lru_cache(maxsize=2)
def whisper(model="", compute=""):
    from faster_whisper import WhisperModel
    config = settings()
    return WhisperModel(model or config.whisper_model, device=config.whisper_device, compute_type=compute or config.whisper_compute_type)


def decorate(source, target, moment, words, options, job_id, run_id, clip_id, owner_id="local"):
    info = publishing_metadata(moment, words, options.generate_metadata)
    if moment.get("custom_thumbnail") and moment.get("thumbnail_key"):
        return {**info, "thumbnail_key": moment["thumbnail_key"]}
    thumbnail = target.with_suffix(".jpg")
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", str(info["thumbnail_time"]), "-i", str(source), "-frames:v", "1", "-vf", "scale=640:-2", str(thumbnail)])
    key = f"{job_id}/attempts/{run_id}/{clip_id}.jpg"
    storage.put(key, thumbnail, owner_id)
    return {**info, "thumbnail_key": key}


@traced("video.process")
def process(job_id: str, attempt_id: str | None = None):
    job = db.get(job_id)
    if not job:
        return
    # Old queue entries used only job_id. They must not adopt the token of a
    # newer retry. Direct smoke runs with legacy records still work.
    if attempt_id is None and job.get("attempt_id") is not None:
        return
    run_id = str(uuid4())
    job = db.update(job_id, expected={"attempt_id": attempt_id, "status": {"queued", "retrying"}},
                    status="processing", run_id=run_id, started_at=now(), finished_at=None,
                    attempts=job.get("attempts", 0) + 1)
    if not job:
        return
    started = time.monotonic()
    expected = {"attempt_id": attempt_id, "run_id": run_id, "status": "processing"}

    def check():
        checkpoint(job_id, attempt_id, run_id)

    def update(**fields):
        check()
        value = db.update(job_id, expected=expected, **fields)
        if not value:
            check()
            raise Interrupted()
        return value

    token = control.set(check)
    config = settings()

    def report(stage, progress, message):
        update(status="processing", stage=stage, progress=round(progress), message=message)

    try:
        options = Options(**job["options"])
        with workspace(prefix=f"job-{job_id}-") as directory:
            work = Path(directory).resolve()
            source, audio = work / "input.video", work / "audio.wav"
            report("analyzing", 3, "Reading your video")
            storage.fetch(job["source_key"], source)
            metadata = probe(source, config.max_video_seconds)
            if job.get("pending_edit"):
                edit = job["pending_edit"]
                options = Options(**edit["options"])
                words = [{**w, "word": edit["word_edits"].get(str(i), w["word"])} for i, w in enumerate(job["words"])]
                moment = next(c for c in job["clips"] if c["id"] == edit["clip_id"])
                moment = {**moment, "start": edit["start"], "end": edit["end"], "title": edit["title"] or moment["title"]}
                target = work / f"edited.{options.export_format}"
                rendered = render_clip(source, target, words, moment, options, lambda f: report("rendering", 10 + f * 85, "Rendering edited clip"))
                info = decorate(source, target, moment, words, options, job_id, run_id, edit["clip_id"], job.get("owner_id", "local"))
                info.update(title=moment["title"], description=edit["description"])
                if moment.get("custom_thumbnail"):
                    info["thumbnail_key"] = moment["thumbnail_key"]
                key = f"{job_id}/attempts/{run_id}/{edit['clip_id']}.{options.export_format}"
                check()
                storage.put(key, target, job.get("owner_id", "local"))
                clip = {**moment, **rendered, **info, "key": key, "size": target.stat().st_size, "options": options.model_dump(), "word_edits": edit["word_edits"], "youtube": None}
                clips = [clip if c["id"] == edit["clip_id"] else c for c in job["clips"]]
                update(status="completed", stage="completed", progress=100, clips=clips, pending_edit=None,
                       error=None, message="Edited clip is ready", finished_at=now(), processing_seconds=elapsed(started))
                return
            if job.get("checkpoint_ready"):
                words = job["words"]
                moments = job["moments"]
            else:
                extract_audio(source, audio)
                report("transcribing", 10, "Transcribing speech (the first run downloads the Whisper model)")
                iterator, info = whisper(options.whisper_model, options.compute_type).transcribe(str(audio), word_timestamps=True, vad_filter=True)
                segments, words = [], []
                for segment in iterator:
                    segments.append({"start": segment.start, "end": segment.end, "text": segment.text})
                    words.extend({"start": w.start, "end": w.end, "word": w.word} for w in segment.words or [])
                    report("transcribing", 10 + 30 * segment.end / metadata["duration"], "Turning speech into timestamped text")
                if not words:
                    raise ValueError("No speech detected. Try a video with clearer spoken audio.")
                report("selecting", 43, "Finding strong openings and complete moments")
                energy = audio_energy(audio)
                moments, method, warning = select_moments(sentences(words) or segments, metadata["duration"], options, energy)
                update(language=info.language, selection_method=method, warning=warning, transcript=segments, words=words)
                update(checkpoint_ready=True, moments=moments)
            clips = list(job.get("checkpoint_clips", []))
            for index, moment in enumerate(moments):
                if index < len(clips):
                    continue
                target = work / f"clip-{index + 1}.mp4"
                report("rendering", 50 + index / len(moments) * 45, f"Rendering clip {index + 1} of {len(moments)}")
                rendered = render_clip(source, target, words, moment, options,
                                       lambda fraction: report("rendering", 50 + (index + fraction) / len(moments) * 45, f"Rendering clip {index + 1} of {len(moments)}"))
                check()
                key = f"{job_id}/attempts/{run_id}/{index + 1}.mp4"
                storage.put(key, target, job.get("owner_id", "local"))
                info = decorate(source, target, moment, words, options, job_id, run_id, str(index + 1), job.get("owner_id", "local"))
                clips.append({**moment, **info, "id": str(index + 1), "key": key, **rendered, "options": options.model_dump(), "size": target.stat().st_size})
                update(checkpoint_clips=clips)
            update(status="completed", stage="completed", progress=100, message="Your clips are ready", clips=clips, error=None, finished_at=now(), processing_seconds=elapsed(started))
    except Interrupted:
        db.update(job_id, expected={"attempt_id": attempt_id, "run_id": run_id, "status": "canceled"},
                  processing_seconds=elapsed(started))
        return
    except Exception as exc:
        logger.exception("Video job %s failed", job_id)
        try:
            check()
        except Interrupted:
            return
        retries = job.get("automatic_retries", 0)
        # Only connectivity failures are automatically retried. Invalid media,
        # model/configuration failures, and full disks need human intervention.
        transient = isinstance(exc, (ConnectionError, TimeoutError, RedisConnectionError,
                                     RedisTimeoutError, ServiceRequestError, ServiceResponseError))
        if transient and get_current_job() and retries < config.job_max_retries:
            updated = db.update(job_id, expected=expected, status="retrying", stage="retrying",
                                automatic_retries=retries + 1, requeue_count=job.get("requeue_count", 0) + 1,
                                message="Temporary connection failure; retry scheduled", error="Temporary connection failure",
                                processing_seconds=elapsed(started))
            if updated:
                return Retry(max=config.job_max_retries, interval=config.job_retry_delay_seconds * (2 ** retries))
            return
        message = str(exc) if isinstance(exc, ValueError) else "Processing failed. Check the worker logs, storage settings, and available disk space, then retry."
        db.update(job_id, expected=expected, status="failed", stage="failed", message=message[:500],
                  error=message[:500], finished_at=now(), processing_seconds=elapsed(started))
        raise
    finally:
        control.reset(token)
