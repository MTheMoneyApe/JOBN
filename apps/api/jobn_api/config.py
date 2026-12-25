import os
import sys
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .elevenlabs_client import DEFAULT_ELEVENLABS_MODEL_ID
from .local_ai_runtime import validate_loopback_ollama_url

ROOT = Path(__file__).resolve().parents[3]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def default_data_dir() -> Path:
    if is_frozen():
        if sys.platform == "win32" or os.name == "nt":
            base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        else:
            base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        return base / "JOBN"
    return ROOT / ".local"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="JOBN_",
        env_file=None if is_frozen() else (ROOT / ".env"),
        extra="ignore",
    )

    def __init__(self, **values: Any) -> None:
        if "_env_file" not in values and (
            is_frozen()
            or values.get("mode") == "desktop"
            or os.environ.get("JOBN_MODE") == "desktop"
        ):
            explicit_env_file = os.environ.get("JOBN_ENV_FILE")
            values["_env_file"] = Path(explicit_env_file) if explicit_env_file else None
        super().__init__(**values)

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    web_origin: str = "http://127.0.0.1:3000"
    mode: str = "lite"
    desktop_token: SecretStr | None = None
    ollama_url: str = "http://127.0.0.1:11434"
    extraction_model: str = "qwen3:1.7b"
    matching_requirement_ai_enabled: bool = False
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
    vonage_enabled: bool = False
    vonage_application_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "VONAGE_APPLICATION_ID",
            "JOBN_VONAGE_APPLICATION_ID",
            "vonage_application_id",
        ),
    )
    vonage_private_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "VONAGE_PRIVATE_KEY",
            "JOBN_VONAGE_PRIVATE_KEY",
            "vonage_private_key",
        ),
    )
    vonage_virtual_number: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "VONAGE_VIRTUAL_NUMBER",
            "JOBN_VONAGE_VIRTUAL_NUMBER",
            "vonage_virtual_number",
        ),
    )
    data_dir: Path = Field(default_factory=default_data_dir)

    @field_validator("ollama_url")
    @classmethod
    def _validate_ollama_url(cls, value: str) -> str:
        return validate_loopback_ollama_url(value)

    @field_validator(
        "matching_requirement_ai_enabled",
        "elevenlabs_enabled",
        "vonage_enabled",
        mode="before",
    )
    @classmethod
    def _coerce_optional_provider_enabled(cls, value: Any) -> bool:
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
        # Invalid opt-in configuration degrades safely to disabled.
        return False

    @field_validator(
        "desktop_token",
        "elevenlabs_api_key",
        "vonage_application_id",
        "vonage_private_key",
        "vonage_virtual_number",
        mode="before",
    )
    @classmethod
    def _normalize_optional_provider_secret(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value


settings = Settings()
