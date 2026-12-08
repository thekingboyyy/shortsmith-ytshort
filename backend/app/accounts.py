"""Local accounts and revocable, opaque sessions. No external identity service."""
from contextvars import ContextVar
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import db
from .config import settings

LOCAL = {"id": "local", "username": "Local studio", "role": "admin"}
actor = ContextVar("actor", default=LOCAL)
router = APIRouter(prefix="/api/auth")


def schema(connection):
    connection.executescript("""
    CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT UNIQUE, password TEXT, role TEXT, enabled INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT, csrf TEXT, expires REAL);
    CREATE TABLE IF NOT EXISTS rate_limits (bucket TEXT PRIMARY KEY, count INTEGER, expires REAL);
    CREATE TABLE IF NOT EXISTS upload_reservations (id TEXT PRIMARY KEY, owner TEXT, expires REAL);
    CREATE TABLE IF NOT EXISTS objects (key TEXT PRIMARY KEY, owner TEXT, size INTEGER);
    """)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return salt + ":" + digest


def password_matches(password, encoded):
    return hmac.compare_digest(password_hash(password, encoded.split(":")[0]), encoded)


def bootstrap():
    config = settings()
    with db.connection() as connection:
        schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        if config.auth_enabled and not connection.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            if len(config.auth_admin_password) < 12:
                raise HTTPException(503, "Set AUTH_ADMIN_PASSWORD to at least 12 characters before enabling authentication")
            identifier = str(uuid4())
            connection.execute("INSERT INTO users VALUES (?, ?, ?, 'admin', 1)", (identifier, config.auth_admin_username, password_hash(config.auth_admin_password)))
            # Explicit one-time migration from the pre-auth local studio.
            for job_id, payload in connection.execute("SELECT id,payload FROM jobs").fetchall():
                job = json.loads(payload)
                if job.get("owner_id", "local") == "local":
                    job["owner_id"] = identifier
                    connection.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps(job), job_id))
                    if job.get("source_key"):
                        connection.execute("INSERT OR IGNORE INTO objects VALUES (?,?,?)", (job["source_key"], identifier, job.get("size", 0)))
                    for clip in job.get("clips", []):
                        connection.execute("INSERT OR IGNORE INTO objects VALUES (?,?,?)", (clip["key"], identifier, clip.get("size", 0)))
            connection.execute("UPDATE objects SET owner=? WHERE owner='local'", (identifier,))


def session(token):
    if not token:
        return None
    with db.connection() as connection:
        schema(connection)
        row = connection.execute("SELECT u.id,u.username,u.role,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>? AND u.enabled=1", (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    return {"id": row[0], "username": row[1], "role": row[2], "csrf": row[3]} if row else None


def rate_limit(bucket, limit, seconds):
    with db.connection() as connection:
        schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM rate_limits WHERE expires<?", (time.time(),))
        row = connection.execute("SELECT count FROM rate_limits WHERE bucket=?", (bucket,)).fetchone()
        if row and row[0] >= limit:
            raise HTTPException(429, "Rate limit reached. Try again later.")
        connection.execute("INSERT INTO rate_limits VALUES (?,?,?) ON CONFLICT(bucket) DO UPDATE SET count=count+1", (bucket, 1, time.time() + seconds))


def require_admin():
    if not settings().auth_enabled:
        raise HTTPException(409, "Enable authentication before managing accounts")
    if actor.get()["role"] != "admin":
        raise HTTPException(403, "Administrator role required")


def reserve_upload(owner):
    rate_limit("upload:" + owner, settings().upload_rate_per_hour, 3600)
    reservation = str(uuid4())
    with db.connection() as connection:
        schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM upload_reservations WHERE expires<?", (time.time(),))
        count = connection.execute("SELECT count(*) FROM upload_reservations WHERE owner=?", (owner,)).fetchone()[0]
        jobs = [json.loads(r[0]) for r in connection.execute("SELECT payload FROM jobs").fetchall()]
        count += sum(j.get("owner_id", "local") == owner and j["status"] in {"queued", "processing", "retrying", "paused", "pausing", "canceling"} for j in jobs)
        if count >= settings().user_active_jobs:
            raise HTTPException(429, "Active-job quota reached")
        connection.execute("INSERT INTO upload_reservations VALUES (?,?,?)", (reservation, owner, time.time() + 3600))
    return reservation


def release_upload(reservation):
    with db.connection() as connection:
        connection.execute("DELETE FROM upload_reservations WHERE id=?", (reservation,))


def allocate_object(key, owner, size):
    with db.connection() as connection:
        schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        total = connection.execute("SELECT COALESCE(SUM(size),0) FROM objects WHERE owner=? AND key<>?", (owner, key)).fetchone()[0]
        if total + size > settings().user_storage_mb * 1024 ** 2:
            raise ValueError("Storage quota reached. Delete old jobs or increase the quota.")
        connection.execute("INSERT INTO objects VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET size=excluded.size", (key, owner, size))


def usage(owner):
    with db.connection() as connection:
        schema(connection)
        size = connection.execute("SELECT COALESCE(SUM(size),0) FROM objects WHERE owner=?", (owner,)).fetchone()[0]
    return {"storage_bytes": size, "storage_limit_bytes": settings().user_storage_mb * 1024 ** 2,
            "active_job_limit": settings().user_active_jobs, "uploads_per_hour": settings().upload_rate_per_hour}


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=1024)


class NewUser(Login):
    password: str = Field(min_length=12, max_length=1024)
    role: str = Field(default="editor", pattern="^(admin|editor|viewer)$")


@router.get("/me")
def me():
    user = actor.get()
    return {"auth_enabled": settings().auth_enabled, "user": {k: v for k, v in user.items() if k != "csrf"} if user else None}


@router.post("/login")
def login(credentials: Login, request: Request, response: Response):
    if not settings().auth_enabled:
        raise HTTPException(409, "Authentication is disabled")
    bootstrap()
    rate_limit("login:" + (request.client.host if request.client else "unknown"), 10, 300)
    with db.connection() as connection:
        row = connection.execute("SELECT id,password,enabled FROM users WHERE username=?", (credentials.username,)).fetchone()
        encoded = row[1] if row else password_hash("unavailable", "00" * 16)
        if not password_matches(credentials.password, encoded) or not row or not row[2]:
            raise HTTPException(401, "Invalid username or password")
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        connection.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        old = request.cookies.get("shortsmith_session", "")
        connection.execute("DELETE FROM sessions WHERE token=?", (hashlib.sha256(old.encode()).hexdigest(),))
        connection.execute("INSERT INTO sessions VALUES (?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), row[0], csrf, time.time() + settings().session_hours * 3600))
    for name, value, httponly in [("shortsmith_session", token, True), ("shortsmith_csrf", csrf, False)]:
        response.set_cookie(name, value, httponly=httponly, secure=settings().session_secure, samesite="strict", max_age=settings().session_hours * 3600, path="/")
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response):
    with db.connection() as connection:
        schema(connection)
        connection.execute("DELETE FROM sessions WHERE token=?", (hashlib.sha256(request.cookies.get("shortsmith_session", "").encode()).hexdigest(),))
    response.delete_cookie("shortsmith_session", path="/")
    response.delete_cookie("shortsmith_csrf", path="/")
    return {"ok": True}


@router.get("/users")
def users():
    require_admin()
    with db.connection() as connection:
        schema(connection)
        return [{"id": r[0], "username": r[1], "role": r[2], "enabled": bool(r[3])} for r in connection.execute("SELECT id,username,role,enabled FROM users")]


@router.post("/users", status_code=201)
def create_user(user: NewUser):
    require_admin()
    identifier = str(uuid4())
    try:
        with db.connection() as connection:
            schema(connection)
            connection.execute("INSERT INTO users VALUES (?,?,?,?,1)", (identifier, user.username, password_hash(user.password), user.role))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Username already exists")
    return {"id": identifier, "username": user.username, "role": user.role}


class UserUpdate(BaseModel):
    role: str = Field(pattern="^(admin|editor|viewer)$")
    enabled: bool = True
    password: str | None = Field(default=None, min_length=12, max_length=1024)


@router.patch("/users/{identifier}")
def update_user(identifier: str, update: UserUpdate):
    require_admin()
    with db.connection() as connection:
        schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT role,enabled FROM users WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise HTTPException(404, "User not found")
        if row[0] == "admin" and row[1] and (update.role != "admin" or not update.enabled):
            if connection.execute("SELECT count(*) FROM users WHERE role='admin' AND enabled=1").fetchone()[0] <= 1:
                raise HTTPException(409, "Cannot remove the last administrator")
        connection.execute("UPDATE users SET role=?,enabled=? WHERE id=?", (update.role, update.enabled, identifier))
        if update.password:
            connection.execute("UPDATE users SET password=? WHERE id=?", (password_hash(update.password), identifier))
        connection.execute("DELETE FROM sessions WHERE user_id=?", (identifier,))
    return {"ok": True}
