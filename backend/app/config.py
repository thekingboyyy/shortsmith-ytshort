from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    data_dir: Path = Path("./data")
    redis_url: str = "redis://localhost:6379/0"
    storage_backend: str = "local"
    azure_storage_account_url: str = ""
    azure_storage_container: str = "shortsmith"
    azure_storage_connection_string: str = ""
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4.1-mini"
    whisper_model: str = "base"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    max_upload_mb: int = 2048
    max_video_seconds: int = 7200
    retention_days: int = Field(default=0, ge=0)
    job_max_retries: int = Field(default=2, ge=0, le=10)
    job_retry_delay_seconds: int = Field(default=15, ge=1, le=3600)
    face_landmark_model: str = ""
    youtube_enabled: bool = False
    youtube_client_secrets: str = ""
    auth_enabled: bool = False
    auth_admin_username: str = "admin"
    auth_admin_password: str = ""
    session_secure: bool = False
    session_hours: int = Field(default=12, ge=1, le=168)
    public_origin: str = ""
    upload_rate_per_hour: int = Field(default=20, ge=1)
    user_storage_mb: int = Field(default=10240, ge=1)
    user_active_jobs: int = Field(default=3, ge=1)
    media_threads: int = Field(default=2, ge=1, le=16)
    media_timeout_seconds: int = Field(default=1800, ge=10, le=14400)
    media_memory_mb: int = Field(default=2048, ge=256)
    otel_endpoint: str = ""


@lru_cache
def settings() -> Settings:
    value = Settings()
    value.data_dir.mkdir(parents=True, exist_ok=True)
    return value
