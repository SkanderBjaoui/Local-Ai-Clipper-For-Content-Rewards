"""Ownership-enforcing data access layer.

Every query for a user's projects/clips goes through here and filters on user_id.
A resource that belongs to someone else is indistinguishable from a missing one (404).
Admin-wide access must be requested explicitly via the `*_admin` helpers used only by /admin routes.
"""
from __future__ import annotations

import json

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Clip, Project, User
from app.services import paths


def _not_found(what: str = "Not found") -> HTTPException:
    return HTTPException(status_code=404, detail=what)


# --- projects ---------------------------------------------------------------
def list_projects(db: Session, user: User, limit: int | None = None) -> list[Project]:
    q = select(Project).where(Project.user_id == user.id).order_by(Project.created_at.desc())
    if limit:
        q = q.limit(limit)
    return list(db.scalars(q))


def get_project(db: Session, user: User, project_id: int) -> Project:
    p = db.scalar(select(Project).where(Project.id == project_id, Project.user_id == user.id))
    if p is None:
        raise _not_found("Project not found")
    return p


def delete_project(db: Session, user: User, project_id: int) -> None:
    p = get_project(db, user, project_id)
    uid, pid = p.user_id, p.id
    db.delete(p)
    db.commit()
    paths.remove_tree(paths.project_dir(uid, pid, create=False))


# --- clips ------------------------------------------------------------------
def list_clips(db: Session, user: User, limit: int | None = None, project_id: int | None = None) -> list[Clip]:
    q = select(Clip).where(Clip.user_id == user.id)
    if project_id is not None:
        q = q.where(Clip.project_id == project_id)
    q = q.order_by(Clip.viral_score.desc(), Clip.created_at.desc())
    if limit:
        q = q.limit(limit)
    return list(db.scalars(q))


def get_clip(db: Session, user: User, clip_id: int) -> Clip:
    c = db.scalar(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
    if c is None:
        raise _not_found("Clip not found")
    return c


def delete_clip(db: Session, user: User, clip_id: int) -> None:
    c = get_clip(db, user, clip_id)
    files = [paths.resolve_user_file(user.id, c.file_path), paths.resolve_user_file(user.id, c.thumbnail_path)]
    db.delete(c)
    db.commit()
    for f in files:
        if f:
            f.unlink(missing_ok=True)


# --- stats ------------------------------------------------------------------
def user_stats(db: Session, user: User) -> dict:
    total_projects = db.scalar(select(func.count(Project.id)).where(Project.user_id == user.id)) or 0
    total_clips, avg = db.execute(
        select(func.count(Clip.id), func.avg(Clip.viral_score)).where(Clip.user_id == user.id, Clip.status == "ready")
    ).one()
    used_mb = paths.user_storage_bytes(user.id) / (1024 * 1024)
    return {
        "projects": total_projects,
        "clips": total_clips or 0,
        "avg_score": round(avg) if avg else 0,
        "storage_used_mb": round(used_mb, 1),
        "storage_quota_mb": user.storage_quota_mb,
        "storage_pct": min(100, round(100 * used_mb / user.storage_quota_mb)) if user.storage_quota_mb else 0,
    }


def project_summary(p: Project) -> dict:
    return {
        "id": p.id, "title": p.display_title, "status": p.status, "progress": p.progress,
        "error": p.error_message,
    }


def breakdown(clip: Clip) -> dict:
    try:
        return json.loads(clip.score_breakdown_json or "{}")
    except ValueError:
        return {}


# --- admin-only (explicit cross-user access) -----------------------------------
def admin_get_project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise _not_found("Project not found")
    return p
