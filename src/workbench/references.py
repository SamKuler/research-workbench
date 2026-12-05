from uuid import UUID
from typing import Annotated, Literal

from pydantic import Field

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from . import db
from .access import Principal, authorize, scope
from .schemas import Input, ReadingStatus, ReferenceCreate, ReferencePut
from .reference_formats import export_bibliography, normalize_doi, parse_bibliography


class ImportPreview(Input):
    project_id: UUID
    format: Literal["bibtex", "ris"]
    content: Annotated[str, Field(min_length=1, max_length=5_000_000)]


class ImportDecision(Input):
    index: Annotated[int, Field(ge=0)]
    action: Literal["skip", "create", "update"] = "skip"
    reference_id: UUID | None = None
    version: Annotated[int, Field(strict=True, ge=1)] | None = None


class ImportCommit(ImportPreview):
    decisions: Annotated[list[ImportDecision], Field(max_length=1000)] = []


class BatchItem(Input):
    id: UUID
    version: Annotated[int, Field(strict=True, ge=1)]


class ReferenceBatch(Input):
    project_id: UUID
    items: Annotated[list[BatchItem], Field(min_length=1, max_length=1000)]
    action: Literal["trash", "reading_status"]
    reading_status: ReadingStatus | None = None


def duplicate_references(conn, project_id, doi):
    if not doi:
        return []
    return db.fetch(conn, select(db.references).where(
        db.references.c.project_id == str(project_id), db.references.c.deleted_at.is_(None),
        db.references.c.doi_normalized == doi))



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
            return db.create(conn, references, id=db.new_id(), **payload.values(), doi_normalized=normalize_doi(payload.doi), version=1,
                             created_at=timestamp, updated_at=timestamp)

    @api.post("/references/import/preview")
    def preview_import(payload: ImportPreview, actor: Principal):
        with engine.connect() as conn:
            authorize(conn, actor, payload.project_id, "documents:write")
            db.get(conn, db.projects, payload.project_id)
            entries, warnings = parse_bibliography(payload.content, payload.format, str(payload.project_id))
            seen = {}
            for entry in entries:
                doi = entry["doi_normalized"]
                entry["duplicates"] = duplicate_references(conn, payload.project_id, doi)
                entry["duplicate_indices"] = list(seen.get(doi, [])) if doi else []
                if doi:
                    seen.setdefault(doi, []).append(entry["index"])
            return {"entries": entries, "warnings": warnings}

    @api.post("/references/import")
    def import_references(payload: ImportCommit, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "documents:write")
            db.get(conn, db.projects, payload.project_id)
            entries, warnings = parse_bibliography(payload.content, payload.format, str(payload.project_id))
            choices = {item.index: item for item in payload.decisions}
            if len(choices) != len(payload.decisions) or any(index >= len(entries) for index in choices):
                raise HTTPException(422, "导入决策包含重复或无效的条目序号")
            results = []
            for entry in entries:
                index = entry["index"]
                duplicates = duplicate_references(conn, payload.project_id, entry["doi_normalized"])
                decision = choices.get(index)
                action = decision.action if decision else ("skip" if duplicates or entry["error"] else "create")
                result = {"index": index, "title": entry["fields"]["title"]}
                if action == "skip":
                    results.append({**result, "status": "skipped"})
                    continue
                if entry["error"]:
                    results.append({**result, "status": "error", "detail": entry["error"]})
                    continue
                if action == "create" and duplicates:
                    results.append({**result, "status": "conflict", "detail": "相同 DOI 已存在，请重新预览并选择更新或跳过"})
                    continue
                fields = {**entry["fields"], "bibliography": entry["bibliography"],
                          "doi_normalized": entry["doi_normalized"], "updated_at": db.now()}
                if action == "update":
                    match = next((item for item in duplicates if item["id"] == str(decision.reference_id)), None)
                    if not match or match["version"] != decision.version:
                        results.append({**result, "status": "conflict", "detail": "重复文献或版本已变化，请重新预览"})
                        continue
                    # Import replaces bibliographic fields; project reading work stays attached to its UUID.
                    fields.pop("notes")
                    fields.pop("reading_status")
                    fields["version"] = match["version"] + 1
                    saved = db.update(conn, references, match["id"], fields)
                    results.append({**result, "status": "updated", "reference": saved})
                else:
                    saved = db.create(conn, references, id=db.new_id(), project_id=str(payload.project_id),
                                      **fields, version=1, created_at=fields["updated_at"])
                    results.append({**result, "status": "created", "reference": saved})
            return {"results": results, "warnings": warnings}

    @api.get("/references/export")
    def export_references(actor: Principal, project_id: UUID, format: Literal["bibtex", "ris"], ids: str | None = None):
        with engine.connect() as conn:
            authorize(conn, actor, project_id)
            db.get(conn, db.projects, project_id)
            query = select(references).where(references.c.project_id == str(project_id), references.c.deleted_at.is_(None))
            if ids is not None:
                try:
                    selected = {str(UUID(value)) for value in ids.split(",") if value}
                except ValueError as exc:
                    raise HTTPException(422, "文献 ID 无效") from exc
                query = query.where(references.c.id.in_(selected))
            entries = db.fetch(conn, query.order_by(references.c.created_at, references.c.id))
            if ids is not None and len(entries) != len(selected):
                raise HTTPException(404, "部分文献已移除或属于其他项目，请刷新后重试")
            extension = "bib" if format == "bibtex" else "ris"
            return Response(export_bibliography(entries, format), media_type="text/plain; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="references.{extension}"'})

    @api.post("/references/batch")
    def batch_references(payload: ReferenceBatch, actor: Principal):
        if payload.action == "reading_status" and payload.reading_status is None:
            raise HTTPException(422, "请选择阅读状态")
        if len({item.id for item in payload.items}) != len(payload.items):
            raise HTTPException(422, "批量操作包含重复文献")
        results = []
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "documents:write")
            db.get(conn, db.projects, payload.project_id)
            for item in payload.items:
                try:
                    reference = db.get(conn, references, item.id)
                    if reference["project_id"] != str(payload.project_id):
                        raise HTTPException(404, "文献不存在于当前项目")
                    if reference["version"] != item.version:
                        raise HTTPException(409, "文献已更新，请刷新后重试")
                    changes = {"updated_at": db.now(), "version": reference["version"] + 1}
                    if payload.action == "trash":
                        changes["deleted_at"] = changes["updated_at"]
                        conn.execute(references.update().where(references.c.id == str(item.id)).values(**changes))
                        results.append({"id": str(item.id), "status": "trashed"})
                    else:
                        changes["reading_status"] = payload.reading_status
                        saved = db.update(conn, references, item.id, changes)
                        results.append({"id": str(item.id), "status": "updated", "reference": saved})
                except HTTPException as exc:
                    results.append({"id": str(item.id), "status": "conflict" if exc.status_code == 409 else "error", "detail": exc.detail})
        return {"results": results}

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
            if "doi" in changes:
                changes["doi_normalized"] = normalize_doi(changes["doi"])
            changes.update(version=reference["version"] + 1, updated_at=db.now())
            return db.update(conn, references, reference_id, changes)

    @api.delete("/references/{reference_id}", status_code=204)
    def delete_reference(reference_id: UUID, actor: Principal, version: int | None = None):
        with db.write_transaction(engine) as conn:
            reference = db.get(conn, references, reference_id)
            authorize(conn, actor, reference["project_id"], "documents:write")
            if version is not None and reference["version"] != version:
                raise HTTPException(409, "Reference version has changed")
            conn.execute(references.update().where(references.c.id == str(reference_id)).values(deleted_at=db.now(), updated_at=db.now(), version=reference["version"] + 1))
        return Response(status_code=204)

    return api
