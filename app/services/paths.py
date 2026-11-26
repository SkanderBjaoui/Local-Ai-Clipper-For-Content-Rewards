"""Workspace layout and safe path handling: storage/users/{user_id}/{project_id}/..."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from app.config import get_settings


def storage_root() -> Path:
    return get_settings().storage_path


def user_dir(user_id: int) -> Path:
    return get_settings().users_dir / str(int(user_id))


def project_dir(user_id: int, project_id: int, create: bool = True) -> Path:
    p = user_dir(user_id) / str(int(project_id))
    if create:
        p.mkdir(parents=True, exist_ok=True)
    return p


def rel(path: Path) -> str:
    """Path relative to the storage root, posix style (what the DB stores)."""
    return path.resolve().relative_to(storage_root()).as_posix()


def resolve_user_file(user_id: int, rel_path: str | None) -> Path | None:
    """Resolve a DB-stored path, ensuring it lives inside that user's workspace and exists."""
    if not rel_path:
        return None
    p = (storage_root() / rel_path).resolve()
    try:
        p.relative_to(user_dir(user_id).resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


_SAFE = re.compile(r"[^A-Za-z0-9._ -]+")


def safe_filename(name: str, default: str = "file", max_len: int = 80) -> str:
    cleaned = _SAFE.sub("", name).strip(" .")[:max_len].strip(" .")
    return cleaned or default


def dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def user_storage_bytes(user_id: int) -> int:
    return dir_size(user_dir(user_id))


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
