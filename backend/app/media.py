import json
import math
from pathlib import Path
import subprocess
import time
import os
import signal
import sys
from .config import settings
from contextvars import ContextVar

# Each worker execution installs a cancellation check, including FFmpeg waits.
control = ContextVar("media_control", default=lambda: None)


def limited(args):
    if args[0] not in {"ffmpeg", "ffprobe"}:
        return args
    args = [args[0], "-threads", str(settings().media_threads), *args[1:]]
    if args[0] == "ffmpeg":
        args[1:1] = ["-filter_threads", str(settings().media_threads), "-filter_complex_threads", str(settings().media_threads)]
        args[-1:-1] = ["-threads", str(settings().media_threads)]
        # Restrict network protocols in demuxers for untrusted uploaded media.
        if "-i" in args and "pipe:0" not in args:
            args[1:1] = ["-protocol_whitelist", "file,pipe,crypto,data"]
    else:
        args[1:1] = ["-protocol_whitelist", "file,pipe,crypto,data"]
    if sys.platform == "linux":
        return [sys.executable, str(Path(__file__).with_name("media_exec.py")), *args]
    return args


def stop(process):
    if process.poll() is None:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait()


def run(args: list[str], **kwargs):
    timeout = min(kwargs.pop("timeout", settings().media_timeout_seconds), settings().media_timeout_seconds)
    started = time.monotonic()
    with subprocess.Popen(limited(args), start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kwargs) as process:
        try:
            while True:
                control.get()()
                if time.monotonic() - started > timeout:
                    raise subprocess.TimeoutExpired(args, timeout)
                try:
                    stdout, stderr = process.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
            if process.returncode:
                raise RuntimeError(f"{args[0]} failed: {stderr[-1800:]}")
            return stdout
        finally:
            if process.poll() is None:
                stop(process)
                process.communicate()


def probe(path: Path, max_seconds: int):
    data = json.loads(run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)], timeout=30))
    video = next((s for s in data["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    duration = float(data.get("format", {}).get("duration", 0))
    if not video or not audio:
        raise ValueError("Upload a video with an audio track containing speech.")
    if not math.isfinite(duration) or not 30 <= duration <= max_seconds:
        raise ValueError(f"Video must be between 30 seconds and {max_seconds // 60} minutes long.")
    if max(video.get("width", 0), video.get("height", 0)) > 7680:
        raise ValueError("Video resolution cannot exceed 8K. Please downscale your source first.")
    return {"duration": duration, "width": video["width"], "height": video["height"]}


def extract_audio(source: Path, audio: Path):
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", str(audio)])


def audio_energy(audio: Path):
    import librosa
    import numpy as np
    import soundfile as sf

    values = []
    # Stream one second at a time; a two-hour source never becomes a huge array.
    with sf.SoundFile(audio) as stream:
        for block in stream.blocks(blocksize=stream.samplerate, fill_value=0):
            values.append(float(librosa.feature.rms(y=block.astype(np.float32)).mean()))
    scale = float(np.percentile(values, 95)) if values else 0
    return [min(1.0, v / max(scale, 1e-8)) for v in values]


def reframe(source: Path, target: Path, start: float, end: float, mode: str, ass: Path | None, progress, speech=None, editing=None):
    import cv2
    import numpy as np

    from .speakers import Landmarks, SpeakerTracker, crop
    landmarks, warning = None, None
    tracker = SpeakerTracker()
    if mode == "active":
        try:
            landmarks = Landmarks()
        except Exception:
            warning = "Active-speaker landmarks unavailable; prominent-face framing used."
    stacked_faces = []
    normalized = target.with_suffix(".source.mp4")
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", str(start), "-i", str(source), "-t", str(end - start),
         "-map", "0:v:0", "-map", "0:a:0", "-vf", "scale=w='min(1920,iw)':h='min(1920,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,fps=30,setsar=1",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", str(normalized)])
    capture = cv2.VideoCapture(str(normalized))
    if not capture.isOpened():
        raise ValueError("Unable to decode the selected clip.")
    width, height = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    aspect = getattr(editing, "aspect_ratio", "9:16")
    aw, ah = (int(v) for v in aspect.split(":"))
    out_w, out_h = (720, round(720 * ah / aw / 2) * 2) if aw <= ah else (round(720 * aw / ah / 2) * 2, 720)
    zoom = getattr(editing, "crop_zoom", 1)
    crop_w, crop_h = (int(height * aw / ah / zoom), int(height / zoom)) if width / height >= aw / ah else (int(width / zoom), int(width * ah / aw / zoom))
    center = np.array([width / 2.0, height / 2.0])
    goal = center.copy()
    if mode == "center":
        goal = np.array([crop_w / 2 + (width - crop_w) * getattr(editing, "crop_x", 50) / 100,
                         crop_h / 2 + (height - crop_h) * getattr(editing, "crop_y", 50) / 100])
        center = goal.copy()
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    args = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", "30", "-i", "pipe:0", "-i", str(normalized), "-map", "0:v:0", "-map", "1:a:0"]
    if ass:
        # Controlled basename plus cwd avoids platform-specific filter path escaping.
        args += ["-vf", f"ass={ass.name}"]
    args += ["-c:v", "libx264", "-preset", "fast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(target)]
    render_started = time.monotonic()
    frame_no = 0
    previous_gray = None
    last_face = 0
    try:
        with target.with_suffix(".log").open("w+") as log:
            encoder = subprocess.Popen(limited(args), start_new_session=True, stdin=subprocess.PIPE, stderr=log, stdout=subprocess.DEVNULL, cwd=target.parent)
            try:
                while True:
                    if frame_no % 15 == 0:
                        control.get()()
                        if time.monotonic() - render_started > settings().media_timeout_seconds:
                            raise subprocess.TimeoutExpired(args, settings().media_timeout_seconds)
                    ok, frame = capture.read()
                    if not ok:
                        break
                    if mode == "fit":
                        factor = min(out_w / width, out_h / height)
                        small = cv2.resize(frame, (max(1, round(width * factor)), max(1, round(height * factor))))
                        output = np.zeros((out_h, out_w, 3), dtype=np.uint8)
                        y, x = (out_h - small.shape[0]) // 2, (out_w - small.shape[1]) // 2
                        output[y:y + small.shape[0], x:x + small.shape[1]] = small
                    else:
                        if mode in {"face", "active", "stacked"} and frame_no % 6 == 0:
                            ratio = min(1, 480 / width)
                            gray = cv2.cvtColor(cv2.resize(frame, (round(width * ratio), round(height * ratio))), cv2.COLOR_BGR2GRAY)
                            scene_cut = previous_gray is not None and np.mean(cv2.absdiff(gray, previous_gray)) > 55
                            faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(24, 24))
                            if scene_cut:
                                tracker = SpeakerTracker()
                                stacked_faces = []
                                goal = np.array([width / 2.0, height / 2.0])
                            stacked_faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)[:2]
                            stacked_faces = sorted(stacked_faces, key=lambda f: f[0])
                            if landmarks:
                                try:
                                    t = frame_no / 30
                                    speaking = any(a - 0.1 <= t <= b + 0.1 for a, b in (speech or []))
                                    box = tracker.update(landmarks.detect(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB), t), speaking, t)
                                    if box:
                                        bx, by, bw, bh = box
                                        faces = np.array([[bx * width * ratio, by * height * ratio, bw * width * ratio, bh * height * ratio]])
                                except Exception:
                                    landmarks.close()
                                    landmarks = None
                                    warning = "Active-speaker tracking failed; prominent-face framing used."
                            if len(faces):
                                # Prefer the largest face, with a continuity bias to reduce jumping.
                                face = max(faces, key=lambda f: f[2] * f[3] / (1 + abs((f[0] + f[2] / 2) / ratio - goal[0]) / width))
                                x, y, w, h = face / ratio
                                goal = np.array([x + w / 2, y + h / 2 + crop_h * 0.15])
                                last_face = frame_no
                            elif frame_no - last_face > 60:
                                goal = np.array([width / 2.0, height / 2.0])
                            if scene_cut:
                                center = goal.copy()
                            previous_gray = gray
                        center += (goal - center) * 0.12
                        x = int(np.clip(center[0] - crop_w / 2, 0, width - crop_w))
                        y = int(np.clip(center[1] - crop_h / 2, 0, height - crop_h))
                        output = cv2.resize(frame[y:y + crop_h, x:x + crop_w], (out_w, out_h), interpolation=cv2.INTER_AREA)
                    if mode == "stacked" and len(stacked_faces) == 2:
                        panels = []
                        for fx, fy, fw, fh in stacked_faces:
                            panels.append(crop(frame, ((fx + fw / 2) / ratio, (fy + fh / 2) / ratio), out_w, out_h // 2))
                        output = np.vstack(panels)
                    encoder.stdin.write(output.tobytes())
                    frame_no += 1
                    if frame_no % 90 == 0:
                        progress(min(1, frame_no / (30 * (end - start))))
                encoder.stdin.close()
                deadline = time.monotonic() + 180
                while encoder.poll() is None:
                    control.get()()
                    if time.monotonic() > deadline:
                        raise subprocess.TimeoutExpired(args, 180)
                    time.sleep(0.1)
                if encoder.returncode != 0:
                    log.seek(0)
                    raise RuntimeError(f"Video encoding failed: {log.read()[-1800:]}")
                if frame_no == 0:
                    raise ValueError("The selected clip contained no decodable frames.")
            finally:
                if encoder.poll() is None:
                    stop(encoder)
    finally:
        capture.release()
        normalized.unlink(missing_ok=True)
        if landmarks:
            landmarks.close()
    return warning
