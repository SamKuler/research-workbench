from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
from secrets import token_urlsafe
import stat
from uuid import UUID
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select

from . import db
from .access import Principal, authorize, authorize_token_management, revoke_member_tokens
from .auth import digest
from .schemas import InviteCreate, MemberPatch, TokenCreate

SKILL_ARCHIVE_PATH = Path("web/dist/downloads/research-workbench-skill.zip")

INVITE_FIELDS = ("id", "role", "created_at", "expires_at", "consumed_at", "revoked_at")
TOKEN_FIELDS = ("id", "name", "prefix", "permissions", "expires_at", "created_at",
                "last_used_at", "revoked_at", "member_user_id")


def timestamp(value: datetime):
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def issue_token(conn, project_id, payload: TokenCreate, actor):
    role = authorize_token_management(conn, actor, project_id)
    member_user_id = actor.user["id"] if role == "editor" or payload.personal else None
    secret = "wbp_" + token_urlsafe(32)
    now = datetime.now(timezone.utc)
    if payload.expires_at is not None and payload.expires_at <= now:
        raise HTTPException(422, "Token expiration must be in the future")
    token = db.create(
        conn, db.api_tokens, id=db.new_id(), project_id=str(project_id),
        member_user_id=member_user_id,
        secret_hash=digest(secret), prefix=secret[:12], name=payload.name,
        permissions=list(dict.fromkeys(payload.permissions)), created_at=timestamp(now),
        expires_at=timestamp(payload.expires_at) if payload.expires_at else None,
    )
    display_name = conn.scalar(select(db.users.c.display_name).where(db.users.c.id == member_user_id))
    return {**{key: token[key] for key in TOKEN_FIELDS}, "token": secret,
            "member_display_name": display_name}


def build_skill_bundle(template: bytes, config: dict) -> bytes:
    output = BytesIO()
    config_path = "research-workbench/workbench-config.json"
    ignore_path = "research-workbench/.gitignore"
    with ZipFile(BytesIO(template)) as source, ZipFile(output, "w", ZIP_DEFLATED) as archive:
        ignored = ""
        for info in source.infolist():
            if info.filename == ignore_path:
                ignored = source.read(info).decode("utf-8")
            elif info.filename != config_path:
                archive.writestr(info, source.read(info))
        archive.writestr(ignore_path, ignored + "\nworkbench-config.json\n.venv/\n")
        info = ZipInfo(config_path)
        info.create_system = 3
        info.compress_type = ZIP_DEFLATED
        info.external_attr = (stat.S_IFREG | 0o600) << 16
        archive.writestr(info, json.dumps(config, ensure_ascii=False, indent=2) + "\n")
    return output.getvalue()


def member_query(project_id):
    members, users = db.memberships, db.users
    return select(members.c.user_id, users.c.username, users.c.display_name, members.c.role).join(
        users, members.c.user_id == users.c.id,
    ).where(members.c.project_id == str(project_id))


def router(engine):
    api = APIRouter(prefix="/projects/{project_id}")
    members, invites, tokens = db.memberships, db.invites, db.api_tokens

    @api.get("/members")
    def list_members(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            authorize(conn, actor, project_id)
            return db.fetch(conn, member_query(project_id).order_by(db.users.c.username))

    def change_member(project_id, user_id, actor, role):
        with db.write_transaction(engine) as conn:
            db.get(conn, db.projects, project_id)
            authorize(conn, actor, project_id, "project:manage")
            identity = (members.c.project_id == str(project_id), members.c.user_id == str(user_id))
            current_role = conn.scalar(select(members.c.role).where(*identity))
            if current_role is None:
                raise HTTPException(404, "Member not found")
            if current_role == "owner" and role != "owner":
                owners = conn.scalar(select(func.count()).select_from(members).where(
                    members.c.project_id == str(project_id), members.c.role == "owner",
                ))
                if owners == 1:
                    raise HTTPException(409, "项目须保留至少一名项目管理员")
            if role is None:
                revoke_member_tokens(conn, user_id, project_id)
                conn.execute(members.delete().where(*identity))
                return Response(status_code=204)
            conn.execute(members.update().where(*identity).values(role=role))
            return dict(conn.execute(member_query(project_id).where(
                members.c.user_id == str(user_id),
            )).mappings().one())

    @api.patch("/members/{user_id}")
    def update_member(project_id: UUID, user_id: UUID, payload: MemberPatch, actor: Principal):
        return change_member(project_id, user_id, actor, payload.role)

    @api.delete("/members/{user_id}", status_code=204)
    def delete_member(project_id: UUID, user_id: UUID, actor: Principal):
        return change_member(project_id, user_id, actor, None)

    @api.post("/invites")
    def create_invite(project_id: UUID, payload: InviteCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            db.get(conn, db.projects, project_id)
            authorize(conn, actor, project_id, "project:manage")
            secret = "wbi_" + token_urlsafe(32)
            now = datetime.now(timezone.utc)
            invite = db.create(
                conn, invites, id=db.new_id(), project_id=str(project_id),
                secret_hash=digest(secret), role=payload.role, created_at=timestamp(now),
                expires_at=timestamp(now + timedelta(hours=payload.expires_hours)),
            )
            return {"id": invite["id"], "invite_token": secret, "role": invite["role"],
                    "expires_at": invite["expires_at"]}

    @api.get("/invites")
    def list_invites(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            authorize(conn, actor, project_id, "project:manage")
            return db.fetch(conn, select(*(invites.c[key] for key in INVITE_FIELDS)).where(
                invites.c.project_id == str(project_id),
            ).order_by(invites.c.created_at.desc()))

    @api.post("/tokens")
    def create_token(project_id: UUID, payload: TokenCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            db.get(conn, db.projects, project_id)
            return issue_token(conn, project_id, payload, actor)

    @api.post("/skill-bundle")
    def download_skill(project_id: UUID, payload: TokenCreate, actor: Principal, request: Request):
        with db.write_transaction(engine) as conn:
            project = db.get(conn, db.projects, project_id)
            authorize_token_management(conn, actor, project_id)
            try:
                template = SKILL_ARCHIVE_PATH.read_bytes()
            except OSError as exc:
                raise HTTPException(503, "Skill bundle is unavailable") from exc
            token = issue_token(conn, project_id, payload, actor)
            config = {
                "url": str(request.base_url).rstrip("/"),
                "project_id": str(project_id), "project_name": project["name"],
                "token": token["token"], "token_id": token["id"],
                "permissions": token["permissions"], "expires_at": token["expires_at"],
            }
            try:
                content = build_skill_bundle(template, config)
            except BadZipFile as exc:
                raise HTTPException(503, "Skill bundle is unavailable") from exc
            return Response(content, media_type="application/zip", headers={
                "Content-Disposition": f'attachment; filename="research-workbench-{project_id}-skill.zip"',
                "Cache-Control": "private, no-store", "Pragma": "no-cache",
                "X-Workbench-Token-Id": token["id"],
            })

    @api.get("/tokens")
    def list_tokens(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            role = authorize_token_management(conn, actor, project_id)
            query = select(
                *(tokens.c[key] for key in TOKEN_FIELDS),
                db.users.c.display_name.label("member_display_name"),
            ).select_from(tokens.outerjoin(db.users, tokens.c.member_user_id == db.users.c.id)).where(
                tokens.c.project_id == str(project_id),
            )
            if role == "editor":
                query = query.where(tokens.c.member_user_id == actor.user["id"])
            return db.fetch(conn, query.order_by(tokens.c.created_at.desc()))

    def revoke(project_id, resource_id, actor, relation):
        with db.write_transaction(engine) as conn:
            role = (authorize_token_management(conn, actor, project_id) if relation is tokens else
                    authorize(conn, actor, project_id, "project:manage"))
            item = db.get(conn, relation, resource_id)
            if item["project_id"] != str(project_id) or (
                relation is tokens and role == "editor" and item["member_user_id"] != actor.user["id"]
            ):
                raise HTTPException(404, "Resource not found")
            if item["revoked_at"] is None:
                db.update(conn, relation, resource_id, {"revoked_at": db.now()})
            return Response(status_code=204)

    @api.delete("/invites/{invite_id}", status_code=204)
    def revoke_invite(project_id: UUID, invite_id: UUID, actor: Principal):
        return revoke(project_id, invite_id, actor, invites)

    @api.delete("/tokens/{token_id}", status_code=204)
    def revoke_token(project_id: UUID, token_id: UUID, actor: Principal):
        return revoke(project_id, token_id, actor, tokens)

    return api


def _read_skill_archive():
    try:
        raw = SKILL_ARCHIVE_PATH.read_bytes()
    except OSError as exc:
        raise HTTPException(503, "Skill bundle is unavailable") from exc
    try:
        with ZipFile(BytesIO(raw)) as archive:
            manifest = json.loads(archive.read("research-workbench/skill-manifest.json").decode("utf-8"))
    except (BadZipFile, KeyError, UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(503, "Skill bundle is unavailable") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("content_sha256"), str):
        raise HTTPException(503, "Skill bundle is unavailable")
    return raw, manifest, hashlib.sha256(raw).hexdigest()


def skill_router():
    api = APIRouter(prefix="/skill")

    @api.get("/version")
    def skill_version():
        raw, manifest, archive_sha = _read_skill_archive()
        return {
            "sdk_version": str(manifest.get("sdk_version", "0.0.0")),
            "content_sha256": manifest["content_sha256"],
            "archive_sha256": archive_sha,
            "archive_size": len(raw),
            "download_path": "/api/skill/package",
        }

    @api.get("/package")
    def skill_package():
        raw, _, archive_sha = _read_skill_archive()
        return Response(raw, media_type="application/zip", headers={
            "Content-Disposition": 'attachment; filename="research-workbench-skill.zip"',
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
            "X-Skill-Sha256": archive_sha,
        })

    return api
