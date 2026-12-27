from math import fsum
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from . import db
from .access import Principal, authorize, project_role, scope
from .costs import load_project_pricing
from .schemas import (
    PricingItemList, PricingPut, ProjectCreate, ProjectPatch,
    TaskClaimPatch, TaskCreate, TaskPatch, TaskTransfer,
)
from .planning import validate_task_milestone
from .notifications import notify_assignment


def sum_budget_breakdown(items):
    if not items:
        return None
    amounts = [item["budget_usd"] for item in items if item.get("budget_usd") is not None]
    return fsum(amounts) if amounts else None


CLAIM_FIELDS = {"claimed_by_user_id": None, "claimed_by_token_id": None, "claimed_at": None}


def owns_task_claim(actor, task):
    return bool(task["claimed_at"]) and (
        task["claimed_by_user_id"] == (actor.user["id"] if actor.user else None)
        and task["claimed_by_token_id"] == (actor.token["id"] if actor.token else None)
    )


def validate_assignee(conn, project_id, user_id):
    if user_id is None:
        return
    eligible = conn.scalar(select(db.users.c.id).join(
        db.memberships, db.memberships.c.user_id == db.users.c.id,
    ).where(db.memberships.c.project_id == str(project_id), db.users.c.id == str(user_id),
            db.users.c.disabled_at.is_(None), db.memberships.c.role.in_(("owner", "editor", "runner"))))
    if eligible is None:
        raise HTTPException(409, "负责人须为当前项目中可执行任务的有效成员")


def task_version(task, version):
    if task["version"] != version:
        raise HTTPException(409, "任务已有更新，请核对最新内容后重试。")


def require_idle_task(conn, task):
    if conn.scalar(select(db.runs.c.id).where(
        db.runs.c.task_id == task["id"], db.runs.c.status == "running",
    ).limit(1)):
        raise HTTPException(409, "任务仍有实验正在运行，请先结束或取消实验")


def authorize_task_assignee(actor, task, role):
    member_id = actor.member_user_id
    if member_id and task["assignee_user_id"] not in (None, member_id) and role not in {"owner", "editor"}:
        raise HTTPException(403, "此任务已分配给其他成员")


def authorize_task_run(conn, actor, task):
    role = authorize(conn, actor, task["project_id"], "runs:write")
    if task["claimed_at"]:
        if role in {"owner", "editor"} or owns_task_claim(actor, task):
            return
        if not actor.member_user_id or actor.member_user_id != task["claimed_by_user_id"]:
            raise HTTPException(403, "请使用领取任务的凭证，或网页领取者本人的个人凭证启动实验")
    authorize_task_assignee(actor, task, role)


def with_task_people(conn, items):
    user_ids = {item[key] for item in items for key in ("assignee_user_id", "claimed_by_user_id") if item[key]}
    token_ids = {item["claimed_by_token_id"] for item in items if item["claimed_by_token_id"]}
    users = dict(conn.execute(select(db.users.c.id, db.users.c.display_name).where(db.users.c.id.in_(user_ids))).all()) if user_ids else {}
    tokens = {row["id"]: row for row in conn.execute(select(
        db.api_tokens.c.id, db.api_tokens.c.name, db.api_tokens.c.member_user_id,
    ).where(db.api_tokens.c.id.in_(token_ids))).mappings()} if token_ids else {}
    return [{**item, "assignee_name": users.get(item["assignee_user_id"]),
             "claimant_name": users.get(item["claimed_by_user_id"]) or tokens.get(item["claimed_by_token_id"], {}).get("name"),
             "claimed_by_member_user_id": tokens.get(item["claimed_by_token_id"], {}).get("member_user_id")} for item in items]


def insert_task(conn, actor, payload: TaskCreate):
    validate_task_milestone(conn, payload.project_id, payload.milestone_id)
    validate_assignee(conn, payload.project_id, payload.assignee_user_id)
    timestamp = db.now()
    values = payload.values()
    if values.get("budget_usd") is None and values.get("budget_breakdown"):
        summed = sum_budget_breakdown(values["budget_breakdown"])
        if summed is not None:
            values["budget_usd"] = summed
    task = db.create(conn, db.tasks, id=db.new_id(), created_at=timestamp,
                     updated_at=timestamp, **values)
    notify_assignment(conn, task, actor, f"assignment:{task['id']}:{db.new_id()}")
    return task


def router(engine):
    api = APIRouter()
    projects, tasks = db.projects, db.tasks

    @api.get("/projects")
    def list_projects(actor: Principal):
        query = select(projects).order_by(projects.c.created_at.desc())
        with engine.connect() as conn:
            visible = db.fetch(conn, scope(conn, actor, query, projects.c.id, None))
            return [{**item, "role": project_role(conn, actor, item["id"])} for item in visible]

    @api.post("/projects")
    def create_project(payload: ProjectCreate, actor: Principal):
        if actor.user is None:
            raise HTTPException(403, "An account is required to create projects")
        with db.write_transaction(engine) as conn:
            project = db.create(conn, projects, id=db.new_id(), created_at=db.now(), **payload.values())
            conn.execute(db.memberships.insert().values(
                project_id=project["id"], user_id=actor.user["id"], role="owner",
            ))
            return {**project, "role": "owner"}

    @api.get("/projects/{project_id}")
    def project(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            role = authorize(conn, actor, project_id)
            return {**db.get(conn, projects, project_id), "role": role}

    @api.patch("/projects/{project_id}")
    def edit_project(project_id: UUID, payload: ProjectPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            role = authorize(conn, actor, project_id, "project:manage")
            return {**db.update(conn, projects, project_id, payload.values(patch=True)), "role": role}

    @api.get("/projects/{project_id}/pricing")
    def get_project_pricing(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            authorize(conn, actor, project_id)
            db.get(conn, projects, project_id)
            return list(load_project_pricing(conn, project_id).values())

    @api.put("/projects/{project_id}/pricing")
    def put_project_pricing(project_id: UUID, payload: PricingPut | PricingItemList, actor: Principal):
        items = payload.items if isinstance(payload, PricingPut) else payload
        seen = set()
        for item in items:
            if item.resource in seen:
                raise HTTPException(422, f"Duplicate pricing resource: {item.resource}")
            seen.add(item.resource)
        project_key = str(project_id)
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, project_id, "tasks:write")
            db.get(conn, projects, project_id)
            if isinstance(payload, PricingPut) and payload.expected_items is not None:
                current = list(load_project_pricing(conn, project_id).values())
                if current != [item.values() for item in payload.expected_items]:
                    raise HTTPException(409, "费率表已有更新。请核对最新费率后再保存。")
            conn.execute(db.project_pricing.delete().where(db.project_pricing.c.project_id == project_key))
            if items:
                timestamp = db.now()
                conn.execute(
                    db.project_pricing.insert(),
                    [{"project_id": project_key, "updated_at": timestamp, **item.values()} for item in items],
                )
            return list(load_project_pricing(conn, project_id).values())

    @api.get("/tasks")
    def list_tasks(actor: Principal, project_id: UUID | None = None):
        query = select(tasks).where(tasks.c.deleted_at.is_(None)).order_by(tasks.c.created_at.desc())
        with engine.connect() as conn:
            return with_task_people(conn, db.fetch(conn, scope(conn, actor, query, tasks.c.project_id, project_id)))

    @api.get("/tasks/{task_id}")
    def read_task(task_id: UUID, actor: Principal):
        with engine.connect() as conn:
            task = db.get(conn, tasks, task_id)
            authorize(conn, actor, task["project_id"])
            return with_task_people(conn, [task])[0]

    @api.get("/projects/{project_id}/assignable-members")
    def task_assignees(project_id: UUID, actor: Principal):
        with engine.connect() as conn:
            authorize(conn, actor, project_id)
            return db.fetch(conn, select(db.users.c.id, db.users.c.display_name).join(
                db.memberships, db.memberships.c.user_id == db.users.c.id,
            ).where(db.memberships.c.project_id == str(project_id), db.users.c.disabled_at.is_(None),
                    db.memberships.c.role.in_(("owner", "editor", "runner"))).order_by(db.users.c.display_name))

    @api.post("/tasks")
    def create_task(payload: TaskCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "tasks:write")
            db.get(conn, projects, payload.project_id)
            task = insert_task(conn, actor, payload)
            return with_task_people(conn, [task])[0]

    @api.patch("/tasks/{task_id}")
    def edit_task(task_id: UUID, payload: TaskPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            task = db.get(conn, tasks, task_id)
            authorize(conn, actor, task["project_id"], "tasks:write")
            task_version(task, payload.version)
            changes = payload.values(patch=True)
            changes.pop("version")
            if "budget_breakdown" in changes and "budget_usd" not in payload.model_fields_set:
                prior_sum = sum_budget_breakdown(task["budget_breakdown"])
                has_explicit_override = (
                    task["budget_usd"] is not None
                    and (prior_sum is None or abs(task["budget_usd"] - prior_sum) > 1e-9)
                )
                if not has_explicit_override:
                    changes["budget_usd"] = sum_budget_breakdown(changes["budget_breakdown"])
            changes = {key: value for key, value in changes.items() if value != task[key]}
            new_project = changes.get("project_id", task["project_id"])
            if new_project != task["project_id"]:
                authorize(conn, actor, new_project, "tasks:write")
                db.get(conn, projects, new_project)
                linked_run = conn.scalar(select(db.runs.c.id).where(db.runs.c.task_id == str(task_id))
                                         .limit(1))
                linked_experiment = conn.scalar(select(db.experiments.c.id).where(
                    db.experiments.c.task_id == str(task_id),
                ).limit(1))
                if linked_run or linked_experiment:
                    raise HTTPException(409, "A task with runs or experiments cannot move to another project")
                conn.execute(db.project_pins.delete().where(
                    db.project_pins.c.kind == "task", db.project_pins.c.resource_id == str(task_id),
                ))
            if "assignee_user_id" in changes or new_project != task["project_id"]:
                validate_assignee(conn, new_project, changes.get("assignee_user_id", task["assignee_user_id"]))
            if "status" in changes or "assignee_user_id" in changes:
                require_idle_task(conn, task)
            if task["claimed_at"] and ("assignee_user_id" in changes or new_project != task["project_id"] or changes.get("status", task["status"]) != "running"):
                if actor.token and not owns_task_claim(actor, task):
                    raise HTTPException(403, "仅当前领取凭证可以释放或转交任务")
                changes.update(CLAIM_FIELDS)
                if ("assignee_user_id" in changes or new_project != task["project_id"]) and "status" not in changes:
                    changes["status"] = "queued"
            if "milestone_id" in changes or new_project != task["project_id"]:
                validate_task_milestone(conn, new_project, changes.get("milestone_id", task["milestone_id"]))
            if changes:
                changes["updated_at"] = db.now()
            updated = db.update(conn, tasks, task_id, changes)
            if "assignee_user_id" in changes:
                notify_assignment(conn, updated, actor, f"assignment:{task_id}:{db.new_id()}")
            return with_task_people(conn, [updated])[0]

    @api.delete("/tasks/{task_id}", status_code=204)
    def delete_task(task_id: UUID, actor: Principal, version: int = Query(ge=1)):
        with db.write_transaction(engine) as conn:
            task = db.get(conn, tasks, task_id)
            authorize(conn, actor, task["project_id"], "tasks:write")
            task_version(task, version)
            require_idle_task(conn, task)
            db.update(conn, tasks, task_id, {"deleted_at": db.now(), "updated_at": db.now()})

    @api.post("/tasks/{task_id}/claim")
    def claim_task(task_id: UUID, actor: Principal):
        with db.write_transaction(engine) as conn:
            task = db.get(conn, tasks, task_id)
            role = authorize(conn, actor, task["project_id"], "tasks:claim")
            if task["status"] != "queued":
                raise HTTPException(409, "仅可认领「待认领」的任务，请刷新后查看最新状态。")
            authorize_task_assignee(actor, task, role)
            require_idle_task(conn, task)
            timestamp = db.now()
            task = db.update(conn, tasks, task_id, {
                "status": "running", "updated_at": timestamp, "claimed_at": timestamp,
                "assignee_user_id": task["assignee_user_id"] or actor.member_user_id,
                "claimed_by_user_id": actor.user["id"] if actor.user else None,
                "claimed_by_token_id": actor.token["id"] if actor.token else None,
            })
            return with_task_people(conn, [task])[0]

    def relinquish(task_id, actor, version, assignee=None, *, transfer=False):
        with db.write_transaction(engine) as conn:
            task = db.get(conn, tasks, task_id)
            role = authorize(conn, actor, task["project_id"], "tasks:claim")
            if role not in {"owner", "editor"} and not owns_task_claim(actor, task):
                raise HTTPException(403, "仅当前领取者或项目协作者可以释放或转交任务")
            task_version(task, version)
            require_idle_task(conn, task)
            if not task["claimed_at"]:
                raise HTTPException(409, "任务尚未被领取")
            changes = {**CLAIM_FIELDS, "status": "queued", "updated_at": db.now()}
            if transfer:
                validate_assignee(conn, task["project_id"], assignee)
                changes["assignee_user_id"] = str(assignee)
            updated = db.update(conn, tasks, task_id, changes)
            if transfer and updated["assignee_user_id"] != task["assignee_user_id"]:
                notify_assignment(conn, updated, actor, f"assignment:{task_id}:{db.new_id()}")
            return with_task_people(conn, [updated])[0]

    @api.post("/tasks/{task_id}/release")
    def release_task(task_id: UUID, payload: TaskClaimPatch, actor: Principal):
        return relinquish(task_id, actor, payload.version)

    @api.post("/tasks/{task_id}/transfer")
    def transfer_task(task_id: UUID, payload: TaskTransfer, actor: Principal):
        return relinquish(task_id, actor, payload.version, payload.assignee_user_id, transfer=True)

    return api
