from concurrent.futures import ThreadPoolExecutor
import hashlib
import time

from fastapi.testclient import TestClient
import pytest

from app import accounts, db, main
from app.config import settings
from app.lifecycle import checkpoint, Interrupted


@pytest.fixture
def authenticated(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("AUTH_ADMIN_PASSWORD", "test-admin-password-123")
    settings.cache_clear()
    admin = TestClient(main.app)
    assert admin.post("/api/auth/login", json={"username": "admin", "password": "test-admin-password-123"}).status_code == 200
    admin.headers["X-CSRF-Token"] = admin.cookies["shortsmith_csrf"]
    return admin


def account(admin, name, role="editor"):
    response = admin.post("/api/auth/users", json={"username": name, "password": "test-user-password-123", "role": role})
    assert response.status_code == 201
    client = TestClient(main.app)
    assert client.post("/api/auth/login", json={"username": name, "password": "test-user-password-123"}).status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies["shortsmith_csrf"]
    return client, response.json()["id"]


def test_login_csrf_logout_and_expiry(authenticated):
    anonymous = TestClient(main.app)
    assert anonymous.get("/api/jobs").status_code == 401
    assert anonymous.get("/api/events").status_code == 401
    authenticated.headers.pop("X-CSRF-Token")
    assert authenticated.post("/api/auth/logout").status_code == 403
    authenticated.headers["X-CSRF-Token"] = authenticated.cookies["shortsmith_csrf"]
    assert authenticated.post("/api/auth/logout", headers={"Origin": "https://evil.test"}).status_code == 403
    old = authenticated.cookies["shortsmith_session"]
    assert authenticated.post("/api/auth/logout").status_code == 200
    assert accounts.session(old) is None
    assert authenticated.get("/api/jobs").status_code == 401


def test_ownership_applies_to_every_media_route(authenticated):
    alice, alice_id = account(authenticated, "alice")
    bob, _ = account(authenticated, "bob")
    db.create({"id": "private", "owner_id": alice_id, "status": "completed", "source_key": "private/source", "clips": [{"id": "1", "key": "private/clip", "thumbnail_key": "private/thumb"}]})
    assert len(alice.get("/api/jobs").json()) == 1
    assert bob.get("/api/jobs").json() == []
    for suffix in ["", "/source", "/clips/1", "/clips/1/thumbnail", "/clips/1/editor"]:
        assert bob.get("/api/jobs/private" + suffix).status_code == 404
    assert bob.delete("/api/jobs/private").status_code == 404
    assert bob.post("/api/jobs/private/cancel").status_code == 404
    assert authenticated.get("/api/jobs/private").status_code == 404  # Admin does not bypass media ownership.


def test_roles_and_last_admin_protection(authenticated):
    viewer, _ = account(authenticated, "viewer", "viewer")
    assert viewer.post("/api/jobs", files={"file": ("a.mp4", b"x")}).status_code == 403
    assert viewer.get("/api/auth/users").status_code == 403
    admin_id = authenticated.get("/api/auth/me").json()["user"]["id"]
    assert authenticated.patch(f"/api/auth/users/{admin_id}", json={"role": "viewer", "enabled": True}).status_code == 409


def test_disable_account_revokes_sessions(authenticated):
    client, identifier = account(authenticated, "disabled")
    assert authenticated.patch(f"/api/auth/users/{identifier}", json={"role": "editor", "enabled": False}).status_code == 200
    assert client.get("/api/jobs").status_code == 401


def test_secure_cookie_attributes_and_session_timeout(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("AUTH_ADMIN_PASSWORD", "test-admin-password-123")
    monkeypatch.setenv("SESSION_SECURE", "true")
    settings.cache_clear()
    client = TestClient(main.app, base_url="https://testserver")
    response = client.post("/api/auth/login", json={"username": "admin", "password": "test-admin-password-123"})
    cookies = response.headers.get_list("set-cookie")
    assert "HttpOnly" in cookies[0] and "Secure" in cookies[0] and "SameSite=strict" in cookies[0]
    with db.connection() as connection:
        connection.execute("UPDATE sessions SET expires=?", (time.time() - 1,))
    assert client.get("/api/jobs").status_code == 401


def test_atomic_storage_quota(monkeypatch):
    monkeypatch.setenv("USER_STORAGE_MB", "1")
    settings.cache_clear()
    accounts.bootstrap()
    def allocate(key):
        try:
            accounts.allocate_object(key, "owner", 800000)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sum(executor.map(allocate, ["one/source", "two/source"])) == 1


def test_upload_rate_and_active_quota(monkeypatch):
    monkeypatch.setenv("USER_ACTIVE_JOBS", "1")
    settings.cache_clear()
    first = accounts.reserve_upload("owner")
    with pytest.raises(Exception) as error:
        accounts.reserve_upload("owner")
    assert error.value.status_code == 429
    accounts.release_upload(first)
    accounts.rate_limit("test", 1, 60)
    with pytest.raises(Exception) as error:
        accounts.rate_limit("test", 1, 60)
    assert error.value.status_code == 429


def test_pause_checkpoint_preserves_saved_clips():
    db.create({"id": "pause", "status": "pausing", "attempt_id": "a", "run_id": "r", "checkpoint_clips": [{"id": "1"}]})
    with pytest.raises(Interrupted):
        checkpoint("pause", "a", "r")
    saved = db.get("pause")
    assert saved["status"] == "paused" and saved["checkpoint_clips"] == [{"id": "1"}]


def test_password_storage_is_salted():
    first, second = accounts.password_hash("strong-password"), accounts.password_hash("strong-password")
    assert first != second and accounts.password_matches("strong-password", first)
    assert not accounts.password_matches("wrong", first)
    assert hashlib.sha256(b"strong-password").hexdigest() not in first


def test_requeue_cannot_bypass_active_quota(monkeypatch):
    monkeypatch.setenv("USER_ACTIVE_JOBS", "1")
    settings.cache_clear()
    db.create({"id": "active", "status": "processing"})
    db.create({"id": "failed", "status": "failed"})
    with pytest.raises(db.CapacityError):
        db.update("failed", status="queued")
    assert db.get("failed")["status"] == "failed"
