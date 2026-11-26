from __future__ import annotations

import json
import secrets
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, verify_csrf
from app.config import get_settings
from app.database import get_db
from app.models import STAGES, UPLOAD_PREFIX, Project, User
from app.schemas import ProjectCreate, ProjectUpload
from app.services import access, app_settings, downloader, music, paths
from app.services.audit import log_action
from app.services.ffmpeg import FFmpegError, probe_media
from app.templating import flash, render
from app.utils import from_json
from app.workers.runner import runner

router = APIRouter(dependencies=[Depends(verify_csrf)])

UPLOAD_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


def _music_options(db: Session, opts: dict) -> dict:
    if opts["music"] and (not app_settings.get_bool(db, "music_enabled") or music.resolve_track(opts["music_track"]) is None):
        opts["music"], opts["music_track"] = False, None
    return opts


def _check_quota(user: User, extra_bytes: int = 0) -> None:
    used_mb = (paths.user_storage_bytes(user.id) + extra_bytes) / (1024 * 1024)
    if used_mb >= user.storage_quota_mb:
        raise HTTPException(400, f"Storage quota reached ({used_mb:.0f} of {user.storage_quota_mb} MB). Delete old projects first.")


@router.get("/projects")
def projects_page(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return render(request, "projects.html", user, projects=access.list_projects(db, user))


@router.get("/api/projects")
def api_projects(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [access.project_summary(p) for p in access.list_projects(db, user)]


@router.get("/api/projects/{project_id}")
def api_project(project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = access.get_project(db, user, project_id)
    clips_ready = sum(1 for c in p.clips if c.status == "ready")
    return {**access.project_summary(p), "clips_ready": clips_ready, "clips_total": len(p.clips)}


@router.post("/api/projects")
def create_project(payload: ProjectCreate, request: Request, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    try:
        url = downloader.validate_youtube_url(payload.url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _check_quota(user)
    opts = _music_options(db, payload.model_dump(exclude={"url", "title"}))
    project = Project(user_id=user.id, title=payload.title, source_url=url, status="queued", progress=0,
                      options_json=json.dumps(opts))
    db.add(project)
    db.commit()
    log_action(db, user.id, "project_create", "project", project.id, request)
    runner.submit_project(project.id)
    return JSONResponse({"id": project.id, "url": f"/projects/{project.id}"}, status_code=201)


@router.post("/api/projects/upload")
def create_project_from_file(request: Request, file: UploadFile = File(...), options: str = Form("{}"),
                             user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Create a project from a video file chosen on the user's computer instead of a YouTube link."""
    try:
        payload = ProjectUpload.model_validate_json(options)
    except ValueError as exc:
        raise HTTPException(400, "Invalid project options.") from exc
    original = Path(file.filename or "").name
    ext = Path(original).suffix.lower()
    if ext not in UPLOAD_EXTENSIONS:
        raise HTTPException(400, "Unsupported file type. Use one of: " + ", ".join(sorted(UPLOAD_EXTENSIONS)) + ".")
    limit_mb = get_settings().max_upload_mb
    _check_quota(user, file.size or 0)

    incoming = paths.user_dir(user.id) / "_incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    tmp = incoming / f"{secrets.token_hex(8)}{ext}"  # server-chosen name: the client's file name is never used on disk
    try:
        written = 0
        with tmp.open("wb") as out:
            while chunk := file.file.read(1024 * 1024):
                written += len(chunk)
                if written > limit_mb * 1024 * 1024:
                    raise HTTPException(400, f"File is too large (limit {limit_mb} MB).")
                out.write(chunk)
        if paths.user_storage_bytes(user.id) > user.storage_quota_mb * 1024 * 1024:
            raise HTTPException(400, f"This file would exceed your storage quota ({user.storage_quota_mb} MB). Delete old projects first.")
        try:
            duration, has_video = probe_media(tmp)
        except FFmpegError as exc:
            raise HTTPException(400, str(exc)) from exc
        if duration <= 0 or not has_video:
            raise HTTPException(400, "That file does not look like a playable video.")
        max_min = int(app_settings.get_all(db)["max_video_minutes"])
        if duration > max_min * 60:
            raise HTTPException(400, f"Video is {duration / 60:.0f} min long; the limit is {max_min} min.")

        stem = paths.safe_filename(Path(original).stem, "Uploaded video")
        opts = _music_options(db, payload.model_dump(exclude={"title"}))
        project = Project(user_id=user.id, title=payload.title or stem, source_url=f"{UPLOAD_PREFIX}{stem}{ext}",
                          video_title=stem[:500], duration_seconds=duration, status="queued", progress=0,
                          options_json=json.dumps(opts))
        db.add(project)
        db.commit()
        dest = paths.project_dir(user.id, project.id) / f"source{ext}"
        shutil.move(str(tmp), dest)
        project.local_video_path = paths.rel(dest)
        db.commit()
    finally:
        tmp.unlink(missing_ok=True)  # only our own leftover temp file; no-op after a successful move
    log_action(db, user.id, "project_create", "project", project.id, request)
    runner.submit_project(project.id)
    return JSONResponse({"id": project.id, "url": f"/projects/{project.id}"}, status_code=201)


@router.get("/projects/{project_id}")
def project_detail(project_id: int, request: Request, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    p = access.get_project(db, user, project_id)
    done = {j.type for j in p.jobs if j.status == "completed"}
    failed = {j.type for j in p.jobs if j.status == "failed"}
    timeline = []
    for s in STAGES:
        if p.status == "completed" or s in done:
            state = "done"
        elif p.status == s:
            state = "active"
        elif p.status == "failed" and s in failed:
            state = "failed"
        else:
            state = "pending"
        timeline.append({"name": s, "state": state})
    segments = from_json(p.transcript.segments_json, []) if p.transcript else []
    return render(request, "project_detail.html", user, project=p, timeline=timeline,
                  options=from_json(p.options_json, {}), highlights=p.highlights,
                  segments=[{"start": s["start"], "text": s["text"]} for s in segments],
                  clips=access.list_clips(db, user, project_id=p.id), jobs=p.jobs)


@router.post("/projects/{project_id}/retry")
def retry_project(project_id: int, request: Request, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    p = access.get_project(db, user, project_id)
    if p.status != "failed":
        raise HTTPException(400, "Only failed projects can be retried.")
    p.status, p.error_message = "queued", None
    db.commit()
    log_action(db, user.id, "project_retry", "project", p.id, request)
    runner.submit_project(p.id)
    flash(request, "Retrying - finished stages are skipped.", "info")
    return RedirectResponse(f"/projects/{p.id}", status_code=303)


@router.post("/projects/{project_id}/delete")
def delete_project(project_id: int, request: Request, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    access.delete_project(db, user, project_id)
    log_action(db, user.id, "project_delete", "project", project_id, request)
    flash(request, "Project deleted.", "success")
    return RedirectResponse("/projects", status_code=303)
