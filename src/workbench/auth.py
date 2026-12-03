from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
import os
from math import ceil
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore
from time import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from limits import RateLimitItemPerMinute
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter
from pwdlib import PasswordHash
from sqlalchemy import exists, literal, select

from . import db
from .access import Actor, current_actor
from .schemas import AcceptInvite, Login

COOKIE = "workbench_session"
SESSION_AGE = 86400 * 7
passwords = PasswordHash.recommended()
PASSWORD_SLOTS = BoundedSemaphore(2)
ATTEMPTS_PER_MINUTE = RateLimitItemPerMinute(10)


def password_operation(operation, *args):
    if not PASSWORD_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Password service is busy", headers={"Retry-After": "1"})
    try:
        return operation(*args)
    finally:
        PASSWORD_SLOTS.release()


def auth_limit():
    limiter = FixedWindowRateLimiter(MemoryStorage())

    def limit(request: Request):
        client = request.client.host if request.client is not None else "unknown"
        key = (request.url.path, client)
        if not limiter.hit(ATTEMPTS_PER_MINUTE, *key):
            reset, _ = limiter.get_window_stats(ATTEMPTS_PER_MINUTE, *key)
            retry_after = str(max(1, ceil(reset - time())))
            raise HTTPException(429, "Too many authentication attempts",
                                headers={"Retry-After": retry_after})

    return limit


def token_path(data_dir: Path):
    return data_dir / "access-token"


def persistent_secret(path: Path):
    if not path.exists():
        with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8") as candidate:
            candidate.write(token_urlsafe(32))
            candidate.flush()
            try:
                os.link(candidate.name, path)
            except FileExistsError:
                pass
    path.chmod(0o600)
    secret = path.read_text(encoding="utf-8").strip()
    if not secret:
        raise RuntimeError(f"The {path.name} file is empty")
    return secret


def digest(secret):
    return sha256(secret.encode()).hexdigest()


def find_user(conn, username):
    row = conn.execute(select(db.users).where(db.users.c.username == username)).mappings().first()
    return dict(row) if row is not None else None


def bootstrap_admin(engine, directory):
    with db.write_transaction(engine) as conn:
        admin = find_user(conn, "admin")
        if admin is None:
            secret = os.environ.get("WORKBENCH_ADMIN_PASSWORD") or persistent_secret(
                directory / "admin-password",
            )
            admin = db.create(conn, db.users, id=db.new_id(), username="admin",
                              display_name="Admin", password_hash=password_operation(passwords.hash, secret), is_admin=True)
        members = db.memberships
        orphaned = select(db.projects.c.id).where(~exists(
            select(members.c.project_id).where(members.c.project_id == db.projects.c.id)
        ))
        conn.execute(members.insert().from_select(
            [members.c.project_id, members.c.user_id, members.c.role],
            orphaned.add_columns(
                select(db.users.c.id).where(db.users.c.id == admin["id"]).scalar_subquery(),
                literal("owner"),
            ),
        ))
        conn.execute(db.runs.update().where(
            db.runs.c.actor_user_id.is_(None), db.runs.c.actor_token_id.is_(None),
        ).values(actor_user_id=admin["id"]))
        return admin


def authentication(engine, token: str, admin: dict, secure_cookie: bool):
    public_api = APIRouter()
    private_api = APIRouter()
    token_digest = digest(token)
    dummy_password_hash = password_operation(passwords.hash, token_urlsafe(32))
    limit = Depends(auth_limit())
    sessions = db.sessions
    api_tokens = db.api_tokens

    def login_allowed(candidate):
        return compare_digest(digest(candidate), token_digest)

    def authenticate(request: Request):
        header = request.headers.get("Authorization")
        if header:
            scheme, _, candidate = header.partition(" ")
            if scheme.lower() == "bearer" and candidate:
                if login_allowed(candidate):
                    return Actor(user=admin)
                candidate_hash = digest(candidate)
                with db.write_transaction(engine) as conn:
                    timestamp = db.now()
                    row = conn.execute(api_tokens.update().where(
                        api_tokens.c.secret_hash == candidate_hash,
                        api_tokens.c.revoked_at.is_(None),
                        api_tokens.c.expires_at.is_(None) | (api_tokens.c.expires_at > timestamp),
                    ).values(last_used_at=timestamp).returning(api_tokens)).mappings().first()
                    if row is not None:
                        return Actor(token=dict(row))
        else:
            cookie = request.cookies.get(COOKIE)
            if cookie:
                session_hash = digest(cookie)
                with engine.connect() as conn:
                    session_user = conn.scalar(select(sessions.c.user_id).where(
                        sessions.c.secret_hash == session_hash,
                        sessions.c.expires_at > db.now(),
                    ))
                    if session_user is not None:
                        return Actor(user=db.get(conn, db.users, session_user), session_hash=session_hash)
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})

    def create_session(conn, user):
        secret = token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=SESSION_AGE)
        conn.execute(sessions.delete().where(
            sessions.c.expires_at <= now.isoformat(timespec="microseconds"),
        ))
        conn.execute(sessions.insert().values(
            secret_hash=digest(secret), user_id=user["id"],
            expires_at=expires_at.isoformat(timespec="microseconds"),
        ))
        return secret

    def issue_session(response, secret):
        response.set_cookie(
            COOKIE, secret, max_age=SESSION_AGE,
            httponly=True, samesite="strict", secure=secure_cookie,
        )

    @public_api.post("/auth/login", dependencies=[limit])
    def login(payload: Login, response: Response):
        if payload.token is not None:
            user = admin if login_allowed(payload.token) else None
        else:
            with engine.connect() as conn:
                user = find_user(conn, payload.username)
            hash_to_check = user["password_hash"] if user else dummy_password_hash
            if not password_operation(passwords.verify, payload.password, hash_to_check):
                user = None
        if user is None:
            raise HTTPException(401, "Invalid credentials")
        with db.write_transaction(engine) as conn:
            secret = create_session(conn, user)
        issue_session(response, secret)
        return {"ok": True}

    @public_api.post("/auth/accept-invite", dependencies=[limit])
    def accept_invite(payload: AcceptInvite, response: Response):
        invites, members = db.invites, db.memberships
        with db.write_transaction(engine) as conn:
            timestamp = db.now()
            invite = conn.execute(invites.update().where(
                invites.c.secret_hash == digest(payload.invite_token),
                invites.c.revoked_at.is_(None), invites.c.consumed_at.is_(None),
                invites.c.expires_at > timestamp,
            ).values(consumed_at=timestamp).returning(invites)).mappings().first()
            if invite is None:
                raise HTTPException(404, "Invitation is invalid or expired")
            user = find_user(conn, payload.username)
            if user is None:
                if len(payload.password) < 8:
                    raise HTTPException(422, "New account passwords must contain at least eight characters")
                user = db.create(
                    conn, db.users, id=db.new_id(), username=payload.username,
                    display_name=payload.display_name, password_hash=password_operation(passwords.hash, payload.password),
                    is_admin=False,
                )
            elif not password_operation(passwords.verify, payload.password, user["password_hash"]):
                raise HTTPException(401, "Invalid credentials")
            existing_role = conn.scalar(select(members.c.role).where(
                members.c.project_id == invite["project_id"], members.c.user_id == user["id"],
            ))
            if existing_role is not None:
                raise HTTPException(409, "Account already belongs to this project")
            conn.execute(members.insert().values(
                project_id=invite["project_id"], user_id=user["id"], role=invite["role"],
            ))
            secret = create_session(conn, user)
        issue_session(response, secret)
        return {**Actor(user=user).public(), "project_id": invite["project_id"]}

    @private_api.post("/auth/logout")
    def logout(response: Response, actor: Annotated[Actor, Depends(current_actor)]):
        if actor.session_hash:
            with db.write_transaction(engine) as conn:
                conn.execute(sessions.delete().where(sessions.c.secret_hash == actor.session_hash))
        response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=secure_cookie)
        return {"ok": True}

    @private_api.get("/auth/me")
    def me(actor: Annotated[Actor, Depends(current_actor)]):
        return actor.public()

    return public_api, private_api, authenticate
