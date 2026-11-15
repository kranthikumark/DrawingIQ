from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DIQ_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/drawingiq.db"
    redis_url: str = "redis://localhost:6379/0"
    # When true, sheet jobs run inside the API process (no Redis/worker needed).
    jobs_inline: bool = True

    storage_backend: Literal["local", "s3"] = "local"
    storage_dir: Path = Path("./data/files")
    s3_endpoint: str | None = None
    s3_bucket: str = "drawingiq"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None

    cors_origins: list[str] = ["http://localhost:3000"]
    # sign-in: every API route except /health and /auth/* needs a session
    auth_required: bool = True
    session_hours: int = 12
    cookie_secure: bool = False          # set true behind HTTPS
    max_upload_mb: int = 200


@lru_cache
def get_settings() -> Settings:
    return Settings()
