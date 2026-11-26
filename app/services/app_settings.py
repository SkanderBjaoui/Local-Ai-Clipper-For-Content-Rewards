"""Admin-controlled settings stored in the `settings` table, falling back to .env defaults."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Setting

WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v3"]


def defaults() -> dict[str, str]:
    s = get_settings()
    return {
        "whisper_model": s.whisper_model,
        "ollama_model": s.ollama_model,
        "max_video_minutes": str(s.max_video_minutes),
        "allow_registration": "true" if s.allow_registration else "false",
        "music_enabled": "true",
        "default_quota_mb": "10240",
        "max_upload_mb": "25",
    }


def get_all(db: Session) -> dict[str, str]:
    data = defaults()
    for row in db.query(Setting).all():
        data[row.key] = row.value
    return data


def get(db: Session, key: str) -> str:
    row = db.get(Setting, key)
    return row.value if row else defaults()[key]


def get_bool(db: Session, key: str) -> bool:
    return get(db, key).lower() in ("1", "true", "yes", "on")


def get_int(db: Session, key: str) -> int:
    try:
        return int(get(db, key))
    except ValueError:
        return int(defaults()[key])


def set_many(db: Session, values: dict[str, str]) -> None:
    allowed = defaults().keys()
    for k, v in values.items():
        if k not in allowed:
            continue
        row = db.get(Setting, k)
        if row:
            row.value = v
        else:
            db.add(Setting(key=k, value=v))
    db.commit()
