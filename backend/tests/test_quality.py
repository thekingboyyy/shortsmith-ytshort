import pytest
from app.schemas import Options
from app.selection import select_moments
from app.timeline import edit_timeline, sentences
from app.captions import write_ass
from app.speakers import SpeakerTracker


def test_configurable_duration_and_sentences():
    segments = [{"start": n, "end": n + 10, "text": "Why this important idea works."} for n in range(0, 240, 10)]
    clips, _, _ = select_moments(segments, 240, Options(min_duration=90, max_duration=180, duration=120), [])
    assert clips and all(90 <= c["end"] - c["start"] <= 180 for c in clips)
    with pytest.raises(ValueError):
        Options(min_duration=60, max_duration=30)
    with pytest.raises(ValueError):
        Options(duration=181, max_duration=181)
    assert sentences([{"start": 0, "end": 1, "word": "Hello."}, {"start": 2, "end": 3, "word": "Again!"}])[1]["start"] == 2


def test_edit_list_remaps_words_and_removes_filler():
    words = [{"start": 2, "end": 3, "word": "Hello"}, {"start": 3.1, "end": 3.8, "word": "um"}, {"start": 6, "end": 7, "word": "world"}]
    spans, mapped, duration = edit_timeline(words, 0, 10, True)
    assert len(spans) == 2 and duration < 3
    assert [w["word"] for w in mapped] == ["Hello", "world"]
    assert 0 <= mapped[0]["start"] < mapped[-1]["end"] <= duration
    assert sum(b - a for a, b in spans) == pytest.approx(duration)
    spans, _, duration = edit_timeline(words, 0, 10, False)
    assert len(spans) == 1 and duration == pytest.approx(5.2)


def test_word_highlights_are_escaped_and_inside_safe_area(tmp_path):
    path = tmp_path / "captions.ass"
    write_ass(path, [{"start": 0, "end": 1, "word": "{bad}"}, {"start": 1, "end": 2, "word": "word"}], 0, 2, "highlight")
    text = path.read_text(encoding="utf-8")
    assert "{bad}" not in text and "(bad)" in text
    assert text.count("Dialogue:") == 2
    assert "60,130,260" in text and "00E5FF" in text


def test_lip_motion_tracks_speech_and_has_switch_hysteresis():
    tracker = SpeakerTracker()
    a, b = (0.1, 0.1, 0.2, 0.3), (0.6, 0.1, 0.3, 0.4)
    assert tracker.update([(a, 0.01), (b, 0.01)], False, 0) == b
    tracker.update([(a, 0.2), (b, 0.01)], True, 0.2)
    assert tracker.update([(a, 0.01), (b, 0.01)], True, 1.5) == a
    assert tracker.update([(a, 0.01), (b, 0.3)], True, 1.6) == a
