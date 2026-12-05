from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field, StrictBool, StringConstraints, model_validator
from sqlalchemy import select

from . import db, notifications
from .access import Principal, authorize, effective_permissions
from .documents import get_version
from .schemas import Input

Version = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]


class TextAnchor(Input):
    kind: Literal["text"]
    quote: Annotated[str, StringConstraints(min_length=1, max_length=100000)]


class SlideAnchor(Input):
    kind: Literal["slide"]
    slide_id: Annotated[str, StringConstraints(min_length=1, max_length=300)]


Anchor = Annotated[TextAnchor | SlideAnchor, Field(discriminator="kind")]


class CommentCreate(Input):
    body: Body
    parent_id: UUID | None = None
    document_version: Version
    anchor: Anchor | None = None


class CommentPatch(Input):
    nonnull = ("body", "resolved")
    version: Version
    body: Body | None = None
    resolved: StrictBool | None = None

    @model_validator(mode="after")
    def has_change(self):
        if not self.model_fields_set.intersection({"body", "resolved"}):
            raise ValueError("Supply body or resolved")
        return self


def document_text(node):
    """Read editor text nodes, preserving inline marks and block boundaries."""
    if not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return node.get("text", "") if isinstance(node.get("text"), str) else ""
    if node.get("type") == "hardBreak":
        return "\n"
    children = node.get("content")
    value = "".join(document_text(child) for child in children) if isinstance(children, list) else ""
    if node.get("type") in {"paragraph", "heading", "codeBlock"}:
        value += "\n"
    return value


def validate_anchor(document, snapshot, anchor):
    if anchor is None:
        return
    content = snapshot["content"]
    if isinstance(anchor, TextAnchor):
        valid = document["kind"] == "doc" and bool(anchor.quote.strip()) and (
            anchor.quote in document_text(content)
        )
    else:
        slides = content.get("slides", []) if isinstance(content, dict) else []
        valid = document["kind"] == "deck" and isinstance(slides, list) and any(
            isinstance(slide, dict) and slide.get("id") == anchor.slide_id for slide in slides
        )
    if not valid:
        raise HTTPException(422, "Anchor does not belong to this document version")


def capabilities(conn, actor, role, document, comment):
    writable = document["archived_at"] is None and "documents:write" in effective_permissions(conn, actor, role)
    owns = (comment["actor_token_id"] == actor.token["id"] if actor.token else
            comment["actor_user_id"] == actor.user["id"])
    return {
        "can_edit": writable and comment["deleted_at"] is None and (owns or role == "owner"),
        "can_resolve": writable and comment["parent_id"] is None,
    }


def public_comment(conn, actor, role, document, comment):
    return {key: value for key, value in comment.items() if key not in {
        "actor_user_id", "actor_token_id",
    }} | capabilities(conn, actor, role, document, comment)


def router(engine):
    api = APIRouter()
    comments = db.document_comments

    def access(conn, actor, document_id, *, write=False):
        document = db.get(conn, db.documents, document_id)
        role = authorize(conn, actor, document["project_id"], "documents:write" if write else "read")
        if write and document["archived_at"] is not None:
            raise HTTPException(409, "Unarchive the document before commenting")
        return document, role

    def get_comment(conn, document_id, comment_id):
        row = conn.execute(select(comments).where(
            comments.c.id == str(comment_id), comments.c.document_id == str(document_id),
        )).mappings().first()
        if row is None:
            raise HTTPException(404, "Comment not found")
        return dict(row)

    def check_version(comment, version):
        if comment["version"] != version:
            raise HTTPException(409, "Comment version has changed")

    @api.get("/documents/{document_id}/comments")
    def list_comments(document_id: UUID, actor: Principal, include_resolved: bool = True):
        with engine.connect() as conn:
            document, role = access(conn, actor, document_id)
            query = select(comments).where(comments.c.document_id == str(document_id))
            if not include_resolved:
                open_roots = select(comments.c.id).where(
                    comments.c.document_id == str(document_id),
                    comments.c.parent_id.is_(None), comments.c.resolved_at.is_(None),
                )
                query = query.where(comments.c.id.in_(open_roots) | comments.c.parent_id.in_(open_roots))
            return [public_comment(conn, actor, role, document, row) for row in db.fetch(
                conn, query.order_by(comments.c.created_at, comments.c.id),
            )]

    @api.post("/documents/{document_id}/comments")
    def create_comment(document_id: UUID, payload: CommentCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            document, role = access(conn, actor, document_id, write=True)
            source = get_version(conn, document_id, payload.document_version)
            fields = payload.values()
            if payload.parent_id is not None:
                parent = get_comment(conn, document_id, payload.parent_id)
                if parent["parent_id"] is not None:
                    raise HTTPException(422, "Replies must belong to a root comment")
                fields.update(document_version=parent["document_version"], anchor=parent["anchor"])
            else:
                validate_anchor(document, source, payload.anchor)
            timestamp = db.now()
            comment = db.create(
                conn, comments, id=db.new_id(), document_id=str(document_id),
                **fields, **actor.run_owner_fields(),
                author_name=actor.token["name"] if actor.token else actor.user["display_name"],
                created_at=timestamp, updated_at=timestamp, version=1,
            )
            notifications.comment_changed(conn, document, comment, actor)
            return public_comment(conn, actor, role, document, comment)

    @api.patch("/documents/{document_id}/comments/{comment_id}")
    def edit_comment(document_id: UUID, comment_id: UUID, payload: CommentPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            document, role = access(conn, actor, document_id, write=True)
            comment = get_comment(conn, document_id, comment_id)
            check_version(comment, payload.version)
            allowed = capabilities(conn, actor, role, document, comment)
            changes = {}
            if payload.body is not None:
                if not allowed["can_edit"]:
                    raise HTTPException(403, "Only the author or owner can edit this comment")
                changes["body"] = payload.body
            if payload.resolved is not None:
                if not allowed["can_resolve"]:
                    raise HTTPException(422, "Only root comments can be resolved")
                changes["resolved_at"] = (comment["resolved_at"] or db.now()) if payload.resolved else None
            changes.update(version=comment["version"] + 1, updated_at=db.now())
            saved = db.update(conn, comments, comment_id, changes)
            if payload.body is not None:
                notifications.comment_changed(conn, document, saved, actor, previous_body=comment["body"])
            return public_comment(conn, actor, role, document, saved)

    @api.delete("/documents/{document_id}/comments/{comment_id}", status_code=204)
    def delete_comment(document_id: UUID, comment_id: UUID, actor: Principal,
                       version: Annotated[int, Query(ge=1, le=2**63 - 1)]):
        with db.write_transaction(engine) as conn:
            document, role = access(conn, actor, document_id, write=True)
            comment = get_comment(conn, document_id, comment_id)
            check_version(comment, version)
            if not capabilities(conn, actor, role, document, comment)["can_edit"]:
                raise HTTPException(403, "Only the author or owner can delete this comment")
            timestamp = db.now()
            db.update(conn, comments, comment_id, {
                "body": "", "deleted_at": timestamp, "updated_at": timestamp,
                "version": comment["version"] + 1,
            })
        return Response(status_code=204)

    return api
