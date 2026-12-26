from collections import Counter, defaultdict
from math import fsum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select

from . import db
from .access import Principal, authorize
from .costs import cny_in_usd, load_project_pricing, run_has_missing_cost, summarize_run_costs
from .planning import validate_task_milestone
from .projects import insert_task, task_version
from .schemas import ExperimentCreate, ExperimentPatch, LinkedTaskInstructions, NewExperimentTask, TaskCreate


def project_experiment(conn, actor, experiment_id, project_id=None):
    row = db.get(conn, db.experiments, experiment_id)
    authorize(conn, actor, row['project_id'])
    if project_id is not None and row['project_id'] != str(project_id):
        raise HTTPException(404, 'Experiment not found in this project')
    return row


def validate_run_experiment(conn, actor, project_id, experiment_id):
    if experiment_id is None:
        return None
    row = project_experiment(conn, actor, experiment_id, project_id)
    if row['parent_id'] is None:
        raise HTTPException(422, 'Runs belong to a sub-experiment')
    project_experiment(conn, actor, row['parent_id'], project_id)
    return row


def experiment_run_ids(conn, actor, experiment_id, project_id=None):
    row = project_experiment(conn, actor, experiment_id, project_id)
    ids = select(db.experiments.c.id).where(db.experiments.c.parent_id == row['id']) \
        if row['parent_id'] is None else [row['id']]
    return select(db.runs.c.id).where(db.runs.c.experiment_id.in_(ids))


def apply_links(conn, actor, project_id, values, task_edit):
    """Apply the experiment and any linked task edit in the same transaction."""
    validate_task_milestone(conn, project_id, values.get('milestone_id'))
    if isinstance(task_edit, NewExperimentTask):
        payload = TaskCreate(project_id=project_id, **task_edit.values())
        values['task_id'] = insert_task(conn, actor, payload)['id']
    elif values.get('task_id'):
        task = db.get(conn, db.tasks, values['task_id'])
        if task['project_id'] != str(project_id):
            raise HTTPException(404, 'task_id not found in this project')
        if isinstance(task_edit, LinkedTaskInstructions):
            task_version(task, task_edit.version)
            if task['agent_instructions'] != task_edit.agent_instructions:
                db.update(conn, db.tasks, task['id'], {
                    'agent_instructions': task_edit.agent_instructions, 'updated_at': db.now(),
                })


def summaries(conn, project_id, rows):
    """Keep incurred costs across archived children; targets use active children."""
    from .runs import with_staleness

    pricing = load_project_pricing(conn, project_id)
    executions = db.fetch(conn, select(db.runs).where(
        db.runs.c.project_id == str(project_id), db.runs.c.experiment_id.is_not(None),
    ))
    by_experiment = defaultdict(list)
    for run in executions:
        by_experiment[run['experiment_id']].append(run)
    children = defaultdict(list)
    for row in rows:
        if row['parent_id']:
            children[row['parent_id']].append(row)
    costs = {run['id']: summarize_run_costs(run, pricing) for run in executions}
    output = {}
    for row in rows:
        members = children[row['id']] if row['parent_id'] is None else [row]
        active = [child for child in members if child['deleted_at'] is None]
        runs = [run for child in members for run in by_experiment[child['id']]]
        counts = Counter(run['status'] for run in runs)
        target = sum(child['target_runs'] for child in active)
        achieved = sum(min(child['target_runs'], sum(
            run['status'] == 'completed' for run in by_experiment[child['id']]
        )) for child in active)
        unconverted = sum(run['cost_cny'] > 0 and run['cny_usd_rate'] is None for run in runs)
        native_usd = fsum(costs[run['id']]['reported_cost_usd'] for run in runs)
        estimated = fsum(costs[run['id']]['estimated_cost_usd'] for run in runs)
        output[row['id']] = {
            'runs_total': len(runs), **{status: counts[status] for status in ('running', 'completed', 'failed', 'cancelled')},
            'stale': sum(with_staleness(run)['is_stale'] for run in runs),
            'cost_usd': native_usd, 'cost_cny': fsum(run['cost_cny'] for run in runs),
            'estimated_cost_usd': estimated,
            'total_cost_usd': None if unconverted else fsum((native_usd, estimated, *(cny_in_usd(
                run['cost_cny'], run['cny_usd_rate'],
            ) or 0 for run in runs))),
            'unreported_runs': sum(run_has_missing_cost(run, pricing, costs[run['id']]) for run in runs),
            'unconverted_runs': unconverted, 'target_runs': target, 'achieved_runs': achieved,
            'percent': round(100 * achieved / target, 1) if target else None,
        }
    return output


def project_rows(conn, project_id):
    return db.fetch(conn, select(db.experiments).where(db.experiments.c.project_id == str(project_id))
                    .order_by(db.experiments.c.created_at, db.experiments.c.id))


def router(engine):
    api = APIRouter()
    experiments = db.experiments

    def enriched(conn, row):
        rows = project_rows(conn, row['project_id'])
        summary = summaries(conn, row['project_id'], rows)
        task = None
        if row['task_id']:
            t = db.tasks.c
            task = conn.execute(select(t.id, t.title, t.agent_instructions).where(
                t.id == row['task_id'], t.project_id == row['project_id'], t.deleted_at.is_(None),
            )).mappings().first()
        parent = next((item for item in rows if item['id'] == row['parent_id'] and not item['deleted_at']), None)
        return {**row, 'task': dict(task) if task else None,
                'parent': {'id': parent['id'], 'title': parent['title']} if parent else None,
                'summary': summary[row['id']], 'children': [
            {**child, 'summary': summary[child['id']]} for child in rows
            if child['parent_id'] == row['id'] and child['deleted_at'] is None
        ]}

    @api.get('/experiments')
    def list_experiments(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            conn.exec_driver_sql('BEGIN')
            authorize(conn, actor, project_id)
            rows = project_rows(conn, project_id)
            summary = summaries(conn, project_id, rows)
            return [{**row, 'summary': summary[row['id']]} for row in rows if row['deleted_at'] is None]

    @api.post('/experiments')
    def create_experiment(payload: ExperimentCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, 'tasks:write')
            db.get(conn, db.projects, payload.project_id)
            values = payload.values()
            if payload.parent_id is not None:
                parent = project_experiment(conn, actor, payload.parent_id, payload.project_id)
                if parent['parent_id'] is not None:
                    raise HTTPException(422, 'Sub-experiments can only belong to a root experiment')
            apply_links(conn, actor, payload.project_id, values, payload.task_edit)
            timestamp = db.now()
            row = db.create(conn, experiments, id=db.new_id(), created_at=timestamp,
                            updated_at=timestamp, version=1, **values)
            return enriched(conn, row)

    @api.get('/experiments/{experiment_id}')
    def read_experiment(experiment_id: UUID, actor: Principal):
        with engine.connect() as conn:
            conn.exec_driver_sql('BEGIN')
            row = project_experiment(conn, actor, experiment_id)
            return enriched(conn, row)

    @api.patch('/experiments/{experiment_id}')
    def edit_experiment(experiment_id: UUID, payload: ExperimentPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            row = project_experiment(conn, actor, experiment_id)
            authorize(conn, actor, row['project_id'], 'tasks:write')
            if row['version'] != payload.version:
                raise HTTPException(409, 'Experiment version has changed')
            changes = payload.values(patch=True)
            changes.pop('version')
            apply_links(conn, actor, row['project_id'], changes, payload.task_edit)
            changes = {key: value for key, value in changes.items() if row[key] != value}
            if changes:
                changes.update(version=row['version'] + 1, updated_at=db.now())
                row = db.update(conn, experiments, experiment_id, changes)
            return enriched(conn, row)

    @api.delete('/experiments/{experiment_id}', status_code=204)
    def delete_experiment(experiment_id: UUID, actor: Principal, version: Annotated[int, Query(ge=1)]):
        with db.write_transaction(engine) as conn:
            row = project_experiment(conn, actor, experiment_id)
            authorize(conn, actor, row['project_id'], 'tasks:write')
            if row['version'] != version:
                raise HTTPException(409, 'Experiment version has changed')
            if conn.scalar(select(experiments.c.id).where(
                experiments.c.parent_id == row['id'], experiments.c.deleted_at.is_(None),
            ).limit(1)):
                raise HTTPException(409, 'Move active sub-experiments to the recycle bin first')
            timestamp = db.now()
            db.update(conn, experiments, experiment_id, {
                'deleted_at': timestamp, 'updated_at': timestamp, 'version': row['version'] + 1,
            })
        return Response(status_code=204)

    return api
