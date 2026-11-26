import re

import pytest
from fastapi.testclient import TestClient

from app import database
from app.auth.rate_limit import login_limiter
from app.auth.security import hash_password
from app.config import get_settings
from app.database import Base
from app.main import create_app
from app.models import Clip, Project, User
from app.services import paths
from app.workers.runner import runner

PASSWORD = "correct-horse-battery"


@pytest.fixture
def env(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_dir", tmp_path / "storage")
    (tmp_path / "storage" / "music").mkdir(parents=True)
    engine = database.init_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(runner, "enabled", False)
    login_limiter.reset()
    yield tmp_path
    engine.dispose()


@pytest.fixture
def db(env):
    with database.SessionLocal() as session:
        yield session


@pytest.fixture
def app(env):
    return create_app(testing=True)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def make_user(db, username, role="user", password=PASSWORD, active=True):
    u = User(username=username, email=f"{username}@example.com", password_hash=hash_password(password),
             role=role, is_active=active, storage_quota_mb=1000)
    db.add(u)
    db.commit()
    return u


def make_project(db, user, title="My project", with_clip=True, status="completed"):
    p = Project(user_id=user.id, title=title, source_url="https://www.youtube.com/watch?v=abcdefghijk",
                status=status, progress=100)
    db.add(p)
    db.commit()
    clip = None
    if with_clip:
        wd = paths.project_dir(user.id, p.id) / "clips"
        wd.mkdir(exist_ok=True)
        video, thumb = wd / "clip_1.mp4", wd / "clip_1.jpg"
        video.write_bytes(b"0123456789" * 100)
        thumb.write_bytes(b"\xff\xd8\xff\xd9")
        clip = Clip(project_id=p.id, user_id=user.id, title=f"{title} clip", status="ready", viral_score=77,
                    file_path=paths.rel(video), thumbnail_path=paths.rel(thumb), duration_seconds=30)
        db.add(clip)
        db.commit()
    return p, clip


def csrf_token(client, path="/login"):
    html = client.get(path).text
    m = re.search(r'name="csrf-token" content="([^"]+)"', html)
    assert m, f"no csrf meta on {path}"
    return m.group(1)


def login(client, username, password=PASSWORD):
    tok = csrf_token(client, "/login")
    r = client.post("/login", data={"identifier": username, "password": password, "csrf_token": tok},
                    follow_redirects=False)
    return r


def post(client, url, data=None, page="/", **kw):
    """POST with a valid CSRF token taken from `page`."""
    tok = csrf_token(client, page)
    return client.post(url, data={**(data or {}), "csrf_token": tok}, follow_redirects=False, **kw)
