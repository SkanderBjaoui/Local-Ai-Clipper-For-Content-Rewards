"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app import database
from app.config import BASE_DIR, get_settings
from app.models import User
from app.templating import render
from app.workers.runner import runner

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("clipforge")

ERROR_TITLES = {400: "Bad request", 401: "Please sign in", 403: "Access denied", 404: "Page not found",
                422: "Invalid input", 429: "Too many attempts", 500: "Something went wrong"}


def _wants_json(request: Request) -> bool:
    return (request.url.path.startswith("/api/") or "application/json" in request.headers.get("accept", "")
            or request.headers.get("x-requested-with") == "fetch")


def _run_migrations() -> None:
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def create_app(testing: bool = False) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not testing:
            if database.engine is None:
                database.init_engine(settings.database_url)
            _run_migrations()
            for d in (settings.users_dir, settings.music_dir):
                d.mkdir(parents=True, exist_ok=True)
            runner.enabled = True
            n = runner.resume_pending()
            if n:
                log.info("Resumed %d unfinished project(s)", n)
        yield
        runner.shutdown()

    app = FastAPI(title="ClipForge", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.has_admin = False

    # --- middleware (last added runs first) -------------------------------------
    @app.middleware("http")
    async def first_run_setup(request: Request, call_next):
        path = request.url.path
        if not app.state.has_admin and not path.startswith(("/static", "/setup")):
            with database.SessionLocal() as db:
                app.state.has_admin = db.query(User).filter(User.role == "admin").first() is not None
            if not app.state.has_admin:
                return RedirectResponse("/setup", status_code=303)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        h.setdefault("Content-Security-Policy",
                     "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self' 'unsafe-inline'; "
                     "script-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if request.url.path.startswith(("/login", "/register", "/setup", "/admin", "/profile")):
            h.setdefault("Cache-Control", "no-store")
        return response

    app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, session_cookie="clipforge_session",
                       max_age=settings.session_max_age_hours * 3600, same_site="lax", https_only=False)

    # --- errors ---------------------------------------------------------------
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 401 and not _wants_json(request):
            return RedirectResponse("/login", status_code=303)
        if _wants_json(request):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return render(request, "error.html", status_code=exc.status_code, code=exc.status_code,
                      title=ERROR_TITLES.get(exc.status_code, "Error"), message=str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        msg = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors())[:300]
        if _wants_json(request):
            return JSONResponse({"detail": msg}, status_code=422)
        return render(request, "error.html", status_code=422, code=422, title=ERROR_TITLES[422], message=msg)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("Unhandled error on %s", request.url.path)
        if _wants_json(request):
            return JSONResponse({"detail": "Internal server error"}, status_code=500)
        return render(request, "error.html", status_code=500, code=500, title=ERROR_TITLES[500],
                      message="An unexpected error occurred. Check the server log for details.")

    # --- routes ---------------------------------------------------------------
    from app.routers import admin, auth, clips, dashboard, projects
    for r in (auth.router, dashboard.router, projects.router, clips.router, admin.router):
        app.include_router(r)
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    return app
