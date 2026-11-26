"""Login, registration, first-run setup, logout, profile."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth.dependencies import client_ip, get_current_user, get_current_user_optional, login_user, verify_csrf
from app.auth.rate_limit import login_limiter
from app.auth.security import hash_password, validate_new_credentials, verify_password
from app.database import get_db
from app.models import User
from app.services import app_settings
from app.services.audit import log_action
from app.templating import flash, render
from app.utils import utcnow

router = APIRouter(dependencies=[Depends(verify_csrf)])


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _find_user(db: Session, ident: str) -> User | None:
    ident = ident.strip().lower()
    return db.scalar(select(User).where(or_(func.lower(User.username) == ident, func.lower(User.email) == ident)))


@router.get("/login")
def login_page(request: Request, user: User | None = Depends(get_current_user_optional)):
    if user:
        return _redirect("/")
    return render(request, "auth/login.html")


@router.post("/login")
def login(request: Request, identifier: str = Form(""), password: str = Form(""), db: Session = Depends(get_db)):
    ip = client_ip(request)
    wait = login_limiter.retry_after(ip)
    if wait:
        return render(request, "auth/login.html", status_code=429, identifier=identifier,
                      error=f"Too many failed attempts. Try again in {wait // 60 + 1} minute(s).")
    user = _find_user(db, identifier)
    ok = verify_password(password, user.password_hash if user else None)  # constant-ish time either way
    if not (user and ok and user.is_active):
        login_limiter.record_failure(ip)
        log_action(db, user.id if user else None, "login_failed", "user", user.id if user else None, request)
        msg = "This account has been deactivated." if (user and ok and not user.is_active) else "Invalid username or password."
        return render(request, "auth/login.html", status_code=401, identifier=identifier, error=msg)
    login_limiter.reset(ip)
    user.last_login_at = utcnow()
    db.commit()
    login_user(request, user)
    log_action(db, user.id, "login", "user", user.id, request)
    return _redirect("/")


@router.post("/logout")
def logout(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    log_action(db, user.id, "logout", "user", user.id, request)
    request.session.clear()
    return _redirect("/login")


@router.get("/register")
def register_page(request: Request, db: Session = Depends(get_db)):
    if not app_settings.get_bool(db, "allow_registration"):
        return render(request, "error.html", status_code=404, code=404, title="Registration closed",
                      message="Registration is disabled. Ask an administrator for an account.")
    return render(request, "auth/register.html")


@router.post("/register")
def register(request: Request, username: str = Form(""), email: str = Form(""), password: str = Form(""),
             confirm: str = Form(""), db: Session = Depends(get_db)):
    if not app_settings.get_bool(db, "allow_registration"):
        return render(request, "error.html", status_code=404, code=404, title="Registration closed",
                      message="Registration is disabled. Ask an administrator for an account.")
    username, email = username.strip(), email.strip().lower()
    err = validate_new_credentials(username, email, password, confirm)
    if not err and db.scalar(select(User).where(or_(func.lower(User.username) == username.lower(), User.email == email))):
        err = "That username or email is already registered."
    if err:
        return render(request, "auth/register.html", status_code=400, error=err, username=username, email=email)
    user = User(username=username, email=email, password_hash=hash_password(password), role="user",
                storage_quota_mb=app_settings.get_int(db, "default_quota_mb"), last_login_at=utcnow())
    db.add(user)
    db.commit()
    login_user(request, user)
    log_action(db, user.id, "register", "user", user.id, request)
    return _redirect("/")


@router.get("/setup")
def setup_page(request: Request, db: Session = Depends(get_db)):
    if db.query(User).filter(User.role == "admin").first():
        return _redirect("/login")
    return render(request, "auth/setup.html")


@router.post("/setup")
def setup(request: Request, username: str = Form(""), email: str = Form(""), password: str = Form(""),
          confirm: str = Form(""), db: Session = Depends(get_db)):
    if db.query(User).filter(User.role == "admin").first():
        return _redirect("/login")
    username, email = username.strip(), email.strip().lower()
    err = validate_new_credentials(username, email, password, confirm)
    if err:
        return render(request, "auth/setup.html", status_code=400, error=err, username=username, email=email)
    user = User(username=username, email=email, password_hash=hash_password(password), role="admin",
                storage_quota_mb=102400, last_login_at=utcnow())
    db.add(user)
    db.commit()
    request.app.state.has_admin = True
    login_user(request, user)
    log_action(db, user.id, "setup_admin", "user", user.id, request)
    flash(request, "Welcome to ClipForge! Your administrator account is ready.", "success")
    return _redirect("/")


@router.get("/profile")
def profile(request: Request, user: User = Depends(get_current_user)):
    return render(request, "profile.html", user)


@router.post("/profile")
def profile_update(request: Request, email: str = Form(""), current_password: str = Form(""),
                   new_password: str = Form(""), confirm: str = Form(""),
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    email = email.strip().lower()
    err = validate_new_credentials(None, email, "x" * 8 if not new_password else new_password,
                                   confirm if new_password else None)
    if not err and email != user.email and db.scalar(select(User).where(User.email == email, User.id != user.id)):
        err = "That email is already in use."
    if not err and new_password and not verify_password(current_password, user.password_hash):
        err = "Current password is incorrect."
    if err:
        return render(request, "profile.html", user, status_code=400, error=err)
    user.email = email
    if new_password:
        user.password_hash = hash_password(new_password)
    db.commit()
    log_action(db, user.id, "profile_update", "user", user.id, request)
    flash(request, "Profile updated.", "success")
    return _redirect("/profile")
