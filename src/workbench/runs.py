from datetime import datetime, timedelta, timezone
from json import dumps
from math import fsum
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select, tuple_
from sqlalchemy.dialects.sqlite import insert

from . import db
from .access import Principal, authorize, authorize_run, scope
from .costs import (
    load_pricing_by_projects, load_project_pricing,
    normalize_usage_item, summarize_run_costs,
)
from .results import finalize_results, publish, publish_metrics
from .notifications import run_changed
from .experiments import experiment_run_ids, validate_run_experiment
from .projects import authorize_task_run, task_version
from .schemas import Heartbeat, MetricBatch, RecordBatch, RunCreate, RunPatch, RunExperiment

STALE_AFTER = timedelta(seconds=120)
TASK_OUTCOME = {"completed": "done", "failed": "failed", "cancelled": "todo"}


def with_staleness(run):
    is_stale = (run["status"] == "running" and datetime.now(timezone.utc)
                - datetime.fromisoformat(run["heartbeat_at"]) > STALE_AFTER)
    visible = {key: value for key, value in run.items() if key not in {"actor_user_id", "actor_token_id"}}
    return {**visible, "is_stale": is_stale}


def merge_usage_item(existing, incoming):
    new = normalize_usage_item(incoming)
    if existing is None:
        return new
    old = normalize_usage_item(existing)
    merged_metrics = dict(old["metrics"])
    for metric, value in new["metrics"].items():
        merged_metrics[metric] = max(merged_metrics.get(metric, 0.0), value)
    if len(merged_metrics) > 30:
        raise HTTPException(422, "Usage item cannot exceed 30 distinct metrics across heartbeats")
    merged = {
        "component": new["component"],
        "resource": new["resource"],
        "metrics": merged_metrics,
        "cost_usd": new["cost_usd"],
        "cost_source": new["cost_source"],
    }

    old_reported = old["cost_usd"] is not None and old["cost_source"] != "estimated"
    new_reported = new["cost_usd"] is not None and new["cost_source"] != "estimated"
    old_estimated = old["cost_usd"] is not None and old["cost_source"] == "estimated"
    new_estimated = new["cost_usd"] is not None and new["cost_source"] == "estimated"
    if old_reported and new_reported:
        merged["cost_usd"] = max(old["cost_usd"], new["cost_usd"])
        merged["cost_source"] = "reported"
    elif old_reported and not new_reported:
        merged["cost_usd"] = old["cost_usd"]
        merged["cost_source"] = "reported"
    elif new_reported:
        merged["cost_usd"] = new["cost_usd"]
        merged["cost_source"] = "reported"
    elif old_estimated and new_estimated:
        merged["cost_usd"] = max(old["cost_usd"], new["cost_usd"])
        merged["cost_source"] = "estimated"
    elif old_estimated and not new_estimated:
        merged["cost_usd"] = old["cost_usd"]
        merged["cost_source"] = "estimated"
    return merged


def public_run(run, pricing_map=None):
    return {**with_staleness(run), **summarize_run_costs(run, pricing_map or {})}


def public_runs(conn, rows):
    pricing = load_pricing_by_projects(conn, (row["project_id"] for row in rows))
    return [public_run(row, pricing.get(row["project_id"], {})) for row in rows]


def active_run(conn, run_id, actor):
    run = db.get(conn, db.runs, run_id)
    authorize_run(conn, actor, run, "runs:write")
    if run["status"] != "running":
        raise HTTPException(409, "The run has already ended")
    return run


def record_values(record):
    values = record.values()
    for name in ("y_true", "y_pred"):
        if values[name] is not None:
            values[name] = int(values[name])
    return values


def equal_record(current, new):
    if current is None:
        return False
    return all(current[key] == value for key, value in new.items() if key != "metadata") and (
        dumps(current["metadata"], sort_keys=True) == dumps(new["metadata"], sort_keys=True)
    )


def upsert(conn, table, rows, keys):
    if rows:
        statement = insert(table)
        changes = {column.name: statement.excluded[column.name] for column in table.columns
                   if column.name not in keys}
        conn.execute(statement.on_conflict_do_update(index_elements=keys, set_=changes), rows)


def router(engine):
    api = APIRouter()
    runs, tasks, records, metrics = db.runs, db.tasks, db.records, db.metric_history

    @api.get("/runs")
    def list_runs(actor: Principal, project_id: UUID | None = None, task_id: UUID | None = None,
                  search: str | None = None, experiment_id: UUID | None = None, unassigned: bool = False,
                  status: Literal["running", "completed", "failed", "cancelled"] | None = None,
                  limit: Annotated[int | None, Query(ge=1, le=1000)] = None,
                  offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0):
        if experiment_id is not None and unassigned:
            raise HTTPException(422, "Choose experiment_id or unassigned")
        query = select(runs).order_by(runs.c.created_at.desc(), runs.c.id.desc())
        if unassigned:
            query = query.where(runs.c.experiment_id.is_(None))
        if search:
            query = query.where(runs.c.name.icontains(search, autoescape=True))
        if status is not None:
            query = query.where(runs.c.status == status)
        if task_id is not None:
            query = query.where(runs.c.task_id == str(task_id))
        with engine.connect() as conn:
            if experiment_id is not None:
                query = query.where(runs.c.id.in_(experiment_run_ids(conn, actor, experiment_id, project_id)))
            visible = scope(conn, actor, query, runs.c.project_id, project_id)
            return public_runs(conn, db.fetch(conn, visible.limit(limit).offset(offset)))

    @api.post("/runs")
    def create_run(payload: RunCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "runs:write")
            db.get(conn, db.projects, payload.project_id)
            values = payload.values()
            expected_task_version = values.pop("task_version")
            if payload.parent_run_id is not None:
                parent = db.get(conn, runs, payload.parent_run_id)
                authorize_run(conn, actor, parent)
                if parent["project_id"] != str(payload.project_id):
                    raise HTTPException(409, "Parent and new run must belong to the same project")
                if "task_id" in payload.model_fields_set and values["task_id"] != parent["task_id"]:
                    raise HTTPException(409, "Parent and new run must belong to the same task")
                values["task_id"] = parent["task_id"]
                if "experiment_id" not in payload.model_fields_set:
                    values["experiment_id"] = parent["experiment_id"]
            experiment = validate_run_experiment(conn, actor, payload.project_id, values["experiment_id"])
            if experiment is not None and "task_id" not in payload.model_fields_set and payload.parent_run_id is None:
                values["task_id"] = experiment["task_id"]
            timestamp = db.now()
            if values["task_id"]:
                task = db.get(conn, tasks, values["task_id"])
                if task["project_id"] != str(payload.project_id):
                    authorize(conn, actor, task["project_id"])
                    raise HTTPException(409, "Task and run must belong to the same project")
                authorize_task_run(conn, actor, task)
                if expected_task_version is not None:
                    task_version(task, expected_task_version)
                db.update(conn, tasks, values["task_id"], {"status": "running", "updated_at": timestamp})
            elif expected_task_version is not None:
                raise HTTPException(422, "使用任务版本创建运行时须关联任务")
            run = db.create(
                conn, runs, id=db.new_id(), status="running", completed=0, cost_usd=0,
                input_tokens=0, output_tokens=0, usage_breakdown=None,
                created_at=timestamp, heartbeat_at=timestamp,
                result_id=db.new_id(), **actor.run_owner_fields(), **values,
            )
            publish(conn, run)
            run_changed(conn, run)
            return public_run(run, load_project_pricing(conn, run["project_id"]))

    @api.get("/runs/{run_id}")
    def read_run(run_id: UUID, actor: Principal):
        with engine.connect() as conn:
            run = db.get(conn, runs, run_id)
            authorize_run(conn, actor, run)
            return public_run(run, load_project_pricing(conn, run["project_id"]))

    @api.put("/runs/{run_id}/experiment")
    def assign_experiment(run_id: UUID, payload: RunExperiment, actor: Principal):
        with db.write_transaction(engine) as conn:
            run = db.get(conn, runs, run_id)
            authorize_run(conn, actor, run, "runs:write")
            validate_run_experiment(conn, actor, run["project_id"], payload.experiment_id)
            run = db.update(conn, runs, run_id, payload.values())
            return public_run(run, load_project_pricing(conn, run["project_id"]))

    @api.get("/runs/{run_id}/related")
    def related_runs(run_id: UUID, actor: Principal,
                     limit: Annotated[int, Query(ge=1, le=1000)] = 100,
                     offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0):
        with engine.connect() as conn:
            run = db.get(conn, runs, run_id)
            authorize_run(conn, actor, run)
            query = select(runs).where(runs.c.project_id == run["project_id"])
            if run["task_id"]:
                query = query.where(runs.c.task_id == run["task_id"])
            else:
                ancestors = select(runs.c.id, runs.c.parent_run_id).where(
                    runs.c.id == run["id"],
                ).cte("ancestors", recursive=True)
                ancestors = ancestors.union_all(select(runs.c.id, runs.c.parent_run_id).join(
                    ancestors, runs.c.id == ancestors.c.parent_run_id,
                ))
                root = select(ancestors.c.id).where(ancestors.c.parent_run_id.is_(None))
                family = select(runs.c.id).where(runs.c.id.in_(root)).cte("family", recursive=True)
                family = family.union_all(select(runs.c.id).join(family, runs.c.parent_run_id == family.c.id))
                query = query.where(runs.c.id.in_(select(family.c.id)))
            return public_runs(conn, db.fetch(conn, query.order_by(
                runs.c.created_at.desc(), runs.c.id.desc(),
            ).limit(limit).offset(offset)))

    def apply_run_update(run_id, payload, actor, *, allow_terminal_rate=False):
        with db.write_transaction(engine) as conn:
            old = db.get(conn, runs, run_id)
            authorize_run(conn, actor, old, "runs:write")
            changes = payload.values(patch=True)
            explicit_fields = payload.model_fields_set
            if old["status"] != "running":
                if not allow_terminal_rate or set(changes) != {"cny_usd_rate"}:
                    raise HTTPException(409, "The run has already ended")
                pricing = load_project_pricing(conn, old["project_id"])
                if changes["cny_usd_rate"] == old["cny_usd_rate"]:
                    return public_run(old, pricing)
                run = db.update(conn, runs, run_id, changes)
                publish(conn, run)
                run_changed(conn, run)
                return public_run(run, pricing)
            timestamp = db.now()
            changes["heartbeat_at"] = timestamp
            if "usage_breakdown" in changes:
                incoming_items = changes.pop("usage_breakdown")
                if incoming_items is not None:
                    merged = {
                        (item["component"], item["resource"]): normalize_usage_item(item)
                        for item in (old["usage_breakdown"] or ())
                    }
                    for item in incoming_items:
                        key = (item["component"], item["resource"])
                        merged[key] = merge_usage_item(merged.get(key), item)
                    if len(merged) > 200:
                        raise HTTPException(422, "Run usage_breakdown cannot exceed 200 distinct items across heartbeats")
                    merged_list = list(merged.values())
                    changes["usage_breakdown"] = merged_list
                    if merged_list:
                        if "cost_usd" not in explicit_fields:
                            all_reported = all(
                                item["cost_usd"] is not None and item["cost_source"] != "estimated"
                                for item in merged_list
                            )
                            items_reported = fsum(
                                item["cost_usd"]
                                for item in merged_list
                                if item["cost_usd"] is not None and item["cost_source"] != "estimated"
                            )
                            changes["cost_usd"] = items_reported
                            if all_reported:
                                changes["cost_reported"] = True
                            elif "cost_cny" not in explicit_fields and old["cost_cny"] == 0:
                                if old["cost_usd"] <= items_reported + 1e-9:
                                    changes["cost_reported"] = False
            if "cost_usd" in explicit_fields or "cost_cny" in explicit_fields:
                changes["cost_reported"] = True
            for field in ("completed", "cost_usd", "cost_cny", "input_tokens", "output_tokens"):
                if field in changes:
                    changes[field] = max(old[field], changes[field])
            terminal = changes.get("status") in TASK_OUTCOME
            if terminal:
                changes["finished_at"] = timestamp
            run = db.update(conn, runs, run_id, changes)
            if terminal and run["task_id"]:
                task_runs = select(runs.c.status).where(runs.c.task_id == run["task_id"])
                running = conn.scalar(task_runs.where(runs.c.status == "running").limit(1))
                latest = conn.scalar(task_runs.order_by(runs.c.created_at.desc(), runs.c.id.desc()).limit(1))
                task_changes = {
                    "status": "running" if running else TASK_OUTCOME[latest], "updated_at": timestamp,
                }
                if not running:
                    task_changes.update(claimed_by_user_id=None, claimed_by_token_id=None, claimed_at=None)
                db.update(conn, tasks, run["task_id"], task_changes)
            if terminal:
                publish_metrics(conn, run)
                finalize_results(conn, run)
            if terminal or any(old[field] != run[field] for field in ("total", "cost_usd", "cost_cny", "cny_usd_rate", "cost_reported")):
                publish(conn, run)
            run_changed(conn, run)
            return public_run(run, load_project_pricing(conn, run["project_id"]))

    @api.patch("/runs/{run_id}")
    def edit_run(run_id: UUID, payload: RunPatch, actor: Principal):
        return apply_run_update(run_id, payload, actor, allow_terminal_rate=True)

    @api.post("/runs/{run_id}/heartbeat")
    def heartbeat(run_id: UUID, payload: Heartbeat, actor: Principal):
        return apply_run_update(run_id, payload, actor)

    @api.post("/runs/{run_id}/records")
    def write_records(run_id: UUID, batch: RecordBatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            run = active_run(conn, run_id, actor)
            stored = {row["sample_id"]: row for row in db.fetch(
                conn, select(records).where(records.c.run_id == run["id"]),
            )}
            incoming = {record.sample_id: record_values(record) for record in batch.records}
            changes = [{"run_id": run["id"], **row} for sample_id, row in incoming.items()
                       if not equal_record(stored.get(sample_id), row)]
            upsert(conn, records, changes, ["run_id", "sample_id"])
            run = db.update(conn, runs, run_id, {
                "heartbeat_at": db.now(),
                "completed": max(run["completed"], len(stored.keys() | incoming.keys())),
            })
            if changes:
                publish(conn, run)
            run_changed(conn, run)
            return public_run(run, load_project_pricing(conn, run["project_id"]))

    @api.get("/runs/{run_id}/records")
    def list_records(run_id: UUID, actor: Principal):
        columns = [column for column in records.columns if column.name != "run_id"]
        with engine.connect() as conn:
            authorize_run(conn, actor, db.get(conn, runs, run_id))
            return db.fetch(conn, select(*columns).where(records.c.run_id == str(run_id))
                            .order_by(records.c.sample_id))

    @api.post("/runs/{run_id}/metrics")
    def write_metrics(run_id: UUID, batch: MetricBatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            run = active_run(conn, run_id, actor)
            incoming = {(metric.name, metric.step): {"run_id": run["id"], **metric.values()}
                        for metric in batch.metrics}
            stored = {(row["name"], row["step"]): row["value"] for row in db.fetch(
                conn, select(metrics).where(metrics.c.run_id == run["id"],
                                           tuple_(metrics.c.name, metrics.c.step).in_(incoming)),
            )} if incoming else {}
            changes = [row for key, row in incoming.items() if stored.get(key) != row["value"]]
            upsert(conn, metrics, changes, ["run_id", "name", "step"])
            run = db.update(conn, runs, run_id, {"heartbeat_at": db.now()})
            publish_metrics(conn, run, {metric.name for metric in batch.metrics}, changes=changes)
            run_changed(conn, run)
            return {"ok": True}

    @api.get("/runs/{run_id}/metrics")
    def list_metrics(run_id: UUID, actor: Principal):
        query = select(metrics.c.name, metrics.c.step, metrics.c.value)
        with engine.connect() as conn:
            authorize_run(conn, actor, db.get(conn, runs, run_id))
            return db.fetch(conn, query.where(metrics.c.run_id == str(run_id))
                            .order_by(metrics.c.name, metrics.c.step))

    return api
