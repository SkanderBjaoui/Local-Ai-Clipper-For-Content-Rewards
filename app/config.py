"""Application settings loaded from .env (see .env.example)."""
from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
log = logging.getLogger("clipforge")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    secret_key: str = ""
    database_url: str = f"sqlite:///{(BASE_DIR / 'clipforge.db').as_posix()}"
    storage_dir: Path = Path("storage")
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    whisper_model: str = "small"
    whisper_device: str = "auto"  # auto | cpu | cuda
    ffmpeg_path: str = "ffmpeg"
    max_video_minutes: int = 120
    max_upload_mb: int = 4096
    allow_registration: bool = False
    delete_source_after_processing: bool = False
    session_max_age_hours: int = 24 * 7

    @property
    def storage_path(self) -> Path:
        p = self.storage_dir
        return (p if p.is_absolute() else BASE_DIR / p).resolve()

    @property
    def users_dir(self) -> Path:
        return self.storage_path / "users"

    @property
    def music_dir(self) -> Path:
        return self.storage_path / "music"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.secret_key:
        s.secret_key = secrets.token_hex(32)
        log.warning("SECRET_KEY is empty - using a random key; sessions reset on restart. Run run.ps1 to generate one.")
    # sqlite relative paths: anchor to project dir
    prefix = "sqlite:///"
    if s.database_url.startswith(prefix):
        rel = s.database_url[len(prefix):]
        if rel and rel != ":memory:" and not Path(rel).is_absolute():
            s.database_url = f"{prefix}{(BASE_DIR / rel).as_posix()}"
    return s
