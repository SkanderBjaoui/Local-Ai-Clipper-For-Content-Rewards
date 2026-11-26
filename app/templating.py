from __future__ import annotations

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.auth.dependencies import get_csrf_token
from app.config import BASE_DIR
from app.services import music
from app.utils import fmt_dt, fmt_duration, from_json

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
templates.env.filters["duration"] = fmt_duration
templates.env.filters["dt"] = fmt_dt
templates.env.filters["from_json"] = from_json


def flash(request: Request, message: str, kind: str = "info") -> None:
    msgs = list(request.session.get("_flash", []))
    msgs.append([kind, message])
    request.session["_flash"] = msgs


def render(request: Request, name: str, user=None, status_code: int = 200, **ctx):
    flashes = request.session.pop("_flash", [])
    context = {"user": user, "csrf_token": get_csrf_token(request), "flashes": flashes,
               "music_tracks": music.list_tracks() if user else [], **ctx}
    return templates.TemplateResponse(request, name, context, status_code=status_code)
