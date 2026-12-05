from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import and_, func, literal, or_, select, union_all

from . import db
from .access import Principal, authorize
from .schemas import Input

PinKind = Literal["document", "reference", "result", "task", "milestone"]
RESOURCES = {
    "document": db.documents,
    "reference": db.references,
    "result": db.results,
    "task": db.tasks,
    "milestone": db.milestones,
}


class PinPut(Input):
    pinned: bool


def pinned_at(resource, kind: PinKind):
    pins = db.project_pins
    return select(pins.c.pinned_at).where(
        pins.c.kind == kind, pins.c.resource_id == resource.c.id,
        pins.c.project_id == resource.c.project_id,
    ).correlate(resource).scalar_subquery()


def pin_details(conn, project_id):
    pins = db.project_pins
    queries = []
    for kind, resource in RESOURCES.items():
        query = select(
            pins.c.kind, pins.c.resource_id, pins.c.pinned_at, resource.c.title,
            (resource.c.kind if kind in {"document", "result"} else literal(None)).label("resource_kind"),
            (resource.c.revision if kind == "result" else resource.c.version if "version" in resource.c else literal(None)).label("version"),
            (resource.c.status if "status" in resource.c else literal(None)).label("status"),
            (resource.c.archived_at if kind == "document" else literal(None)).label("archived_at"),
        ).select_from(pins.join(resource, and_(
            pins.c.resource_id == resource.c.id, pins.c.project_id == resource.c.project_id,
        ))).where(pins.c.project_id == str(project_id), pins.c.kind == kind)
        if "deleted_at" in resource.c:
            query = query.where(resource.c.deleted_at.is_(None))
        if kind == "result":
            history = resource.alias("pin_result_history")
            latest = select(func.max(history.c.revision)).where(
                history.c.id == pins.c.resource_id, history.c.project_id == pins.c.project_id,
            ).correlate(pins).scalar_subquery()
            query = query.where(resource.c.revision == latest)
        queries.append(query)
    summaries = union_all(*queries).subquery()
    return db.fetch(conn, select(summaries).order_by(
        summaries.c.pinned_at.desc(), summaries.c.kind, summaries.c.resource_id,
    ))


def router(engine):
    api = APIRouter()
    pins = db.project_pins

    @api.get("/pins")
    def list_pins(project_id: UUID, actor: Principal, include_details: bool = False):
        with engine.connect() as conn:
            authorize(conn, actor, project_id)
            if include_details:
                return pin_details(conn, project_id)
            visible = []
            for kind, resource in RESOURCES.items():
                exists = select(resource.c.id).where(
                    resource.c.id == pins.c.resource_id,
                    resource.c.project_id == pins.c.project_id,
                )
                if "deleted_at" in resource.c:
                    exists = exists.where(resource.c.deleted_at.is_(None))
                visible.append(and_(pins.c.kind == kind, exists.exists()))
            return db.fetch(conn, select(pins.c.kind, pins.c.resource_id, pins.c.pinned_at).where(
                pins.c.project_id == str(project_id), or_(*visible),
            ).order_by(pins.c.pinned_at.desc(), pins.c.kind, pins.c.resource_id))

    @api.put("/pins/{kind}/{resource_id}")
    def set_pin(kind: PinKind, resource_id: UUID, payload: PinPut, actor: Principal):
        with db.write_transaction(engine) as conn:
            resource = db.get(conn, RESOURCES[kind], resource_id)
            role = authorize(conn, actor, resource["project_id"])
            if actor.user is None or role not in {"owner", "editor"}:
                raise HTTPException(403, "Only project editors can change shared pins")
            identity = and_(pins.c.kind == kind, pins.c.resource_id == str(resource_id))
            previous = conn.execute(select(pins).where(identity)).mappings().first()
            timestamp = None
            if payload.pinned:
                if previous is not None and previous["project_id"] == resource["project_id"]:
                    timestamp = previous["pinned_at"]
                else:
                    timestamp = db.now()
                    values = {"project_id": resource["project_id"], "pinned_at": timestamp}
                    if previous is None:
                        conn.execute(pins.insert().values(kind=kind, resource_id=str(resource_id), **values))
                    else:
                        conn.execute(pins.update().where(identity).values(**values))
            else:
                conn.execute(pins.delete().where(identity, pins.c.project_id == resource["project_id"]))
            return {"kind": kind, "resource_id": str(resource_id), "pinned_at": timestamp}

    return api
