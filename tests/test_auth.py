from app.auth.security import hash_password, validate_new_credentials, verify_password
from app.models import AuditLog, User
from app.services import app_settings

from conftest import PASSWORD, csrf_token, login, make_user, post


def test_password_hashing_is_argon2_and_verifies():
    h = hash_password("s3cret-pass")
    assert h.startswith("$argon2") and "s3cret-pass" not in h
    assert verify_password("s3cret-pass", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)


def test_credential_validation():
    assert validate_new_credentials("ab", "a@b.co", "longenough")
    assert validate_new_credentials("valid_user", "not-an-email", "longenough")
    assert validate_new_credentials("valid_user", "a@b.co", "short")
    assert validate_new_credentials("valid_user", "a@b.co", "longenough", "different")
    assert validate_new_credentials("valid_user", "a@b.co", "longenough", "longenough") is None


def test_first_run_redirects_to_setup_then_creates_admin(client, db):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/setup"
    tok = csrf_token(client, "/setup")
    r = client.post("/setup", data={"username": "boss", "email": "boss@example.com", "password": PASSWORD,
                                    "confirm": PASSWORD, "csrf_token": tok}, follow_redirects=False)
    assert r.status_code == 303
    admin = db.query(User).filter_by(username="boss").one()
    assert admin.role == "admin"
    assert client.get("/").status_code == 200  # logged in right away
    # setup page is closed once an admin exists
    assert client.get("/setup", follow_redirects=False).headers["location"] == "/login"


def test_login_by_username_or_email_and_audit(client, db):
    make_user(db, "admin1", "admin")
    make_user(db, "alice")
    assert login(client, "alice").status_code == 303
    assert client.get("/").status_code == 200
    client.cookies.clear()
    assert login(client, "ALICE@example.com").status_code == 303
    actions = [a.action for a in db.query(AuditLog).all()]
    assert actions.count("login") == 2


def test_wrong_password_rejected_and_logged(client, db):
    make_user(db, "admin1", "admin")
    make_user(db, "alice")
    r = login(client, "alice", "nope-nope-nope")
    assert r.status_code == 401
    assert db.query(AuditLog).filter_by(action="login_failed").count() == 1
    assert client.get("/", follow_redirects=False).status_code == 303  # still anonymous


def test_login_rate_limit_after_five_failures(client, db):
    make_user(db, "admin1", "admin")
    make_user(db, "alice")
    for _ in range(5):
        assert login(client, "alice", "bad-password").status_code == 401
    assert login(client, "alice", "bad-password").status_code == 429
    # even the correct password is refused while limited
    assert login(client, "alice", PASSWORD).status_code == 429


def test_inactive_user_cannot_login(client, db):
    make_user(db, "admin1", "admin")
    make_user(db, "bob", active=False)
    assert login(client, "bob").status_code == 401


def test_csrf_required_on_state_changing_requests(client, db):
    make_user(db, "admin1", "admin")
    make_user(db, "alice")
    r = client.post("/login", data={"identifier": "alice", "password": PASSWORD}, follow_redirects=False)
    assert r.status_code == 403
    login(client, "alice")
    assert client.post("/logout", follow_redirects=False).status_code == 403
    r = client.post("/logout", headers={"x-csrf-token": "forged"}, follow_redirects=False)
    assert r.status_code == 403


def test_logout_clears_session(client, db):
    make_user(db, "admin1", "admin")
    make_user(db, "alice")
    login(client, "alice")
    assert post(client, "/logout").status_code == 303
    assert client.get("/", follow_redirects=False).status_code == 303


def test_registration_toggle(client, db):
    make_user(db, "admin1", "admin")
    assert client.get("/register").status_code == 404
    app_settings.set_many(db, {"allow_registration": "true"})
    assert client.get("/register").status_code == 200
    tok = csrf_token(client, "/register")
    r = client.post("/register", data={"username": "newbie", "email": "n@example.com", "password": PASSWORD,
                                       "confirm": PASSWORD, "csrf_token": tok}, follow_redirects=False)
    assert r.status_code == 303
    assert db.query(User).filter_by(username="newbie").one().role == "user"


def test_session_cookie_is_httponly(client, db):
    make_user(db, "admin1", "admin")
    make_user(db, "alice")
    tok = csrf_token(client, "/login")
    r = client.post("/login", data={"identifier": "alice", "password": PASSWORD, "csrf_token": tok}, follow_redirects=False)
    assert "httponly" in r.headers["set-cookie"].lower()


def test_security_headers_present(client, db):
    make_user(db, "admin1", "admin")
    r = client.get("/login")
    assert r.headers["x-frame-options"] == "DENY"
    assert "script-src 'self'" in r.headers["content-security-policy"]
