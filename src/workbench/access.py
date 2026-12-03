from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from . import db

PERMISSIONS = ("read", "runs:write", "tasks:write", "documents:write", "artifacts:write")
ROLE_ACCESS = {
    "owner": {*PERMISSIONS, "project:manage"},
    "editor": set(PERMISSIONS),
    "runner": {"read", "runs:write", "tasks:claim", "artifacts:write"},
    "viewer": {"read"},
}


@dataclass(frozen=True)
class Actor:
    user: dict | None = None
    token: dict | None = None
    session_hash: str | None = None

    @property
    def is_admin(self):
        return bool(self.user and self.user["is_admin"])

    def public(self):
        if self.token:
            return {"ok": True, "limited": True, "permissions": self.token["permissions"]}
        fields = ("id", "username", "display_name", "is_admin", "version", "last_login_at")
        return {"ok": True, **{key: self.user[key] for key in fields}}

    def run_owner_fields(self):
        return {
            "actor_user_id": self.user["id"] if self.user else None,
            "actor_token_id": self.token["id"] if self.token else None,
        }

    def owns_run(self, run):
        return all(run[key] == value for key, value in self.run_owner_fields().items())


def current_actor(request: Request):
    return request.app.state.authenticate(request)


Principal = Annotated[Actor, Depends(current_actor)]


def project_role(conn, actor: Actor, project_id):
    if actor.is_admin:
        return "owner"
    if actor.token:
        if actor.token["project_id"] != str(project_id):
            return None
        return "token"
    members = db.memberships
    return conn.scalar(select(members.c.role).where(
        members.c.project_id == str(project_id), members.c.user_id == actor.user["id"],
    ))


def expanded_permissions(permissions):
    granted = set(permissions)
    if "tasks:write" in granted:
        granted.add("tasks:claim")
    return granted


def effective_permissions(conn, actor: Actor, role):
    if role != "token":
        return expanded_permissions(ROLE_ACCESS[role])
    tokens, members, users = db.api_tokens, db.memberships, db.users
    current = conn.execute(select(
        tokens.c.permissions, tokens.c.member_user_id, members.c.role,
        users.c.disabled_at,
    ).select_from(tokens.outerjoin(users, tokens.c.member_user_id == users.c.id).outerjoin(
        members, (members.c.project_id == tokens.c.project_id)
        & (members.c.user_id == tokens.c.member_user_id),
    )).where(
        tokens.c.id == actor.token["id"], tokens.c.revoked_at.is_(None),
        tokens.c.expires_at.is_(None) | (tokens.c.expires_at > db.now()),
    )).mappings().first()
    if current is None or (current["member_user_id"] is not None and (
        current["disabled_at"] is not None or current["role"] is None
    )):
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    granted = expanded_permissions(current["permissions"])
    if current["member_user_id"] is not None:
        granted &= expanded_permissions(ROLE_ACCESS[current["role"]])
    return granted


def authorize(conn, actor: Actor, project_id, permission="read"):
    role = project_role(conn, actor, project_id)
    if role is None:
        raise HTTPException(404, "Resource not found")
    if permission not in effective_permissions(conn, actor, role):
        raise HTTPException(403, "Permission denied")
    return role


def authorize_token_management(conn, actor: Actor, project_id):
    role = authorize(conn, actor, project_id)
    if actor.user is None or role not in {"owner", "editor"}:
        raise HTTPException(403, "Permission denied")
    user = db.get(conn, db.users, actor.user["id"])
    if user["disabled_at"] is not None:
        raise HTTPException(401, "Authentication required")
    if actor.session_hash is not None and conn.scalar(select(db.sessions.c.id).where(
        db.sessions.c.secret_hash == actor.session_hash,
        db.sessions.c.user_id == user["id"], db.sessions.c.expires_at > db.now(),
    )) is None:
        raise HTTPException(401, "Authentication required")
    return role


def revoke_member_tokens(conn, user_id, project_id=None):
    tokens = db.api_tokens
    query = tokens.update().where(tokens.c.member_user_id == str(user_id), tokens.c.revoked_at.is_(None))
    if project_id is not None:
        query = query.where(tokens.c.project_id == str(project_id))
    conn.execute(query.values(revoked_at=db.now()))


def scope(conn, actor: Actor, query, column, project_id: UUID | None):
    if project_id is not None:
        authorize(conn, actor, project_id)
        return query.where(column == str(project_id))
    if actor.is_admin:
        return query
    if actor.token:
        authorize(conn, actor, actor.token["project_id"])
        return query.where(column == actor.token["project_id"])
    members = db.memberships
    return query.where(column.in_(
        select(members.c.project_id).where(members.c.user_id == actor.user["id"]),
    ))


def authorize_run(conn, actor: Actor, run, permission="read"):
    role = authorize(conn, actor, run["project_id"], permission)
    if permission != "read" and role in {"runner", "token"} and not actor.owns_run(run):
        raise HTTPException(403, "Only the run's creator has this permission")
