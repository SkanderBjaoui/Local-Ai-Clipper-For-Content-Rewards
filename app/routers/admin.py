"""Administrator area: users, usage stats, audit log, application settings, music library."""
from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_admin, verify_csrf
from app.auth.security import hash_password, validate_new_credentials
from app.config import get_settings
from app.database import get_db
from app.models import AuditLog, User
from app.schemas import AdminUserEdit
from app.services import app_settings, llm, music, paths, stats
from app.services.audit import log_action
from app.templating import flash, render

router = APIRouter(prefix="/admin", dependencies=[Depends(verify_csrf), Depends(require_admin)])


def _back(url: str = "/admin/users") -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _admin_count(db: Session) -> int:
    return db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))) or 0


@router.get("")
def overview(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return render(request, "admin/dashboard.html", admin, data=stats.admin_stats(db))


# --- users ------------------------------------------------------------------------
@router.get("/users")
def users(request: Request, q: str = "", role: str = "", status: str = "", admin: User = Depends(require_admin),
          db: Session = Depends(get_db)):
    query = select(User).order_by(User.created_at.desc())
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(User.username).like(like), func.lower(User.email).like(like)))
    if role in ("user", "admin"):
        query = query.where(User.role == role)
    if status in ("active", "inactive"):
        query = query.where(User.is_active.is_(status == "active"))
    rows = [{"user": u, "used_mb": round(paths.user_storage_bytes(u.id) / 1048576, 1)} for u in db.scalars(query)]
    return render(request, "admin/users.html", admin, rows=rows, q=q, role=role, status=status)


@router.post("/users/{user_id}/edit")
def edit_user(user_id: int, request: Request, role: str = Form("user"), is_active: str = Form(""),
              storage_quota_mb: int = Form(10240), new_password: str = Form(""),
              admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    try:
        data = AdminUserEdit(role=role, is_active=is_active == "on", storage_quota_mb=storage_quota_mb,
                             new_password=new_password)
    except ValueError:
        flash(request, "Invalid values (quota must be at least 100 MB).", "error")
        return _back()
    if target.id == admin.id and (data.role != "admin" or not data.is_active):
        flash(request, "You cannot demote or deactivate your own account.", "error")
        return _back()
    if target.is_admin and target.is_active and (data.role != "admin" or not data.is_active) and _admin_count(db) <= 1:
        flash(request, "At least one active administrator is required.", "error")
        return _back()
    if data.new_password:
        err = validate_new_credentials(None, None, data.new_password)
        if err:
            flash(request, err, "error")
            return _back()
        target.password_hash = hash_password(data.new_password)
        log_action(db, admin.id, "admin_reset_password", "user", target.id, request)
    changes = []
    if target.role != data.role:
        changes.append(f"role->{data.role}")
    if target.is_active != data.is_active:
        changes.append("activated" if data.is_active else "deactivated")
    if target.storage_quota_mb != data.storage_quota_mb:
        changes.append(f"quota->{data.storage_quota_mb}")
    target.role, target.is_active, target.storage_quota_mb = data.role, data.is_active, data.storage_quota_mb
    db.commit()
    if changes:
        log_action(db, admin.id, "admin_edit_user:" + ",".join(changes), "user", target.id, request)
    flash(request, f"Updated {target.username}.", "success")
    return _back()


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    temp = secrets.token_urlsafe(9)
    target.password_hash = hash_password(temp)
    db.commit()
    log_action(db, admin.id, "admin_reset_password", "user", target.id, request)
    flash(request, f"Temporary password for {target.username}: {temp}  (shown once - share it securely)", "success")
    return _back()


@router.post("/users/{user_id}/delete")
def delete_user(user_id: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    if target.id == admin.id:
        flash(request, "You cannot delete your own account.", "error")
        return _back()
    if target.is_admin and _admin_count(db) <= 1:
        flash(request, "At least one active administrator is required.", "error")
        return _back()
    name, tid = target.username, target.id
    db.delete(target)
    db.commit()
    paths.remove_tree(paths.user_dir(tid))
    log_action(db, admin.id, "admin_delete_user", "user", tid, request)
    flash(request, f"Deleted user {name} and all their data.", "success")
    return _back()


# --- audit log ----------------------------------------------------------------------
@router.get("/audit")
def audit(request: Request, user: str = "", action: str = "", admin: User = Depends(require_admin),
          db: Session = Depends(get_db)):
    q = (select(AuditLog, User.username).outerjoin(User, User.id == AuditLog.user_id)
         .order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(300))
    if user.strip():
        q = q.where(func.lower(User.username).like(f"%{user.strip().lower()}%"))
    if action.strip():
        q = q.where(AuditLog.action.like(f"{action.strip()}%"))
    actions = [a for (a,) in db.execute(select(AuditLog.action).distinct().order_by(AuditLog.action)).all()]
    return render(request, "admin/audit.html", admin, rows=db.execute(q).all(), user_q=user, action=action, actions=actions)


# --- settings & music -----------------------------------------------------------------
@router.get("/settings")
def settings_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return render(request, "admin/settings.html", admin, cfg=app_settings.get_all(db),
                  whisper_models=app_settings.WHISPER_MODELS, ollama_models=llm.list_models(),
                  tracks=music.list_tracks())


@router.post("/settings")
def save_settings(request: Request, whisper_model: str = Form(...), ollama_model: str = Form(...),
                  max_video_minutes: int = Form(...), default_quota_mb: int = Form(...), max_upload_mb: int = Form(25),
                  allow_registration: str = Form(""), music_enabled: str = Form(""),
                  admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if whisper_model not in app_settings.WHISPER_MODELS or not ollama_model.strip() or len(ollama_model) > 100:
        flash(request, "Invalid Whisper or Ollama model.", "error")
        return _back("/admin/settings")
    if not (1 <= max_video_minutes <= 600 and 100 <= default_quota_mb <= 10_000_000 and 1 <= max_upload_mb <= 200):
        flash(request, "A numeric setting is out of range.", "error")
        return _back("/admin/settings")
    app_settings.set_many(db, {
        "whisper_model": whisper_model, "ollama_model": ollama_model.strip(),
        "max_video_minutes": str(max_video_minutes), "default_quota_mb": str(default_quota_mb),
        "max_upload_mb": str(max_upload_mb),
        "allow_registration": "true" if allow_registration == "on" else "false",
        "music_enabled": "true" if music_enabled == "on" else "false",
    })
    log_action(db, admin.id, "admin_settings_update", "settings", None, request)
    flash(request, "Settings saved.", "success")
    return _back("/admin/settings")


@router.post("/music")
async def upload_music(request: Request, file: UploadFile = File(...), admin: User = Depends(require_admin),
                       db: Session = Depends(get_db)):
    ext = ("." + file.filename.rsplit(".", 1)[-1].lower()) if file.filename and "." in file.filename else ""
    if ext not in music.EXTENSIONS:
        flash(request, "Unsupported file type. Use mp3, wav, m4a, ogg, aac or flac.", "error")
        return _back("/admin/settings")
    limit = app_settings.get_int(db, "max_upload_mb") * 1024 * 1024
    name = paths.safe_filename(file.filename.rsplit(".", 1)[0], "track") + ext
    dest = get_settings().music_dir / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with dest.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                break
            out.write(chunk)
    if size > limit:
        dest.unlink(missing_ok=True)
        flash(request, f"File exceeds the {limit // 1048576} MB upload limit.", "error")
        return _back("/admin/settings")
    log_action(db, admin.id, "admin_music_upload", "music", name, request)
    flash(request, f"Added track {name}.", "success")
    return _back("/admin/settings")


@router.post("/music/delete")
def delete_music(request: Request, name: str = Form(...), admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    track = music.resolve_track(name)
    if track is None:
        raise HTTPException(404, "Track not found")
    track.unlink(missing_ok=True)
    log_action(db, admin.id, "admin_music_delete", "music", name, request)
    flash(request, f"Removed {name}.", "success")
    return _back("/admin/settings")
