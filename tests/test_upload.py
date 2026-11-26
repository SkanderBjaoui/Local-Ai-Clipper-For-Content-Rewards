"""Creating a project from an uploaded video file (needs the real ffmpeg binary, like the integration tests)."""
import json
import shutil

import pytest

from app.config import get_settings
from app.models import Project
from app.services import paths
from app.services.ffmpeg import probe_media, run_ffmpeg

from conftest import csrf_token, login, make_user

pytestmark = pytest.mark.skipif(shutil.which(get_settings().ffmpeg_path) is None, reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def sample_video(tmp_path_factory):
    out = tmp_path_factory.mktemp("clipsrc") / "sample.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x240:r=15:d=2", "-f", "lavfi", "-i", "sine=f=330:d=2",
                "-c:v", "libx264", "-c:a", "aac", "-shortest", out])
    return out


def _upload(client, name, data, options=None, content_type="video/mp4"):
    tok = csrf_token(client, "/")
    return client.post("/api/projects/upload", headers={"X-CSRF-Token": tok},
                       files={"file": (name, data, content_type)},
                       data={"options": json.dumps(options if options is not None else {"num_clips": 3})})


@pytest.fixture
def alice(client, db):
    make_user(db, "root", "admin")  # first-run setup redirect only applies while no admin exists
    make_user(db, "alice")
    login(client, "alice")


def test_probe_reads_duration_and_video_stream(sample_video):
    duration, has_video = probe_media(sample_video)
    assert 1.5 < duration < 2.5 and has_video


def test_upload_creates_queued_project_with_stored_source(client, db, alice, sample_video):
    r = _upload(client, "../../My Holiday!.MP4", sample_video.read_bytes(), {"num_clips": 3, "title": ""})
    assert r.status_code == 201, r.text
    p = db.get(Project, r.json()["id"])
    assert p.status == "queued" and p.is_upload and p.title == "My Holiday" and 1.5 < p.duration_seconds < 2.5
    assert json.loads(p.options_json)["num_clips"] == 3
    stored = paths.resolve_user_file(p.user_id, p.local_video_path)
    assert stored is not None and stored.name == "source.mp4" and stored.stat().st_size == sample_video.stat().st_size
    assert not list((paths.user_dir(p.user_id) / "_incoming").iterdir())  # temp file cleaned up


def test_upload_rejects_wrong_extension_and_non_video(client, db, alice, sample_video):
    assert _upload(client, "notes.txt", b"hello").status_code == 400
    assert _upload(client, "fake.mp4", b"this is not a video").status_code == 400
    assert db.query(Project).count() == 0


def test_upload_rejects_audio_only_file(client, db, alice, tmp_path):
    wav = tmp_path / "a.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=f=330:d=1", "-c:a", "aac", "-f", "mp4", wav])
    assert _upload(client, "audio.mp4", wav.read_bytes()).status_code == 400


def test_upload_enforces_csrf_and_login(client, db, sample_video):
    make_user(db, "root", "admin")
    anon = client.post("/api/projects/upload", files={"file": ("a.mp4", b"x")}, data={"options": "{}"})
    assert anon.status_code in (401, 403)
    make_user(db, "alice")
    login(client, "alice")
    no_csrf = client.post("/api/projects/upload", files={"file": ("a.mp4", sample_video.read_bytes())},
                          data={"options": "{}"})
    assert no_csrf.status_code == 403


def test_upload_validates_options_size_limit_and_quota(client, db, alice, sample_video, monkeypatch):
    data = sample_video.read_bytes()
    assert _upload(client, "a.mp4", data, {"num_clips": 99}).status_code == 400
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    assert "too large" in _upload(client, "a.mp4", data).json()["detail"]
    monkeypatch.setattr(get_settings(), "max_upload_mb", 100)
    u = db.query(Project).count()
    from app.models import User
    user = db.query(User).filter_by(username="alice").one()
    user.storage_quota_mb = 0
    db.commit()
    assert "quota" in _upload(client, "a.mp4", data).json()["detail"].lower()
    assert db.query(Project).count() == u


def test_upload_respects_max_video_length(client, db, alice, sample_video):
    from app.services import app_settings
    app_settings.set_many(db, {"max_video_minutes": "0"})
    assert "limit" in _upload(client, "a.mp4", sample_video.read_bytes()).json()["detail"]


def test_missing_uploaded_source_fails_cleanly_instead_of_downloading(db, env):
    from app.services import pipeline
    u = make_user(db, "bob")
    p = Project(user_id=u.id, source_url="upload://clip.mp4", status="queued", options_json="{}")
    db.add(p)
    db.commit()
    pipeline.run_project(p.id)
    db.expire_all()
    p = db.get(Project, p.id)
    assert p.status == "failed" and "uploaded video file is missing" in p.error_message
