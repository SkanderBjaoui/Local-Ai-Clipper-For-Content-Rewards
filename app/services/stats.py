"""Usage statistics for the admin dashboard."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Clip, Job, Project, User
from app.services import paths
from app.utils import utcnow


def _per_day(db: Session, model, days: int) -> dict:
    since = (utcnow() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = db.execute(select(func.date(model.created_at), func.count()).where(model.created_at >= since)
                      .group_by(func.date(model.created_at))).all()
    counts = {str(d): n for d, n in rows}
    labels = [(since + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
    return {"labels": [l[5:] for l in labels], "values": [counts.get(l, 0) for l in labels]}


def admin_stats(db: Session, days: int = 14) -> dict:
    jobs = dict(db.execute(select(Job.status, func.count()).group_by(Job.status)).all())
    storage = []
    for u in db.scalars(select(User).order_by(User.username)):
        mb = paths.user_storage_bytes(u.id) / (1024 * 1024)
        if mb > 0:
            storage.append({"label": u.username, "value": round(mb, 1)})
    storage.sort(key=lambda r: r["value"], reverse=True)
    return {
        "totals": {
            "users": db.scalar(select(func.count(User.id))) or 0,
            "projects": db.scalar(select(func.count(Project.id))) or 0,
            "clips": db.scalar(select(func.count(Clip.id))) or 0,
            "active_jobs": db.scalar(select(func.count(Project.id)).where(Project.status.in_(
                ["queued", "downloading", "transcribing", "analyzing", "rendering"]))) or 0,
        },
        "projects_per_day": _per_day(db, Project, days),
        "clips_per_day": _per_day(db, Clip, days),
        "jobs_by_status": [{"label": k, "value": v} for k, v in sorted(jobs.items())],
        "storage_per_user": storage[:10],
    }
