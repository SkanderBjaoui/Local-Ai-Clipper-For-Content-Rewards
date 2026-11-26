"""Admin-managed royalty-free music library (storage/music)."""
from __future__ import annotations

from pathlib import Path

from app.config import get_settings

EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac"}


def list_tracks() -> list[str]:
    d = get_settings().music_dir
    if not d.exists():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS)


def resolve_track(name: str | None) -> Path | None:
    """Only bare file names that exist in the library are accepted (no path traversal)."""
    if not name or name not in list_tracks():
        return None
    return get_settings().music_dir / name
