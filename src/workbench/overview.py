"""Lightweight aggregated project overview endpoint."""
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import select

from . import db
from .access import Principal, authorize
from .budget import summarize_budget
from .costs import load_project_pricing, public_expense, summarize_run_costs
from .documents import SUMMARY_COLUMNS as DOCUMENT_SUMMARY_COLUMNS
from .runs import with_staleness


def router(engine):
    api = APIRouter()
    documents, tasks = db.documents, db.tasks
    references, runs, expenses = db.references, db.runs, db.expenses
    running_run_base_fields = (
        "id", "name", "status", "stage", "total", "completed",
        "cost_usd", "cost_reported", "cost_cny", "heartbeat_at",
    )
    running_run_columns = tuple(
        runs.c[name] for name in (*running_run_base_fields, "cny_usd_rate", "usage_breakdown")
    )

    @api.get("/projects/{project_id}/overview")
    def project_overview(project_id: UUID, actor: Principal):
        project_key = str(project_id)
        with engine.connect() as conn:
            conn.exec_driver_sql("BEGIN")
            role = authorize(conn, actor, project_id)
            project = {**db.get(conn, db.projects, project_id), "role": role}
            recent_documents = db.fetch(conn, select(*DOCUMENT_SUMMARY_COLUMNS).where(
                documents.c.project_id == project_key,
                documents.c.deleted_at.is_(None),
                documents.c.archived_at.is_(None),
            ).order_by(documents.c.updated_at.desc(), documents.c.id.desc()).limit(5))
            task_rows = db.fetch(conn, select(tasks.c.status, tasks.c.budget_usd, tasks.c.budget_breakdown).where(
                tasks.c.project_id == project_key, tasks.c.deleted_at.is_(None),
            ))
            upcoming_tasks = db.fetch(conn, select(
                tasks.c.id, tasks.c.title, tasks.c.status, tasks.c.due_at,
            ).where(
                tasks.c.project_id == project_key,
                tasks.c.deleted_at.is_(None),
                tasks.c.status != "done",
            ).order_by(
                tasks.c.due_at.is_(None), tasks.c.due_at.asc(),
                tasks.c.created_at.desc(), tasks.c.id.desc(),
            ).limit(6))
            recent_references = db.fetch(conn, select(
                references.c.id, references.c.title, references.c.authors, references.c.year,
            ).where(
                references.c.project_id == project_key,
                references.c.deleted_at.is_(None),
            ).order_by(references.c.updated_at.desc(), references.c.id.asc()).limit(3))
            run_costs = db.fetch(conn, select(
                runs.c.cost_usd, runs.c.cost_cny, runs.c.cny_usd_rate, runs.c.cost_reported, runs.c.usage_breakdown,
            ).where(runs.c.project_id == project_key))
            pricing = load_project_pricing(conn, project_id)
            expense_rows = db.fetch(conn, select(
                expenses.c.amount, expenses.c.currency, expenses.c.usd_rate,
            ).where(expenses.c.project_id == project_key, expenses.c.deleted_at.is_(None)))
            running_runs = db.fetch(conn, select(*running_run_columns).where(
                runs.c.project_id == project_key,
                runs.c.status == "running",
            ).order_by(runs.c.created_at.desc(), runs.c.id.desc()))

        budget_summary = summarize_budget(
            project, task_rows, run_costs, [public_expense(row) for row in expense_rows], pricing,
        )
        def format_running_run(row):
            base = {name: row[name] for name in running_run_base_fields}
            out = with_staleness(base)
            if row.get("usage_breakdown"):
                run_summary = summarize_run_costs(row, pricing)
                out["reported_cost_usd"] = run_summary["reported_cost_usd"]
                out["estimated_cost_usd"] = run_summary["estimated_cost_usd"]
                out["unpriced_usage_items"] = run_summary["unpriced_usage_items"]
            return out

        return {
            "project": project,
            "documents": recent_documents,
            "task_counts": {
                "total": len(task_rows),
                "done": sum(row["status"] == "done" for row in task_rows),
            },
            "upcoming_tasks": upcoming_tasks,
            "references": recent_references,
            "budget": budget_summary,
            "running_runs": [format_running_run(row) for row in running_runs],
        }

    return api
