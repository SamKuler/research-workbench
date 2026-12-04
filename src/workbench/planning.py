from collections import Counter, defaultdict
from datetime import datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import and_, func, select

from . import db
from .access import Principal, authorize
from .schemas import MilestoneCreate, MilestonePatch


def validate_task_milestone(conn, project_id, milestone_id):
    if milestone_id is None:
        return
    milestone = db.get(conn, db.milestones, milestone_id)
    if milestone['project_id'] != str(project_id):
        raise HTTPException(404, 'Milestone not found in this project')


def public_milestone(row, statuses):
    total = sum(statuses.values())
    done = statuses.get('done', 0)
    running = statuses.get('running', 0) + statuses.get('queued', 0)
    failed = statuses.get('failed', 0)
    status = 'done' if total and done == total else 'running' if done or running or failed else 'todo'
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    return {**row, 'status': status, 'overdue': bool(row['due_date'] and row['due_date'] < today and status != 'done'),
            'progress': {'total': total, 'done': done, 'running': running, 'failed': failed,
                         'percent': round(done / total * 100, 1) if total else None}}


def task_statuses(conn, milestone_ids):
    counts = defaultdict(Counter)
    if milestone_ids:
        for milestone_id, status, count in conn.execute(select(
            db.tasks.c.milestone_id, db.tasks.c.status, func.count(),
        ).where(db.tasks.c.milestone_id.in_(milestone_ids), db.tasks.c.deleted_at.is_(None))
          .group_by(db.tasks.c.milestone_id, db.tasks.c.status)):
            counts[milestone_id][status] = count
    return counts


def router(engine):
    api = APIRouter()
    milestones, tasks, runs, results = db.milestones, db.tasks, db.runs, db.results

    def enriched(conn, row):
        return public_milestone(row, task_statuses(conn, [row['id']])[row['id']])

    @api.get('/milestones')
    def list_milestones(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            conn.exec_driver_sql('BEGIN')
            authorize(conn, actor, project_id)
            rows = db.fetch(conn, select(milestones).where(
                milestones.c.project_id == str(project_id), milestones.c.deleted_at.is_(None),
            ).order_by(milestones.c.start_date.is_(None), milestones.c.start_date,
                       milestones.c.due_date.is_(None), milestones.c.due_date, milestones.c.created_at))
            progress = task_statuses(conn, [row['id'] for row in rows])
            return [public_milestone(row, progress[row['id']]) for row in rows]

    @api.post('/milestones')
    def create_milestone(payload: MilestoneCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, 'tasks:write')
            db.get(conn, db.projects, payload.project_id)
            timestamp = db.now()
            row = db.create(conn, milestones, id=db.new_id(), created_at=timestamp,
                            updated_at=timestamp, version=1, **payload.values())
            return public_milestone(row, Counter())

    @api.get('/milestones/{milestone_id}')
    def read_milestone(milestone_id: UUID, actor: Principal):
        with engine.connect() as conn:
            conn.exec_driver_sql('BEGIN')
            row = db.get(conn, milestones, milestone_id)
            authorize(conn, actor, row['project_id'])
            linked_tasks = db.fetch(conn, select(tasks).where(
                tasks.c.milestone_id == str(milestone_id), tasks.c.deleted_at.is_(None),
            ).order_by(tasks.c.priority, tasks.c.due_at.is_(None), tasks.c.due_at, tasks.c.created_at))
            result = public_milestone(row, Counter(task['status'] for task in linked_tasks))
            executions = []
            if linked_tasks:
                executions = db.fetch(conn, select(*(runs.c[key] for key in (
                    'id', 'task_id', 'name', 'status', 'completed', 'total', 'cost_usd', 'cost_cny',
                    'cost_reported', 'cny_usd_rate', 'created_at', 'finished_at',
                ))).where(runs.c.task_id.in_([task['id'] for task in linked_tasks]))
                    .order_by(runs.c.created_at.desc(), runs.c.id))
            outputs = defaultdict(list)
            if executions:
                latest = select(results.c.id, func.max(results.c.revision).label('revision')).where(
                    results.c.run_id.in_([execution['id'] for execution in executions]),
                ).group_by(results.c.id).subquery()
                for output in db.fetch(conn, select(*(results.c[key] for key in (
                    'id', 'run_id', 'title', 'kind', 'revision', 'status', 'key',
                ))).join(latest, and_(results.c.id == latest.c.id, results.c.revision == latest.c.revision))
                    .order_by(results.c.created_at.desc(), results.c.id)):
                    outputs[output['run_id']].append(output)
            task_runs = defaultdict(list)
            for execution in executions:
                task_runs[execution['task_id']].append({**execution, 'results': outputs[execution['id']]})
            return {**result, 'tasks': [{**task, 'runs': task_runs[task['id']]} for task in linked_tasks]}

    @api.patch('/milestones/{milestone_id}')
    def edit_milestone(milestone_id: UUID, payload: MilestonePatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            row = db.get(conn, milestones, milestone_id)
            authorize(conn, actor, row['project_id'], 'tasks:write')
            if row['version'] != payload.version:
                raise HTTPException(409, 'Milestone version has changed')
            changes = payload.values(patch=True)
            changes.pop('version')
            start, due = changes.get('start_date', row['start_date']), changes.get('due_date', row['due_date'])
            if start and due and start > due:
                raise HTTPException(422, 'due_date must be on or after start_date')
            changes = {key: value for key, value in changes.items() if row[key] != value}
            if changes:
                changes.update(version=row['version'] + 1, updated_at=db.now())
                row = db.update(conn, milestones, milestone_id, changes)
            return enriched(conn, row)

    @api.delete('/milestones/{milestone_id}', status_code=204)
    def delete_milestone(milestone_id: UUID, actor: Principal, version: Annotated[int, Query(ge=1)]):
        with db.write_transaction(engine) as conn:
            row = db.get(conn, milestones, milestone_id)
            authorize(conn, actor, row['project_id'], 'tasks:write')
            if row['version'] != version:
                raise HTTPException(409, 'Milestone version has changed')
            timestamp = db.now()
            conn.execute(milestones.update().where(milestones.c.id == str(milestone_id)).values(
                deleted_at=timestamp, updated_at=timestamp, version=row['version'] + 1,
            ))
        return Response(status_code=204)

    return api
