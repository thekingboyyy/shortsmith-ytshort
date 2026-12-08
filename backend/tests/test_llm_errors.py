import logging

import httpx
import pytest

from app.config import settings
from app.llm_errors import failure_reason
from app.metadata import publishing_metadata


@pytest.mark.parametrize("status,code,kind,expected", [
    (429, "credit_balance_exhausted", "insufficient_quota", "credit balance is exhausted"),
    (429, "project_spend_limit_exceeded", "insufficient_quota", "spending or usage limit"),
    (429, "insufficient_quota", "insufficient_quota", "API quota is exhausted"),
    (429, "rate_limit_exceeded", "rate_limit_error", "temporarily rate-limited"),
    (401, "invalid_api_key", "invalid_request_error", "rejected the API key"),
    (403, None, None, "lacks permission"),
    (404, "model_not_found", None, "model was not found"),
    (400, None, None, "rejected the request settings"),
    (503, None, None, "provider was unavailable"),
])
def test_provider_errors_are_actionable_and_never_echo_response_text(status, code, kind, expected):
    response = httpx.Response(status, request=httpx.Request("POST", "https://example.test"), json={"error": {"code": code, "type": kind, "message": "sk-secret-must-not-appear"}})
    with pytest.raises(httpx.HTTPStatusError) as caught:
        response.raise_for_status()
    reason = failure_reason(caught.value)
    assert expected in reason
    assert "sk-secret" not in reason


def test_metadata_preserves_local_result_and_explains_billing_failure(monkeypatch, caplog):
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    settings.cache_clear()
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: httpx.Response(429, request=httpx.Request("POST", "https://example.test"), json={"error": {"code": "credit_balance_exhausted", "message": "sk-secret-must-not-appear"}}))
    with caplog.at_level(logging.WARNING):
        result = publishing_metadata({"start": 0, "end": 30, "title": "Original"}, [{"start": 1, "word": "Hello"}], True)
    assert result["metadata_method"] == "local" and result["title"] == "Original"
    assert "Add API credits" in result["metadata_warning"]
    assert "sk-secret" not in caplog.text


def test_timeout_and_malformed_provider_errors_do_not_leak_details():
    assert "timed out" in failure_reason(httpx.ReadTimeout("secret connection details"))
    response = httpx.Response(401, request=httpx.Request("POST", "https://example.test"), text="not json")
    with pytest.raises(httpx.HTTPStatusError) as caught:
        response.raise_for_status()
    assert "rejected the API key" in failure_reason(caught.value)
    assert "required suggestion format" in failure_reason(ValueError("private transcript"))
