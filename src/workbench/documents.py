from json import dumps
from uuid import UUID
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select

from . import db
from .citations import bibliography, citations
from .access import Principal, authorize, scope
from .schemas import DocumentArchive, DocumentCreate, DocumentPatch, DocumentPut, DocumentRestore, Kind

DEFAULT_CONTENT = {
    "doc": {"type": "doc", "content": [{"type": "paragraph"}]},
    "deck": {},
}
SUMMARY_COLUMNS = tuple(column for column in db.documents.columns if column.name != "content")


def snapshot(conn, document, actor, restored_from=None):
    conn.execute(db.document_versions.insert().values(
        document_id=document["id"], version=document["version"], title=document["title"],
        content=document["content"], created_at=document["updated_at"],
        actor_name=actor.token["name"] if actor.token else actor.user["display_name"],
        restored_from=restored_from,
    ))


def get_version(conn, document_id, version):
    history = db.document_versions
    row = conn.execute(select(history).where(
        history.c.document_id == str(document_id), history.c.version == version,
    )).mappings().first()
    if row is None:
        raise HTTPException(404, "Document version not found")
    return dict(row)


def router(engine):
    api = APIRouter()
    documents = db.documents

    @api.get("/documents")
    def list_documents(
        actor: Principal, project_id: UUID | None = None, kind: Kind | None = None,
        include_archived: bool = False, include_content: bool = True,
        limit: Annotated[int | None, Query(ge=1, le=1000)] = None,
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    ):
        columns = tuple(documents.columns) if include_content else SUMMARY_COLUMNS
        query = select(*columns).where(documents.c.deleted_at.is_(None)).order_by(
            documents.c.updated_at.desc(), documents.c.id.desc(),
        )
        if not include_archived:
            query = query.where(documents.c.archived_at.is_(None))
        if kind is not None:
            query = query.where(documents.c.kind == kind)
        with engine.connect() as conn:
            visible = scope(conn, actor, query, documents.c.project_id, project_id)
            return db.fetch(conn, visible.limit(limit).offset(offset))

    @api.post("/documents")
    def create_document(payload: DocumentCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "documents:write")
            db.get(conn, db.projects, payload.project_id)
            content = (payload.content if "content" in payload.model_fields_set
                       else DEFAULT_CONTENT[payload.kind])
            document = db.create(
                conn, documents, id=db.new_id(), project_id=str(payload.project_id),
                title=payload.title, kind=payload.kind, content=content,
                version=1, updated_at=db.now(),
            )
            snapshot(conn, document, actor)
            return document

    @api.get("/documents/{document_id}")
    def read_document(document_id: UUID, actor: Principal):
        with engine.connect() as conn:
            doc = db.get(conn, documents, document_id)
            authorize(conn, actor, doc["project_id"])
            return doc

    @api.get("/documents/{document_id}/bibliography")
    def document_bibliography(document_id: UUID, actor: Principal):
        with engine.connect() as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"])
            return bibliography(document["content"])

    @api.get("/references/{reference_id}/usages")
    def reference_usages(reference_id: UUID, actor: Principal):
        with engine.connect() as conn:
            reference = db.get(conn, db.references, reference_id)
            authorize(conn, actor, reference["project_id"])
            rows = db.fetch(conn, select(documents).where(
                documents.c.project_id == reference["project_id"], documents.c.deleted_at.is_(None),
            ).order_by(documents.c.updated_at.desc()))
            usages = []
            for document in rows:
                matches = [item for item in citations(document["content"]) if item["referenceId"] == str(reference_id)]
                if matches:
                    usages.append({"document_id": document["id"], "title": document["title"],
                        "kind": document["kind"], "version": document["version"],
                        "archived": document["archived_at"] is not None, "count": len(matches),
                        "citation_versions": sorted({item["snapshot"]["version"] for item in matches})})
            return usages

    @api.get("/documents/{document_id}/versions")
    def list_versions(document_id: UUID, actor: Principal):
        with engine.connect() as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"])
            history = db.document_versions
            return db.fetch(conn, select(
                history.c.version, history.c.title, history.c.created_at,
                history.c.actor_name, history.c.restored_from,
            ).where(history.c.document_id == str(document_id)).order_by(history.c.version.desc()))

    @api.get("/documents/{document_id}/versions/{version}")
    def read_version(document_id: UUID, version: int, actor: Principal):
        with engine.connect() as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"])
            return {**get_version(conn, document_id, version), "kind": document["kind"]}

    @api.put("/documents/{document_id}")
    def save_document(document_id: UUID, payload: DocumentPut, actor: Principal):
        with db.write_transaction(engine) as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"], "documents:write")
            if document["version"] != payload.version:
                raise HTTPException(409, "Document version has changed")
            if document["archived_at"] is not None:
                raise HTTPException(409, "Unarchive the document before editing")
            title = payload.title if payload.title is not None else document["title"]
            if title == document["title"] and (
                dumps(payload.content, sort_keys=True) == dumps(document["content"], sort_keys=True)
            ):
                return document
            saved = db.update(conn, documents, document_id, {
                "title": title, "content": payload.content, "version": document["version"] + 1,
                "updated_at": db.now(),
            })
            snapshot(conn, saved, actor)
            return saved

    @api.patch("/documents/{document_id}")
    def rename_document(document_id: UUID, payload: DocumentPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"], "documents:write")
            if document["version"] != payload.version:
                raise HTTPException(409, "Document version has changed")
            if document["archived_at"] is not None:
                raise HTTPException(409, "Unarchive the document before renaming")
            if payload.title == document["title"]:
                return document
            saved = db.update(conn, documents, document_id, {
                "title": payload.title, "version": document["version"] + 1,
                "updated_at": db.now(),
            })
            snapshot(conn, saved, actor)
            return saved

    @api.post("/documents/{document_id}/restore")
    def restore_document(document_id: UUID, payload: DocumentRestore, actor: Principal):
        with db.write_transaction(engine) as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"], "documents:write")
            if document["version"] != payload.version:
                raise HTTPException(409, "Document version has changed")
            if document["archived_at"] is not None:
                raise HTTPException(409, "Unarchive the document before restoring a version")
            source = get_version(conn, document_id, payload.source_version)
            restored = db.update(conn, documents, document_id, {
                "title": source["title"], "content": source["content"],
                "version": document["version"] + 1, "updated_at": db.now(),
            })
            snapshot(conn, restored, actor, restored_from=payload.source_version)
            return restored

    @api.delete("/documents/{document_id}", status_code=204)
    def delete_document(document_id: UUID, actor: Principal, version: Annotated[int, Query(ge=1)]):
        with db.write_transaction(engine) as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"], "documents:write")
            if document["version"] != version:
                raise HTTPException(409, "Document version has changed")
            timestamp = db.now()
            conn.execute(documents.update().where(documents.c.id == str(document_id)).values(
                deleted_at=timestamp, updated_at=timestamp, version=version + 1,
            ))
            snapshot(conn, db.get(conn, documents, document_id, include_deleted=True), actor)
        return Response(status_code=204)

    @api.patch("/documents/{document_id}/archive")
    def archive_document(document_id: UUID, payload: DocumentArchive, actor: Principal):
        with db.write_transaction(engine) as conn:
            document = db.get(conn, documents, document_id)
            authorize(conn, actor, document["project_id"], "documents:write")
            if document["version"] != payload.version:
                raise HTTPException(409, "Document version has changed")
            if (document["archived_at"] is not None) == payload.archived:
                return document
            timestamp = db.now()
            saved = db.update(conn, documents, document_id, {
                "archived_at": timestamp if payload.archived else None,
                "version": document["version"] + 1, "updated_at": timestamp,
            })
            snapshot(conn, saved, actor)
            return saved

    return api
