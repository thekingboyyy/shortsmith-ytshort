import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.config import settings
from app.selection_eval import Dataset, evaluate, score_moments, temporal_iou

DATASET = Path(__file__).resolve().parents[1] / "evaluation" / "moments.json"


def test_metrics_rank_hits_and_do_not_credit_duplicate_selections():
    good = {"start": 0, "end": 30, "good": True}
    miss = {"start": 60, "end": 90}
    assert temporal_iou(good, {"start": 10, "end": 40}) == .5
    assert score_moments([good, good], [good], 2)["precision_at_k"] == .5
    result = score_moments([miss, good], [good], 2)
    assert result["good_recall"] == 1
    assert result["ndcg_at_k"] == pytest.approx(1 / 1.584962500721156)
    assert score_moments([], [good], 2)["hits_by_rank"] == [0, 0]
    assert score_moments([good], [good], 2)["precision_at_k"] == .5


def test_offline_evaluation_never_calls_provider_even_with_key(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    settings.cache_clear()
    def no_network(*args, **kwargs):
        pytest.fail("Offline evaluation must not call an LLM")
    monkeypatch.setattr(httpx.Client, "post", no_network)
    first = evaluate(DATASET)
    assert first == evaluate(DATASET)
    assert first["llm"]["status"] == "skipped"
    assert len(first["results"]["local"]["sources"]) == 4
    assert all(row["candidate_good_recall"] == 1 for row in first["results"]["local"]["sources"])


def test_llm_failure_is_reported_as_fallback_not_llm_quality(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    settings.cache_clear()
    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(httpx.Client, "post", offline)
    result = evaluate(DATASET, with_llm=True)
    assert result["llm"]["status"] == "fallback_or_mixed"
    assert result["results"]["llm"]["fallback_sources"] == 4
    assert result["results"]["local"]["macro_metrics"] == result["results"]["llm"]["macro_metrics"]


def test_llm_without_key_is_explicitly_skipped():
    result = evaluate(DATASET, with_llm=True)
    assert result["llm"]["reason"] == "No API key configured"
    assert "llm" not in result["results"]


def test_valid_mock_llm_ranking_is_measured_separately(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    settings.cache_clear()
    def respond(*args, **kwargs):
        output = {"moments": [{"id": i, "title": "A selected moment", "reason": "Mock ranking", "score": 90 - i} for i in range(2)]}
        return httpx.Response(200, request=httpx.Request("POST", "https://example.test"), json={"choices": [{"message": {"content": json.dumps(output)}}]})
    monkeypatch.setattr(httpx.Client, "post", respond)
    result = evaluate(DATASET, with_llm=True)
    assert result["llm"]["status"] == "completed"
    assert result["results"]["llm"]["llm_sources"] == 4
    assert result["results"]["llm"]["fallback_sources"] == 0


def test_dataset_rejects_out_of_bounds_and_overlapping_labels():
    raw = json.loads(DATASET.read_text(encoding="utf-8"))
    raw["sources"][0]["labels"][0]["end"] = 121
    with pytest.raises(ValidationError):
        Dataset.model_validate(raw)
