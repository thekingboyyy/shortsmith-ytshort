import pytest
import httpx

from app.schemas import Options
from app.selection import candidates, overlaps, select_moments


def transcript(duration=180):
    return [{"start": t, "end": t + 5, "text": "Here is why this important idea works, because practice helps you learn."} for t in range(0, duration, 5)]


def test_clips_use_speech_boundaries_and_never_overlap():
    clips, method, _ = select_moments(transcript(), 180, Options(clip_count=3), [0.5] * 180)
    assert len(clips) == 3
    assert method == "local"
    for index, clip in enumerate(clips):
        assert 30 <= clip["end"] - clip["start"] <= 60
        assert 0 <= clip["start"] < clip["end"] <= 180
        assert clip["end"] % 5 == 0
        assert not overlaps(clip, clips[:index])


def test_short_source_returns_fewer_clips_with_explanation():
    clips, _, warning = select_moments(transcript(40), 40, Options(), [])
    assert len(clips) == 1
    assert clips[0]["end"] == 40
    assert "non-overlapping" in warning


def test_silent_source_does_not_create_fake_moments():
    with pytest.raises(ValueError, match="speech"):
        select_moments([], 100, Options(), [])


def test_exactly_thirty_seconds_with_initial_silence():
    clips, _, _ = select_moments([{"start": 0.4, "end": 29.8, "text": "A complete spoken moment."}], 30, Options(), [])
    assert clips[0]["start"] == 0 and clips[0]["end"] == 30


def test_energy_changes_candidate_ranking():
    pool = candidates(transcript(180), 180, Options(duration=30), [0] * 90 + [1] * 90)
    assert pool[0]["start"] >= 90


def test_llm_failure_falls_back(monkeypatch):
    from app.config import settings
    monkeypatch.setenv("LLM_API_KEY", "test-not-a-secret")
    settings.cache_clear()
    def fail(*args, **kwargs):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(httpx.Client, "post", fail)
    clips, method, warning = select_moments(transcript(), 180, Options(), [])
    assert len(clips) == 3 and method == "local"
    assert "unavailable" in warning


def test_llm_cannot_inject_out_of_bounds_timestamps(monkeypatch):
    from app.config import settings
    monkeypatch.setenv("LLM_API_KEY", "test-not-a-secret")
    settings.cache_clear()
    def respond(*args, **kwargs):
        return httpx.Response(200, request=httpx.Request("POST", "https://example.test"), json={"choices": [{"message": {"content": '{"moments":[{"id":9999,"start":-20,"end":999999,"title":"bad","reason":"bad","score":100}]}'}}]})
    monkeypatch.setattr(httpx.Client, "post", respond)
    clips, method, _ = select_moments(transcript(), 180, Options(), [])
    assert method == "local"
    assert all(0 <= c["start"] < c["end"] <= 180 for c in clips)
