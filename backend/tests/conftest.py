import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("RETENTION_DAYS", "0")
    monkeypatch.setenv("JOB_MAX_RETRIES", "2")
    monkeypatch.setenv("JOB_RETRY_DELAY_SECONDS", "15")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("SESSION_SECURE", "false")
    monkeypatch.setenv("PUBLIC_ORIGIN", "")
    monkeypatch.setenv("OTEL_ENDPOINT", "")
    monkeypatch.setenv("YOUTUBE_ENABLED", "false")
    settings.cache_clear()
    yield
    settings.cache_clear()
