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
    data_dir: Path = ROOT / ".local"

settings = Settings()
