import json

from app.models import AuditLog, Project, User
from app.services import app_settings, music

from conftest import csrf_token, login, make_user, post


def _api_post(client, url, payload, page="/"):
    tok = csrf_token(client, page)
    return client.post(url, json=payload, headers={"x-csrf-token": tok, "accept": "application/json"})


def test_create_project_validates_url_and_enqueues(client, db):
    make_user(db, "alice", "admin")
    login(client, "alice")
    bad = _api_post(client, "/api/projects", {"url": "https://evil.example.com/watch?v=abcdefghijk"})
    assert bad.status_code == 400 and "YouTube" in bad.json()["detail"]
    ok = _api_post(client, "/api/projects", {"url": "https://youtu.be/dQw4w9WgXcQ", "num_clips": 3,
                                             "min_len": 20, "max_len": 40})
    assert ok.status_code == 201
    p = db.get(Project, ok.json()["id"])
    assert p.status == "queued" and p.source_url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert json.loads(p.options_json)["num_clips"] == 3
    assert db.query(AuditLog).filter_by(action="project_create").count() == 1


def test_create_project_input_validation(client, db):
    make_user(db, "alice", "admin")
    login(client, "alice")
    url = "https://youtu.be/dQw4w9WgXcQ"
    assert _api_post(client, "/api/projects", {"url": url, "num_clips": 99}).status_code == 422
    assert _api_post(client, "/api/projects", {"url": url, "min_len": 50, "max_len": 20}).status_code == 422
    assert _api_post(client, "/api/projects", {"url": url, "min_len": 5}).status_code == 422


def test_quota_enforced_before_project_creation(client, db):
    from app.services import paths
    u = make_user(db, "alice", "admin")
    u.storage_quota_mb = 100
    db.commit()
    (paths.user_dir(u.id)).mkdir(parents=True, exist_ok=True)
    (paths.user_dir(u.id) / "big.bin").write_bytes(b"0" * (101 * 1024 * 1024))
    login(client, "alice")
    r = _api_post(client, "/api/projects", {"url": "https://youtu.be/dQw4w9WgXcQ"})
    assert r.status_code == 400 and "quota" in r.json()["detail"].lower()


def test_admin_edit_user_and_audit(client, db):
    make_user(db, "root", "admin")
    bob = make_user(db, "bob")
    login(client, "root")
    r = post(client, f"/admin/users/{bob.id}/edit", {"role": "admin", "is_active": "on", "storage_quota_mb": 2048},
             page="/admin/users")
    assert r.status_code == 303
    db.refresh(bob)
    assert bob.role == "admin" and bob.storage_quota_mb == 2048
    assert any(a.action.startswith("admin_edit_user") for a in db.query(AuditLog).all())


def test_admin_cannot_lock_out_last_admin_or_self(client, db):
    root = make_user(db, "root", "admin")
    login(client, "root")
    post(client, f"/admin/users/{root.id}/edit", {"role": "user", "is_active": "on", "storage_quota_mb": 500}, page="/admin/users")
    post(client, f"/admin/users/{root.id}/delete", page="/admin/users")
    db.refresh(root)
    assert root.role == "admin" and root.is_active


def test_admin_deactivate_blocks_login(client, db):
    make_user(db, "root", "admin")
    bob = make_user(db, "bob")
    login(client, "root")
    post(client, f"/admin/users/{bob.id}/edit", {"role": "user", "storage_quota_mb": 500}, page="/admin/users")  # no is_active -> off
    client.cookies.clear()
    assert login(client, "bob").status_code == 401


def test_admin_password_reset(client, db):
    make_user(db, "root", "admin")
    bob = make_user(db, "bob")
    login(client, "root")
    post(client, f"/admin/users/{bob.id}/edit", {"role": "user", "is_active": "on", "storage_quota_mb": 500,
                                                  "new_password": "brand-new-pass1"}, page="/admin/users")
    client.cookies.clear()
    assert login(client, "bob", "brand-new-pass1").status_code == 303


def test_admin_settings_roundtrip_and_validation(client, db):
    make_user(db, "root", "admin")
    login(client, "root")
    good = {"whisper_model": "tiny", "ollama_model": "qwen2.5:7b", "max_video_minutes": 30, "default_quota_mb": 500,
            "max_upload_mb": 10, "allow_registration": "on"}
    assert post(client, "/admin/settings", good, page="/admin/settings").status_code == 303
    assert app_settings.get(db, "whisper_model") == "tiny"
    assert app_settings.get_bool(db, "allow_registration") and not app_settings.get_bool(db, "music_enabled")
    bad = {**good, "whisper_model": "../../evil"}
    post(client, "/admin/settings", bad, page="/admin/settings")
    assert app_settings.get(db, "whisper_model") == "tiny"


def test_admin_pages_render_and_filters(client, db):
    make_user(db, "root", "admin")
    make_user(db, "bob")
    login(client, "root")
    for url in ("/admin", "/admin/users", "/admin/users?q=bo&role=user&status=active", "/admin/audit",
                "/admin/audit?user=root&action=login", "/admin/settings"):
        assert client.get(url).status_code == 200, url
    assert "bob" in client.get("/admin/users?q=bo").text
    assert "root@example.com" not in client.get("/admin/users?q=bo").text


def test_music_upload_validation_and_resolution(client, db, env):
    make_user(db, "root", "admin")
    login(client, "root")
    tok = csrf_token(client, "/admin/settings")
    r = client.post("/admin/music", data={"csrf_token": tok}, files={"file": ("evil.exe", b"x")}, follow_redirects=False)
    assert r.status_code == 303 and music.list_tracks() == []
    r = client.post("/admin/music", data={"csrf_token": tok}, files={"file": ("my song!.mp3", b"ID3data")}, follow_redirects=False)
    assert music.list_tracks() == ["my song.mp3"]
    assert music.resolve_track("my song.mp3") is not None
    assert music.resolve_track("../../etc/passwd") is None


def test_clip_update_and_pages(client, db):
    from conftest import make_project
    make_user(db, "root", "admin")
    u = make_user(db, "alice")
    p, c = make_project(db, u)
    login(client, "alice")
    r = post(client, f"/clips/{c.id}/update", {"title": "New title", "caption": "hello #fyp"}, page=f"/clips/{c.id}")
    assert r.status_code == 303
    page = client.get(f"/clips/{c.id}").text
    assert "New title" in page and "hello #fyp" in page
    assert post(client, f"/clips/{c.id}/delete", page=f"/clips/{c.id}").status_code == 303
    assert client.get(f"/clips/{c.id}").status_code == 404


def test_friendly_error_page(client, db):
    make_user(db, "root", "admin")
    login(client, "root")
    r = client.get("/projects/99999")
    assert r.status_code == 404 and "Back to dashboard" in r.text


def test_profile_password_change(client, db):
    make_user(db, "root", "admin")
    u = make_user(db, "alice")
    login(client, "alice")
    r = post(client, "/profile", {"email": "alice@example.com", "current_password": "wrong-one",
                                  "new_password": "another-pass-9", "confirm": "another-pass-9"}, page="/profile")
    assert r.status_code == 400
    r = post(client, "/profile", {"email": "alice@example.com", "current_password": "correct-horse-battery",
                                  "new_password": "another-pass-9", "confirm": "another-pass-9"}, page="/profile")
    assert r.status_code == 303
    client.cookies.clear()
    assert login(client, "alice", "another-pass-9").status_code == 303
