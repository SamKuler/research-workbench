from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from . import db
from .access import Principal, authorize, project_role, scope
from .schemas import ProjectCreate, ProjectPatch, TaskCreate, TaskPatch
from .planning import validate_task_milestone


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

    @api.get("/tasks")
    def list_tasks(actor: Principal, project_id: UUID | None = None):
        query = select(tasks).where(tasks.c.deleted_at.is_(None)).order_by(tasks.c.created_at.desc())
        with engine.connect() as conn:
            return db.fetch(conn, scope(conn, actor, query, tasks.c.project_id, project_id))

    @api.post("/tasks")
    def create_task(payload: TaskCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "tasks:write")
            db.get(conn, projects, payload.project_id)
            validate_task_milestone(conn, payload.project_id, payload.milestone_id)
            timestamp = db.now()
            return db.create(conn, tasks, id=db.new_id(), created_at=timestamp,
                             updated_at=timestamp, **payload.values())

    @api.patch("/tasks/{task_id}")
    def edit_task(task_id: UUID, payload: TaskPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            task = db.get(conn, tasks, task_id)
            authorize(conn, actor, task["project_id"], "tasks:write")
            changes = payload.values(patch=True)
            new_project = changes.get("project_id", task["project_id"])
            if new_project != task["project_id"]:
                authorize(conn, actor, new_project, "tasks:write")
                db.get(conn, projects, new_project)
                linked_run = conn.scalar(select(db.runs.c.id).where(db.runs.c.task_id == str(task_id))
                                         .limit(1))
                if linked_run:
                    raise HTTPException(409, "A task with runs cannot move to another project")
                conn.execute(db.project_pins.delete().where(
                    db.project_pins.c.kind == "task", db.project_pins.c.resource_id == str(task_id),
                ))
            if "milestone_id" in changes or new_project != task["project_id"]:
                validate_task_milestone(conn, new_project, changes.get("milestone_id", task["milestone_id"]))
            if changes:
                changes["updated_at"] = db.now()
            return db.update(conn, tasks, task_id, changes)

    @api.delete("/tasks/{task_id}", status_code=204)
    def delete_task(task_id: UUID, actor: Principal):
        with db.write_transaction(engine) as conn:
            task = db.get(conn, tasks, task_id)
            authorize(conn, actor, task["project_id"], "tasks:write")
            linked = db.runs.c.task_id == str(task_id)
            if conn.scalar(select(db.runs.c.id).where(
                linked, db.runs.c.status == "running",
            ).limit(1)):
                raise HTTPException(409, "A task with active runs cannot be deleted")
            conn.execute(tasks.update().where(tasks.c.id == str(task_id)).values(deleted_at=db.now(), updated_at=db.now()))

    @api.post("/tasks/{task_id}/claim")
    def claim_task(task_id: UUID, actor: Principal):
        with db.write_transaction(engine) as conn:
            task = db.get(conn, tasks, task_id)
            authorize(conn, actor, task["project_id"], "tasks:claim")
            outcome = conn.execute(tasks.update().where(
                tasks.c.id == str(task_id), tasks.c.status == "queued",
            ).values(status="running", updated_at=db.now()))
            task = db.get(conn, tasks, task_id)
            if outcome.rowcount != 1:
                raise HTTPException(409, "Only a queued task can be claimed")
            return task

    return api
