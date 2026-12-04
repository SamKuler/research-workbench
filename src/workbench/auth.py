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
from .access import Actor, current_actor, effective_permissions
from .schemas import AcceptInvite, InvitePreview, Login

COOKIE = "workbench_session"
SESSION_AGE = 86400 * 7
SESSION_SEEN_INTERVAL = timedelta(minutes=5)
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
            # Adopt data from the original single-user installation once.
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
                    with engine.connect() as conn:
                        user = active_user(conn, admin["id"])
                    return Actor(user=user)
                candidate_hash = digest(candidate)
                with db.write_transaction(engine) as conn:
                    timestamp = db.now()
                    row = conn.execute(api_tokens.update().where(
                        api_tokens.c.secret_hash == candidate_hash,
                        api_tokens.c.revoked_at.is_(None),
                        api_tokens.c.expires_at.is_(None) | (api_tokens.c.expires_at > timestamp),
                    ).values(last_used_at=timestamp).returning(api_tokens)).mappings().first()
                    if row is not None:
                        credential = dict(row)
                        actor = Actor(token=credential)
                        granted = effective_permissions(conn, actor, "token")
                        credential["permissions"] = [
                            permission for permission in row["permissions"] if permission in granted
                        ]
                        if "tasks:claim" in granted and "tasks:write" not in granted:
                            credential["permissions"].append("tasks:claim")
                        return actor
        else:
            cookie = request.cookies.get(COOKIE)
            if cookie:
                session_hash = digest(cookie)
                with engine.connect() as conn:
                    session = conn.execute(select(sessions).where(
                        sessions.c.secret_hash == session_hash,
                        sessions.c.expires_at > db.now(),
                    )).mappings().first()
                    if session is not None:
                        user = active_user(conn, session["user_id"])
                if session is not None:
                    cutoff = (datetime.now(timezone.utc) - SESSION_SEEN_INTERVAL).isoformat(
                        timespec="microseconds",
                    )
                    if session["last_seen_at"] is None or session["last_seen_at"] <= cutoff:
                        with db.write_transaction(engine) as conn:
                            conn.execute(sessions.update().where(
                                sessions.c.secret_hash == session_hash,
                                sessions.c.last_seen_at.is_(None) | (sessions.c.last_seen_at <= cutoff),
                            ).values(last_seen_at=db.now()))
                    return Actor(user=user, session_hash=session_hash)
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})

    def active_user(conn, user_id):
        user = db.get(conn, db.users, user_id)
        if user["disabled_at"] is not None:
            raise HTTPException(401, "Invalid credentials")
        return user

    def create_session(conn, user, request):
        secret = token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=SESSION_AGE)
        conn.execute(sessions.delete().where(
            sessions.c.expires_at <= now.isoformat(timespec="microseconds"),
        ))
        timestamp = now.isoformat(timespec="microseconds")
        conn.execute(sessions.insert().values(
            id=db.new_id(), secret_hash=digest(secret), user_id=user["id"],
            expires_at=expires_at.isoformat(timespec="microseconds"),
            created_at=timestamp, last_seen_at=timestamp,
            user_agent=request.headers.get("user-agent"),
            ip_address=request.client.host if request.client is not None else None,
        ))
        conn.execute(db.users.update().where(db.users.c.id == user["id"]).values(
            last_login_at=timestamp,
        ))
        user["last_login_at"] = timestamp
        return secret

    def issue_session(response, secret):
        response.set_cookie(
            COOKIE, secret, max_age=SESSION_AGE,
            httponly=True, samesite="strict", secure=secure_cookie,
        )

    @public_api.post("/auth/login", dependencies=[limit])
    def login(payload: Login, response: Response, request: Request):
        if payload.token is not None:
            with engine.connect() as conn:
                user = active_user(conn, admin["id"]) if login_allowed(payload.token) else None
        else:
            with engine.connect() as conn:
                user = find_user(conn, payload.username)
            hash_to_check = user["password_hash"] if user else dummy_password_hash
            if not password_operation(passwords.verify, payload.password, hash_to_check):
                user = None
        if user is None:
            raise HTTPException(401, "Invalid credentials")
        with db.write_transaction(engine) as conn:
            current = active_user(conn, user["id"])
            if payload.token is None and current["password_hash"] != user["password_hash"]:
                raise HTTPException(401, "Invalid credentials")
            secret = create_session(conn, current, request)
        issue_session(response, secret)
        return {"ok": True}

    def valid_invite(conn, invite_token):
        invites = db.invites
        invite = conn.execute(select(invites).where(
            invites.c.secret_hash == digest(invite_token),
            invites.c.revoked_at.is_(None), invites.c.consumed_at.is_(None),
            invites.c.expires_at > db.now(),
        )).mappings().first()
        if invite is None:
            raise HTTPException(404, "Invitation is invalid or expired")
        return invite

    @public_api.post("/auth/invite-preview", dependencies=[limit])
    def invite_preview(payload: InvitePreview):
        with engine.connect() as conn:
            invite = valid_invite(conn, payload.invite_token)
            project = db.get(conn, db.projects, invite["project_id"])
        return {"project_name": project["name"], "role": invite["role"],
                "expires_at": invite["expires_at"]}

    @public_api.post("/auth/accept-invite", dependencies=[limit])
    def accept_invite(payload: AcceptInvite, response: Response, request: Request):
        actor = authenticate(request) if payload.username is None else None
        if actor is not None and actor.user is None:
            raise HTTPException(403, "A user account is required")
        invites, members = db.invites, db.memberships
        with db.write_transaction(engine) as conn:
            invite = valid_invite(conn, payload.invite_token)
            if actor is not None:
                user = active_user(conn, actor.user["id"])
                if actor.session_hash and conn.scalar(select(sessions.c.id).where(
                    sessions.c.secret_hash == actor.session_hash,
                    sessions.c.expires_at > db.now(),
                )) is None:
                    raise HTTPException(401, "Authentication required")
            else:
                user = find_user(conn, payload.username)
                if payload.mode == "register" and user is not None:
                    raise HTTPException(409, "Username is already registered")
                if user is None and payload.mode != "login":
                    if len(payload.password) < 8:
                        raise HTTPException(422, "New account passwords must contain at least eight characters")
                    user = db.create(
                        conn, db.users, id=db.new_id(), username=payload.username,
                        display_name=payload.display_name or payload.username,
                        password_hash=password_operation(passwords.hash, payload.password), is_admin=False,
                    )
                else:
                    hash_to_check = user["password_hash"] if user else dummy_password_hash
                    verified = password_operation(passwords.verify, payload.password, hash_to_check)
                    if not verified or user is None or user["disabled_at"] is not None:
                        raise HTTPException(401, "Invalid credentials")
            existing_role = conn.scalar(select(members.c.role).where(
                members.c.project_id == invite["project_id"], members.c.user_id == user["id"],
            ))
            if existing_role is None:
                consumed = conn.execute(invites.update().where(
                    invites.c.id == invite["id"], invites.c.consumed_at.is_(None),
                    invites.c.revoked_at.is_(None), invites.c.expires_at > db.now(),
                ).values(consumed_at=db.now())).rowcount
                if consumed != 1:
                    raise HTTPException(404, "Invitation is invalid or expired")
                conn.execute(members.insert().values(
                    project_id=invite["project_id"], user_id=user["id"], role=invite["role"],
                ))
            secret = create_session(conn, user, request) if actor is None else None
        if secret is not None:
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
