"""User A must never be able to see, change or delete user B's data - and must not learn it exists (404, not 403)."""
import pytest

from app.models import Clip, Project
from app.services import access, paths

from conftest import login, make_project, make_user, post


@pytest.fixture
def two_users(client, db):
    make_user(db, "root", "admin")
    a, b = make_user(db, "alice"), make_user(db, "bob")
    pb, cb = make_project(db, b, "Bobs secret project")
    pa, ca = make_project(db, a, "Alices project")
    return a, b, pa, ca, pb, cb


def test_user_can_access_own_resources(client, two_users):
    a, b, pa, ca, pb, cb = two_users
    login(client, "alice")
    assert client.get(f"/projects/{pa.id}").status_code == 200
    assert client.get(f"/clips/{ca.id}").status_code == 200
    assert client.get(f"/clips/{ca.id}/thumbnail").status_code == 200


def test_cannot_view_other_users_project(client, two_users):
    a, b, pa, ca, pb, cb = two_users
    login(client, "alice")
    assert client.get(f"/projects/{pb.id}").status_code == 404
    assert client.get(f"/api/projects/{pb.id}", headers={"accept": "application/json"}).status_code == 404


def test_cannot_view_or_stream_other_users_clip(client, two_users):
    a, b, pa, ca, pb, cb = two_users
    login(client, "alice")
    for suffix in ("", "/video", "/thumbnail", "/download"):
        assert client.get(f"/clips/{cb.id}{suffix}").status_code == 404, suffix
    assert client.get(f"/api/clips/{cb.id}", headers={"accept": "application/json"}).status_code == 404


def test_cannot_delete_other_users_project(client, db, two_users):
    a, b, pa, ca, pb, cb = two_users
    login(client, "alice")
    assert post(client, f"/projects/{pb.id}/delete").status_code == 404
    assert db.get(Project, pb.id) is not None
    assert paths.project_dir(b.id, pb.id, create=False).exists()


def test_cannot_delete_or_edit_other_users_clip(client, db, two_users):
    a, b, pa, ca, pb, cb = two_users
    login(client, "alice")
    assert post(client, f"/clips/{cb.id}/delete").status_code == 404
    assert post(client, f"/clips/{cb.id}/update", {"title": "pwned", "caption": "x"}).status_code == 404
    assert post(client, f"/clips/{cb.id}/subtitles", {"enabled": "off", "style": "classic"}).status_code == 404
    fresh = db.get(Clip, cb.id)
    assert fresh is not None and fresh.title != "pwned"


def test_cannot_retry_other_users_project(client, db, two_users):
    a, b, pa, ca, pb, cb = two_users
    pb.status = "failed"
    db.commit()
    login(client, "alice")
    assert post(client, f"/projects/{pb.id}/retry").status_code == 404
    db.refresh(pb)
    assert pb.status == "failed"


def test_lists_only_show_own_data(client, two_users):
    a, b, pa, ca, pb, cb = two_users
    login(client, "alice")
    for url in ("/", "/projects", "/clips"):
        html = client.get(url).text
        assert "Bobs secret" not in html, url
    assert "Alices project" in client.get("/projects").text
    data = client.get("/api/projects").json()
    assert [p["id"] for p in data] == [pa.id]


def test_service_layer_filters_by_user(db, two_users):
    from fastapi import HTTPException
    a, b, pa, ca, pb, cb = two_users
    assert [p.id for p in access.list_projects(db, a)] == [pa.id]
    assert [c.id for c in access.list_clips(db, a)] == [ca.id]
    with pytest.raises(HTTPException) as e:
        access.get_project(db, a, pb.id)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException):
        access.get_clip(db, a, cb.id)
    with pytest.raises(HTTPException):
        access.delete_project(db, a, pb.id)
    assert db.get(Project, pb.id) is not None


def test_media_path_cannot_escape_owner_workspace(client, db, two_users):
    """Even a tampered DB path pointing at another user's file must not be served."""
    a, b, pa, ca, pb, cb = two_users
    ca.file_path = cb.file_path  # alice's clip row pointing at bob's file
    db.commit()
    login(client, "alice")
    assert client.get(f"/clips/{ca.id}/video").status_code == 404
    ca.file_path = "../../test.db"
    db.commit()
    assert client.get(f"/clips/{ca.id}/video").status_code == 404


def test_anonymous_is_redirected_and_api_gets_401(client, two_users):
    a, b, pa, ca, pb, cb = two_users
    r = client.get(f"/clips/{ca.id}/video", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/api/projects", headers={"accept": "application/json"}).status_code == 401


def test_video_streaming_supports_range(client, two_users):
    a, b, pa, ca, pb, cb = two_users
    login(client, "alice")
    r = client.get(f"/clips/{ca.id}/video", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    assert r.headers["content-range"].startswith("bytes 0-99/")
    d = client.get(f"/clips/{ca.id}/download")
    assert d.status_code == 200 and "attachment" in d.headers["content-disposition"]


def test_regular_user_cannot_reach_admin_area(client, two_users):
    login(client, "alice")
    for url in ("/admin", "/admin/users", "/admin/audit", "/admin/settings"):
        assert client.get(url).status_code == 403, url
    assert post(client, "/admin/settings", {"whisper_model": "tiny", "ollama_model": "x", "max_video_minutes": 5,
                                            "default_quota_mb": 500}).status_code == 403


def test_admin_deletion_removes_user_data(client, db, two_users):
    a, b, pa, ca, pb, cb = two_users
    ids = (b.id, pa.id, pb.id, cb.id)
    login(client, "root")
    r = post(client, f"/admin/users/{ids[0]}/delete", page="/admin/users")
    assert r.status_code == 303
    db.expire_all()
    assert db.get(Project, ids[2]) is None and db.get(Clip, ids[3]) is None
    assert not paths.user_dir(ids[0]).exists()
    assert db.get(Project, ids[1]) is not None  # alice untouched
