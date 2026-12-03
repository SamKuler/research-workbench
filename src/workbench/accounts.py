from datetime import datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select

from . import db
from .access import Principal, revoke_member_tokens
from .account_schemas import (
    Account, AccountPatch, AdminUser, PasswordChange, PasswordReset, ResetPreview,
    Session, UserStatusPatch,
)
from .auth import auth_limit, digest, password_operation, passwords


def account_user(conn, actor, *, admin=False):
    if actor.user is None:
        raise HTTPException(403, "请使用个人账号登录。")
    user = db.get(conn, db.users, actor.user["id"])
    if user["disabled_at"] is not None:
        raise HTTPException(401, "登录已失效，请重新登录。")
    if actor.session_hash is not None:
        valid = conn.scalar(select(db.sessions.c.id).where(
            db.sessions.c.secret_hash == actor.session_hash,
            db.sessions.c.user_id == user["id"], db.sessions.c.expires_at > db.now(),
        ))
        if valid is None:
            raise HTTPException(401, "登录已失效，请重新登录。")
    if admin and not user["is_admin"]:
        raise HTTPException(403, "此操作需要管理员权限。")
    return user


def public_account(user):
    return {field: user[field] for field in Account.model_fields}


def admin_user(conn, user):
    count = conn.scalar(select(func.count()).select_from(db.memberships).where(
        db.memberships.c.user_id == user["id"],
    ))
    return {**public_account(user), "disabled_at": user["disabled_at"], "project_count": count}


def revoke_resets(conn, user_id, timestamp):
    conn.execute(db.password_resets.update().where(
        db.password_resets.c.user_id == user_id,
        db.password_resets.c.consumed_at.is_(None), db.password_resets.c.revoked_at.is_(None),
    ).values(revoked_at=timestamp))


def revoke_sessions(conn, user_id, keep=None):
    query = db.sessions.delete().where(db.sessions.c.user_id == user_id)
    if keep is not None:
        query = query.where(db.sessions.c.secret_hash != keep)
    conn.execute(query)


def reset_record(conn, secret, timestamp):
    resets = db.password_resets
    reset = conn.execute(select(resets).join(db.users, db.users.c.id == resets.c.user_id).where(
        resets.c.secret_hash == digest(secret), resets.c.consumed_at.is_(None),
        resets.c.revoked_at.is_(None), resets.c.expires_at > timestamp,
        db.users.c.disabled_at.is_(None),
    )).mappings().first()
    if reset is None:
        raise HTTPException(404, "重置链接已失效，请向管理员申请新链接。")
    return reset


def router(engine):
    api = APIRouter()
    password_limit = Depends(auth_limit())

    @api.get("/account", response_model=Account)
    def account(actor: Principal):
        with engine.connect() as conn:
            return public_account(account_user(conn, actor))

    @api.patch("/account", response_model=Account)
    def patch_account(payload: AccountPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            user = account_user(conn, actor)
            changed = conn.execute(db.users.update().where(
                db.users.c.id == user["id"], db.users.c.version == payload.version,
            ).values(display_name=payload.display_name, version=db.users.c.version + 1).returning(db.users)).mappings().first()
            if changed is None:
                raise HTTPException(409, "账号信息已更新，请读取最新内容后重试。")
            return public_account(changed)

    @api.post("/account/password", dependencies=[password_limit])
    def change_password(payload: PasswordChange, actor: Principal):
        with engine.connect() as conn:
            user = account_user(conn, actor)
        old_hash = user["password_hash"]
        if not password_operation(passwords.verify, payload.current_password, old_hash):
            raise HTTPException(400, "当前密码不正确，请重新输入。")
        new_hash = password_operation(passwords.hash, payload.new_password)
        with db.write_transaction(engine) as conn:
            current = account_user(conn, actor)
            if current["password_hash"] != old_hash:
                raise HTTPException(409, "密码已被更新，请重新登录后再操作。")
            conn.execute(db.users.update().where(db.users.c.id == user["id"]).values(password_hash=new_hash))
            revoke_sessions(conn, user["id"], keep=actor.session_hash)
            revoke_resets(conn, user["id"], db.now())
        return {"ok": True}

    @api.get("/account/sessions", response_model=list[Session])
    def sessions(actor: Principal):
        with engine.connect() as conn:
            user = account_user(conn, actor)
            rows = db.fetch(conn, select(db.sessions).where(
                db.sessions.c.user_id == user["id"], db.sessions.c.expires_at > db.now(),
            ).order_by(db.sessions.c.created_at.desc(), db.sessions.c.id))
            return [
                {**{field: row[field] for field in Session.model_fields if field != "current"},
                 "current": row["secret_hash"] == actor.session_hash}
                for row in rows
            ]

    @api.post("/account/sessions/revoke-others")
    def revoke_others(actor: Principal):
        with db.write_transaction(engine) as conn:
            user = account_user(conn, actor)
            revoke_sessions(conn, user["id"], keep=actor.session_hash)
        return {"ok": True}

    @api.delete("/account/sessions/{session_id}", status_code=204)
    def delete_session(session_id: UUID, actor: Principal):
        with db.write_transaction(engine) as conn:
            user = account_user(conn, actor)
            removed = conn.execute(db.sessions.delete().where(
                db.sessions.c.id == str(session_id), db.sessions.c.user_id == user["id"],
            ))
            if removed.rowcount != 1:
                raise HTTPException(404, "此登录设备已退出，请刷新列表。")
        return Response(status_code=204)

    @api.get("/admin/users", response_model=list[AdminUser])
    def users(actor: Principal):
        with engine.connect() as conn:
            account_user(conn, actor, admin=True)
            count = select(func.count()).select_from(db.memberships).where(
                db.memberships.c.user_id == db.users.c.id,
            ).correlate(db.users).scalar_subquery()
            rows = db.fetch(conn, select(db.users, count.label("project_count")).order_by(db.users.c.username))
            return [{**public_account(row), "disabled_at": row["disabled_at"],
                     "project_count": row["project_count"]} for row in rows]

    @api.patch("/admin/users/{user_id}", response_model=AdminUser)
    def status(user_id: UUID, payload: UserStatusPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            administrator = account_user(conn, actor, admin=True)
            user = db.get(conn, db.users, user_id)
            if user["version"] != payload.version:
                raise HTTPException(409, "账号信息已更新，请读取最新内容后重试。")
            if payload.disabled and user["id"] == administrator["id"]:
                raise HTTPException(409, "当前账号正在使用，无法停用自己。")
            timestamp = db.now()
            user = db.update(conn, db.users, user_id, {
                "disabled_at": timestamp if payload.disabled else None,
                "version": user["version"] + 1,
            })
            if payload.disabled:
                revoke_member_tokens(conn, user["id"])
                revoke_sessions(conn, user["id"])
                revoke_resets(conn, user["id"], timestamp)
            return admin_user(conn, user)

    @api.post("/admin/users/{user_id}/password-reset", dependencies=[password_limit])
    def issue_reset(user_id: UUID, actor: Principal, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with db.write_transaction(engine) as conn:
            administrator = account_user(conn, actor, admin=True)
            user = db.get(conn, db.users, user_id)
            if user["disabled_at"] is not None:
                raise HTTPException(409, "请先恢复账号，再签发重置链接。")
            timestamp = db.now()
            expires = (datetime.fromisoformat(timestamp) + timedelta(hours=24)).isoformat(timespec="microseconds")
            secret = token_urlsafe(32)
            revoke_resets(conn, user["id"], timestamp)
            db.create(conn, db.password_resets, id=db.new_id(), user_id=user["id"],
                      secret_hash=digest(secret), created_at=timestamp, expires_at=expires,
                      created_by=administrator["id"])
        return {"reset_token": secret, "expires_at": expires}

    return api


def public_router(engine):
    api = APIRouter()
    limit = Depends(auth_limit())

    @api.post("/auth/password-reset/preview", dependencies=[limit])
    def preview(payload: ResetPreview, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.connect() as conn:
            reset = reset_record(conn, payload.reset_token, db.now())
            user = db.get(conn, db.users, reset["user_id"])
            return {"username": user["username"], "display_name": user["display_name"],
                    "expires_at": reset["expires_at"]}

    @api.post("/auth/password-reset", dependencies=[limit])
    def reset_password(payload: PasswordReset):
        with engine.connect() as conn:
            reset_record(conn, payload.reset_token, db.now())
        password_hash = password_operation(passwords.hash, payload.new_password)
        with db.write_transaction(engine) as conn:
            timestamp = db.now()
            reset = reset_record(conn, payload.reset_token, timestamp)
            conn.execute(db.password_resets.update().where(
                db.password_resets.c.id == reset["id"],
            ).values(consumed_at=timestamp))
            conn.execute(db.users.update().where(db.users.c.id == reset["user_id"]).values(
                password_hash=password_hash,
            ))
            revoke_sessions(conn, reset["user_id"])
            revoke_resets(conn, reset["user_id"], timestamp)
        return {"ok": True}

    return api
