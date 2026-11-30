from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .elevenlabs_client import DEFAULT_ELEVENLABS_MODEL_ID

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JOBN_", env_file=ROOT / ".env", extra="ignore")
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    web_origin: str = "http://127.0.0.1:3000"
    mode: str = "lite"
    ollama_url: str = "http://127.0.0.1:11434"
    extraction_model: str = "qwen3:1.7b"
    max_resume_bytes: int = 10 * 1024 * 1024
    firecrawl_url: str = "https://api.firecrawl.dev/v2"
    firecrawl_api_key: str | None = None
    superteam_url: str = "https://earn.superteam.fun"
    superteam_api_key: str | None = None
    elevenlabs_enabled: bool = False
    elevenlabs_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ELEVENLABS_API_KEY",
            "JOBN_ELEVENLABS_API_KEY",
            "elevenlabs_api_key",
        ),
    )
    elevenlabs_voice_id: str | None = None
    elevenlabs_model_id: str = DEFAULT_ELEVENLABS_MODEL_ID
    data_dir: Path = ROOT / ".local"

    @field_validator("elevenlabs_enabled", mode="before")
    @classmethod
    def _coerce_elevenlabs_enabled(cls, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ("1", "true", "yes", "on"):
                return True
            if normalized in ("", "0", "false", "no", "off"):
                return False
        # Invalid opt-in configuration degrades safely to disabled (transcript-only mode).
        return False

    @field_validator("elevenlabs_api_key", mode="before")
    @classmethod
    def _normalize_elevenlabs_api_key(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value


settings = Settings()
