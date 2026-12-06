from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field
from sqlalchemy import select

from . import db
from .access import Principal, authorize
from .documents import snapshot
from .schemas import Input

TrashKind = Literal['task', 'reference', 'expense', 'document', 'milestone', 'experiment']
RESOURCES = {
    'experiment': (db.experiments, 'tasks:write'),
    'milestone': (db.milestones, 'tasks:write'),
    'task': (db.tasks, 'tasks:write'),
    'reference': (db.references, 'documents:write'),
    'expense': (db.expenses, 'tasks:write'),
    'document': (db.documents, 'documents:write'),
}
DeletionStamp = Annotated[str, Field(min_length=1, max_length=64)]


class Restore(Input):
    deleted_at: DeletionStamp


def router(engine):
    api = APIRouter()

    def selected(conn, actor, kind, resource_id, stamp, *, purge=False):
        table, permission = RESOURCES[kind]
        row = db.get(conn, table, resource_id, include_deleted=True)
        authorize(conn, actor, row['project_id'], 'project:manage' if purge else permission)
        if row['deleted_at'] is None or row['deleted_at'] != stamp:
            raise HTTPException(409, 'Trash entry has changed; refresh the recycle bin')
        return table, row

    @api.get('/trash')
    def list_trash(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            authorize(conn, actor, project_id)
            entries = []
            for kind, (table, _) in RESOURCES.items():
                columns = [table.c.id, table.c.title, table.c.deleted_at]
                if kind == 'document':
                    columns.append(table.c.kind)
                for row in db.fetch(conn, select(*columns).where(
                    table.c.project_id == str(project_id), table.c.deleted_at.is_not(None),
                )):
                    item = {key: row[key] for key in ('id', 'title', 'deleted_at')}
                    item['kind'] = kind
                    if kind == 'document':
                        item['document_kind'] = row['kind']
                    entries.append(item)
            return sorted(entries, key=lambda item: (item['deleted_at'], item['id']), reverse=True)

    @api.post('/trash/{kind}/{resource_id}/restore', status_code=204)
    def restore(kind: TrashKind, resource_id: UUID, payload: Restore, actor: Principal):
        with db.write_transaction(engine) as conn:
            table, row = selected(conn, actor, kind, resource_id, payload.deleted_at)
            if kind == 'experiment' and row['parent_id'] is not None:
                parent = db.get(conn, db.experiments, row['parent_id'], include_deleted=True)
                if parent['deleted_at'] is not None:
                    raise HTTPException(409, 'Restore the parent experiment first')
            changes = {'deleted_at': None, 'updated_at': db.now()}
            if 'version' in table.c:
                changes['version'] = row['version'] + 1
            restored = db.update(conn, table, resource_id, changes)
            if kind == 'document':
                snapshot(conn, restored, actor)
        return Response(status_code=204)

    @api.delete('/trash/{kind}/{resource_id}', status_code=204)
    def purge(kind: TrashKind, resource_id: UUID, actor: Principal,
              deleted_at: Annotated[str, Query(min_length=1, max_length=64)]):
        with db.write_transaction(engine) as conn:
            table, row = selected(conn, actor, kind, resource_id, deleted_at, purge=True)
            if kind == 'experiment':
                if conn.scalar(select(db.experiments.c.id).where(db.experiments.c.parent_id == str(resource_id)).limit(1)):
                    raise HTTPException(409, 'Remove sub-experiments from the recycle bin first')
                conn.execute(db.runs.update().where(db.runs.c.experiment_id == str(resource_id)).values(experiment_id=None))
            if kind in {'task', 'milestone'}:
                column = db.experiments.c.task_id if kind == 'task' else db.experiments.c.milestone_id
                conn.execute(db.experiments.update().where(column == str(resource_id)).values({
                    column.name: None, 'version': db.experiments.c.version + 1, 'updated_at': db.now(),
                }))
            if kind == 'task':
                conn.execute(db.runs.update().where(db.runs.c.task_id == str(resource_id)).values(task_id=None))
            if kind == 'milestone':
                conn.execute(db.tasks.update().where(db.tasks.c.milestone_id == str(resource_id)).values(milestone_id=None, version=db.tasks.c.version + 1, updated_at=db.now()))
            if kind == 'document':
                conn.execute(db.document_comments.delete().where(db.document_comments.c.document_id == str(resource_id)))
                conn.execute(db.document_versions.delete().where(db.document_versions.c.document_id == str(resource_id)))
            conn.execute(db.project_pins.delete().where(
                db.project_pins.c.kind == kind, db.project_pins.c.resource_id == str(resource_id),
            ))
            conn.execute(table.delete().where(table.c.id == str(resource_id)))
        return Response(status_code=204)

    return api
