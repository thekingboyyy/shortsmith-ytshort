import json
import shutil

import pytest

from app.captions import write_ass
from app.media import probe, reframe, run

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg tools are required")


@pytest.mark.parametrize("mode,size", [("face", "640x360"), ("center", "360x640"), ("fit", "640x360"), ("active", "640x360"), ("stacked", "640x360")])
def test_render_produces_vertical_video_with_audio_and_captions(tmp_path, mode, size):
    source = tmp_path / "source.mp4"
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=24", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "2", "-c:v", "libx264", "-c:a", "aac", str(source)])
    ass = tmp_path / "captions.ass"
    write_ass(ass, [{"start": 0, "end": 2, "word": "Caption test"}], 0, 2)
    output = tmp_path / "short.mp4"
    reframe(source, output, 0, 2, mode, ass, lambda _: None)
    info = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(output)]))
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (720, 1280)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - 2) < 0.2
    with pytest.raises(ValueError, match="30 seconds"):
        probe(source, 7200)


def test_cut_export_keeps_audio_and_captions_in_sync(tmp_path):
    from app.rendering import render_clip
    from app.schemas import Options
    source = tmp_path / "source.mp4"
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "5", "-c:v", "libx264", "-c:a", "aac", str(source)])
    words = [{"start": .5, "end": 1.2, "word": "First"}, {"start": 3, "end": 4, "word": "second"}]
    output = tmp_path / "cut.mp4"
    result = render_clip(source, output, words, {"start": 0, "end": 5}, Options(remove_pauses=True, reframe="center"), lambda _: None)
    data = json.loads(run(["ffprobe", "-v", "error", "-show_format", "-of", "json", str(output)]))
    assert len(result["intervals"]) == 2
    assert abs(float(data["format"]["duration"]) - result["duration"]) < .2
    assert result["caption_words"][-1]["end"] <= result["duration"]
