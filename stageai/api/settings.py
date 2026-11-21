"""App settings, read from environment variables (or a .env file in the repo root)."""

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_prefix="STAGEAI_", extra="ignore")

    database_url: str = "postgresql+psycopg://stageai:stageai@127.0.0.1:5433/stageai"
    storage_dir: Path = ROOT / "outputs" / "storage"
    comfy_url: str = "http://127.0.0.1:8188"

    jwt_secret: str = ""                 # set in production; a random one is created for local dev
    session_days: int = 7
    cookie_secure: bool = False          # True when served over HTTPS

    max_upload_mb: int = 20
    max_attempts: int = 3


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.jwt_secret:
        # Local dev: keep one random secret on disk so logins survive restarts.
        path = ROOT / "outputs" / ".dev_jwt_secret"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(secrets.token_urlsafe(48))
        s.jwt_secret = path.read_text().strip()
    return s
