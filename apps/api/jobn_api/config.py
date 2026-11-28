from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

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
    data_dir: Path = ROOT / ".local"


settings = Settings()
