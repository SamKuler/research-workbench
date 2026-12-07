"""Project-scoped search over current resource metadata and document text."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import case, func, literal, or_, select, union_all

from . import db
from .access import Principal, authorize

SearchKind = Literal["document", "reference", "result", "task", "milestone", "run"]


def joined_text(*columns):
    value = func.coalesce(columns[0], "")
    for column in columns[1:]:
        value = value + literal(" ") + func.coalesce(column, "")
    return value


def search_query(project_id, query, kind=None):
    document_text = func.json_tree(db.documents.c.content).table_valued("key", "value", "type")
    body = select(func.group_concat(document_text.c.value, " ")).where(
        document_text.c.key == "text", document_text.c.type == "text",
    ).correlate(db.documents).scalar_subquery()
    resources = {
        "document": (db.documents, db.documents.c.title, case((db.documents.c.kind == "doc", body), else_="")),
        "reference": (db.references, db.references.c.title, joined_text(
            db.references.c.authors, db.references.c.venue, db.references.c.doi,
            db.references.c.notes, db.references.c.url,
        )),
        "result": (db.results, db.results.c.title, joined_text(db.results.c.key, db.results.c.kind, db.results.c.status)),
        "task": (db.tasks, db.tasks.c.title, joined_text(db.tasks.c.description, db.tasks.c.agent_instructions)),
        "milestone": (db.milestones, db.milestones.c.title, joined_text(db.milestones.c.description, db.milestones.c.deliverable)),
        "run": (db.runs, db.runs.c.name, joined_text(db.runs.c.stage, db.runs.c.status)),
    }
    queries = []
    # LIKE metacharacters represent literal user text, never wildcard instructions.
    pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    for resource_kind, (resource, title, content) in resources.items():
        if kind and resource_kind != kind:
            continue
        text = func.coalesce(content, "")
        title_match = title.ilike(pattern, escape="\\")
        query_select = select(
            literal(resource_kind).label("kind"), resource.c.id, title.label("title"),
            func.substr(text, func.max(1, func.instr(func.lower(text), query.lower()) - 50), 200).label("excerpt"),
            (resource.c.kind if resource_kind == "document" else literal(None)).label("document_kind"),
            (resource.c.archived_at if resource_kind == "document" else literal(None)).label("archived_at"),
            case((title_match, 0), else_=1).label("rank"),
        ).where(resource.c.project_id == str(project_id), or_(title_match, text.ilike(pattern, escape="\\")))
        if "deleted_at" in resource.c:
            query_select = query_select.where(resource.c.deleted_at.is_(None))
        if resource_kind == "result":
            history = db.results.alias("search_result_history")
            query_select = query_select.where(resource.c.revision == select(func.max(history.c.revision)).where(
                history.c.id == resource.c.id, history.c.project_id == resource.c.project_id,
            ).correlate(resource).scalar_subquery())
        queries.append(query_select)
    matches = union_all(*queries).subquery()
    return select(matches).order_by(matches.c.rank, func.lower(matches.c.title), matches.c.kind, matches.c.id)


def router(engine):
    api = APIRouter()

    @api.get("/search")
    def search(
        project_id: UUID, actor: Principal, q: str = Query(min_length=1, max_length=200),
        kind: SearchKind | None = None, limit: int = Query(default=20, ge=1, le=50),
        offset: int = Query(default=0, ge=0),
    ):
        with engine.connect() as conn:
            authorize(conn, actor, project_id)
            query = q.strip()
            if not query:
                return {"items": [], "has_more": False}
            rows = db.fetch(conn, search_query(project_id, query, kind).limit(limit + 1).offset(offset))
        items = []
        for row in rows[:limit]:
            resource_kind = row["kind"]
            segment = {
                "document": f'materials/{row["document_kind"]}', "reference": "references",
                "result": "results", "task": "tasks", "milestone": "roadmap", "run": "runs",
            }[resource_kind]
            items.append({
                "kind": resource_kind, "id": row["id"], "title": row["title"],
                "excerpt": " ".join(row["excerpt"].split()),
                "path": f'/projects/{project_id}/{segment}/{row["id"]}',
                "document_kind": row["document_kind"], "archived_at": row["archived_at"],
            })
        return {"items": items, "has_more": len(rows) > limit}

    return api
