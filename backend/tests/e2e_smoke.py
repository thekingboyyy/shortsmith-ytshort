"""Real upload -> nginx -> API -> Redis -> Whisper -> FFmpeg -> download."""
import json
from pathlib import Path
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

BASE = "http://web:8080"


def request(path, data=None, headers=None):
    with urlopen(Request(BASE + path, data=data, headers=headers or {}), timeout=60) as response:
        return response.read()


def wait_ready():
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            if json.loads(request("/api/health"))["status"] == "ready":
                return
        except (URLError, HTTPError, TimeoutError):
            pass
        time.sleep(2)
    raise AssertionError("Compose services did not become ready")


def fixture():
    # Original, synthetic speech: no copyrighted or personal fixture footage.
    text = """Here is why small experiments are so useful. A big goal can feel impossible,
    but one tiny experiment gives you something you can measure. Start with a question.
    Write down what you expect to happen. Try the simplest version today, and keep notes.
    When it fails, you have learned something without spending weeks on the wrong idea.
    When it works, repeat it and see whether the result stays the same.
    The important lesson is to make progress visible. Share what you learned with a friend,
    then choose the next small step. This turns a difficult project into a series of useful discoveries."""
    Path("speech.txt").write_text(text * 3)
    subprocess.run(["espeak-ng", "-s", "145", "-f", "speech.txt", "-w", "speech.wav"], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=24", "-i", "speech.wav", "-t", "40",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "fixture.mp4"], check=True)
    return Path("fixture.mp4").read_bytes()


def main():
    wait_ready()
    video = fixture()
    boundary = uuid4().hex
    chunks = []
    for key, value in {"clip_count": "1", "duration": "30", "selection": "local", "reframe": "center", "captions": "true"}.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="fixture.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode(), video, f'\r\n--{boundary}--\r\n'.encode()])
    job = json.loads(request("/api/jobs", b"".join(chunks), {"Content-Type": f"multipart/form-data; boundary={boundary}"}))
    print("Uploaded", job["id"], flush=True)
    # Consume SSE through nginx, rather than hiding buffering problems by polling.
    deadline = time.monotonic() + 900
    with urlopen(BASE + "/api/events", timeout=60) as response:
        assert response.headers.get_content_type() == "text/event-stream"
        event = ""
        for raw in response:
            if time.monotonic() > deadline:
                raise AssertionError("Job exceeded the end-to-end deadline")
            line = raw.decode().strip()
            if line.startswith("event: "):
                event = line[7:]
            if not line.startswith("data: ") or event != "jobs":
                continue
            jobs = json.loads(line[6:])
            current = next((item for item in jobs if item["id"] == job["id"]), None)
            if not current:
                continue
            print(current["status"], current["stage"], current["progress"], flush=True)
            assert current["status"] not in {"failed", "canceled", "expired"}, current
            if current["status"] == "completed":
                job = current
                break
        else:
            raise AssertionError("SSE closed before completion")
    assert job["clips"], job
    clip = job["clips"][0]
    Path("export.mp4").write_bytes(request(clip["url"] + "?download=true"))
    metadata = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", "export.mp4"]))
    stream = next(s for s in metadata["streams"] if s["codec_type"] == "video")
    assert (stream["width"], stream["height"], stream["codec_name"]) == (720, 1280, "h264")
    assert any(s["codec_type"] == "audio" for s in metadata["streams"])
    assert 29 <= float(metadata["format"]["duration"]) <= 61
    print("PASS: real Compose upload, SSE completion, and playable captioned export")


if __name__ == "__main__":
    main()
