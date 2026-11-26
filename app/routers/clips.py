from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, verify_csrf
from app.database import get_db
from app.models import User
from app.schemas import ClipUpdate
from app.services import access, music, paths
from app.services.audit import log_action
from app.services.subtitles import STYLE_NAMES
from app.templating import flash, render
from app.workers.runner import runner

router = APIRouter(dependencies=[Depends(verify_csrf)])


@router.get("/clips")
def clips_page(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return render(request, "clips.html", user, clips=access.list_clips(db, user))


@router.get("/clips/{clip_id}")
def clip_page(clip_id: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    clip = access.get_clip(db, user, clip_id)
    return render(request, "clip_viewer.html", user, clip=clip, breakdown=access.breakdown(clip),
                  styles=STYLE_NAMES, project=clip.project)


@router.get("/api/clips/{clip_id}")
def clip_status(clip_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = access.get_clip(db, user, clip_id)
    return {"id": c.id, "status": c.status, "error": c.error}


def _media(user: User, rel_path: str | None, **kwargs) -> FileResponse:
    f = paths.resolve_user_file(user.id, rel_path)
    if f is None:
        raise HTTPException(404, "File not found")
    return FileResponse(f, **kwargs)  # Starlette serves HTTP Range requests -> seekable <video>


@router.get("/clips/{clip_id}/video")
def clip_video(clip_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = access.get_clip(db, user, clip_id)
    return _media(user, c.file_path, media_type="video/mp4", headers={"Cache-Control": "private, max-age=0, must-revalidate"})


@router.get("/clips/{clip_id}/thumbnail")
def clip_thumb(clip_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = access.get_clip(db, user, clip_id)
    return _media(user, c.thumbnail_path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.get("/clips/{clip_id}/download")
def clip_download(clip_id: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = access.get_clip(db, user, clip_id)
    log_action(db, user.id, "clip_download", "clip", c.id, request)
    name = paths.safe_filename(c.title, f"clip-{c.id}") + ".mp4"
    return _media(user, c.file_path, media_type="video/mp4", filename=name, content_disposition_type="attachment")


@router.post("/clips/{clip_id}/update")
def clip_update(clip_id: int, request: Request, title: str = Form(""), caption: str = Form(""),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = access.get_clip(db, user, clip_id)
    try:
        data = ClipUpdate(title=title.strip(), caption=caption.strip())
    except ValueError:
        flash(request, "Title is required (max 300 characters).", "error")
        return RedirectResponse(f"/clips/{c.id}", status_code=303)
    c.title, c.caption = data.title, data.caption
    db.commit()
    log_action(db, user.id, "clip_update", "clip", c.id, request)
    flash(request, "Saved.", "success")
    return RedirectResponse(f"/clips/{c.id}", status_code=303)


@router.post("/clips/{clip_id}/subtitles")
def clip_regenerate(clip_id: int, request: Request, enabled: str = Form("on"), style: str = Form("classic"),
                    music_track: str = Form(""), user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    c = access.get_clip(db, user, clip_id)
    if c.status == "rendering":
        raise HTTPException(409, "This clip is already rendering.")
    c.has_subtitles = enabled == "on"
    c.subtitle_style = style if style in STYLE_NAMES else "classic"
    c.music_track = music_track if music.resolve_track(music_track) else None
    c.status = "rendering"
    db.commit()
    log_action(db, user.id, "clip_regenerate", "clip", c.id, request)
    runner.submit_rerender(c.id)
    flash(request, "Re-rendering clip...", "info")
    return RedirectResponse(f"/clips/{c.id}", status_code=303)


@router.post("/clips/{clip_id}/delete")
def clip_delete(clip_id: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = access.get_clip(db, user, clip_id)
    project_id = c.project_id
    access.delete_clip(db, user, clip_id)
    log_action(db, user.id, "clip_delete", "clip", clip_id, request)
    flash(request, "Clip deleted.", "success")
    return RedirectResponse(f"/projects/{project_id}", status_code=303)
