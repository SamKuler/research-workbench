from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from . import db
from .access import Principal, authorize, scope
from .schemas import ReferenceCreate, ReferencePut


def router(engine):
    api = APIRouter()
    references = db.references

    @api.get("/references")
    def list_references(actor: Principal, project_id: UUID | None = None):
        query = select(references).where(references.c.deleted_at.is_(None)).order_by(references.c.updated_at.desc(), references.c.id)
        with engine.connect() as conn:
            return db.fetch(conn, scope(conn, actor, query, references.c.project_id, project_id))

    @api.post("/references")
    def create_reference(payload: ReferenceCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "documents:write")
            db.get(conn, db.projects, payload.project_id)
            timestamp = db.now()
            return db.create(conn, references, id=db.new_id(), **payload.values(), version=1,
                             created_at=timestamp, updated_at=timestamp)

    @api.get("/references/{reference_id}")
    def read_reference(reference_id: UUID, actor: Principal):
        with engine.connect() as conn:
            reference = db.get(conn, references, reference_id)
            authorize(conn, actor, reference["project_id"])
            return reference

    @api.put("/references/{reference_id}")
    def save_reference(reference_id: UUID, payload: ReferencePut, actor: Principal):
        with db.write_transaction(engine) as conn:
            reference = db.get(conn, references, reference_id)
            authorize(conn, actor, reference["project_id"], "documents:write")
            if reference["version"] != payload.version:
                raise HTTPException(409, "Reference version has changed")
            changes = payload.values(patch=True)
            changes.update(version=reference["version"] + 1, updated_at=db.now())
            return db.update(conn, references, reference_id, changes)

    @api.delete("/references/{reference_id}", status_code=204)
    def delete_reference(reference_id: UUID, actor: Principal):
        with db.write_transaction(engine) as conn:
            reference = db.get(conn, references, reference_id)
            authorize(conn, actor, reference["project_id"], "documents:write")
            conn.execute(references.update().where(references.c.id == str(reference_id)).values(deleted_at=db.now(), updated_at=db.now(), version=reference["version"] + 1))
        return Response(status_code=204)

    return api
