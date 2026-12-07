from collections import defaultdict
from datetime import datetime, timezone
from math import fsum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select

from . import db
from .access import Principal, authorize, scope
from .costs import expense_amount_usd, public_expense, reported_run_usd, run_total_usd
from .schemas import ExpenseCreate, ExpensePut


def expense_changes(values, current=None):
    current = current or {}
    changes = dict(values)
    currency = changes.get("currency", current.get("currency", "USD"))
    legacy_amount = changes.pop("amount_usd", None)
    if legacy_amount is not None:
        if currency != "USD":
            raise HTTPException(422, "Legacy amount_usd requires USD currency")
        changes["amount"] = legacy_amount
    amount = changes.get("amount", current.get("amount"))
    if currency == "USD":
        if changes.get("usd_rate") not in (None, 1):
            raise HTTPException(422, "USD currency uses an exchange rate of 1")
        rate = 1.0
    else:
        previous_rate = current.get("usd_rate") if current.get("currency") == currency else None
        rate = changes.get("usd_rate", previous_rate)
    changes.update(amount=amount, currency=currency, usd_rate=rate)
    changes["amount_usd"] = expense_amount_usd(changes) or 0
    return changes


def native_run_costs(runs):
    return {"USD": fsum(run["cost_usd"] for run in runs),
            "CNY": fsum(run["cost_cny"] for run in runs)}


def summarize_budget(project, project_tasks, project_runs, project_expenses):
    task_budgets = [task["budget_usd"] for task in project_tasks if task["budget_usd"] is not None]
    allocated = fsum(task_budgets)
    run_cost = fsum(reported_run_usd(run) for run in project_runs)
    expense_cost = fsum(expense["amount_usd"] or 0 for expense in project_expenses)
    spent = fsum((run_cost, expense_cost))
    budget = project["budget_usd"]
    unconverted = sum(run_total_usd(run) is None for run in project_runs) + sum(
        expense["amount_usd"] is None for expense in project_expenses)
    native_costs = native_run_costs(project_runs)
    for currency in native_costs:
        native_costs[currency] = fsum((native_costs[currency], *(expense["amount"]
            for expense in project_expenses if expense["currency"] == currency)))
    return {
        "budget_usd": budget, "allocated_usd": allocated,
        "unallocated_usd": None if budget is None else budget - allocated,
        "run_cost_usd": run_cost, "expense_cost_usd": expense_cost, "spent_usd": spent,
        "remaining_usd": None if budget is None or unconverted else budget - spent,
        "native_costs": native_costs, "unconverted_items": unconverted,
        "unreported_runs": sum(not run["cost_reported"] for run in project_runs),
        "task_budgets_set": len(task_budgets), "task_count": len(project_tasks),
    }


def router(engine):
    api = APIRouter()
    expenses, runs, tasks = db.expenses, db.runs, db.tasks

    @api.get("/budget")
    def project_budget(project_id: UUID, actor: Principal):
        project_key = str(project_id)
        with engine.connect() as conn:
            conn.exec_driver_sql("BEGIN")
            authorize(conn, actor, project_id)
            project = db.get(conn, db.projects, project_id)
            project_tasks = db.fetch(conn, select(tasks.c.id, tasks.c.title, tasks.c.budget_usd)
                                     .where(tasks.c.project_id == project_key, tasks.c.deleted_at.is_(None))
                                     .order_by(tasks.c.created_at, tasks.c.id))
            project_runs = db.fetch(conn, select(
                runs.c.task_id, runs.c.cost_usd, runs.c.cost_cny, runs.c.cny_usd_rate, runs.c.cost_reported,
                runs.c.created_at, runs.c.finished_at,
            ).where(runs.c.project_id == project_key))
            project_expenses = db.fetch(conn, select(expenses)
                                        .where(expenses.c.project_id == project_key, expenses.c.deleted_at.is_(None))
                                        .order_by(expenses.c.date.desc(), expenses.c.created_at.desc()))
        project_expenses = [public_expense(expense) for expense in project_expenses]
        task_runs = defaultdict(list)
        daily_runs, daily_expenses = defaultdict(list), defaultdict(list)
        for run in project_runs:
            task_runs[run["task_id"]].append(run)
            day = datetime.fromisoformat(run["finished_at"] or run["created_at"]).astimezone(timezone.utc).date().isoformat()
            daily_runs[day].append(reported_run_usd(run))
        for expense in project_expenses:
            daily_expenses[expense["date"]].append(expense["amount_usd"] or 0)
        summary = summarize_budget(project, project_tasks, project_runs, project_expenses)
        return {
            "project_id": project_key,
            **summary,
            "tasks": [{
                "task_id": task["id"], "title": task["title"], "budget_usd": task["budget_usd"],
                "spent_usd": fsum(reported_run_usd(run) for run in task_runs[task["id"]]),
                "native_costs": native_run_costs(task_runs[task["id"]]),
                "unconverted_items": sum(run_total_usd(run) is None for run in task_runs[task["id"]]),
                "run_count": len(task_runs[task["id"]]),
                "unreported_runs": sum(not run["cost_reported"] for run in task_runs[task["id"]]),
            } for task in project_tasks],
            "expenses": project_expenses,
            "daily_spend": [{
                "date": day, "run_cost_usd": fsum(daily_runs[day]),
                "expense_cost_usd": fsum(daily_expenses[day]),
                "total_usd": fsum((*daily_runs[day], *daily_expenses[day])),
            } for day in sorted(daily_runs.keys() | daily_expenses.keys())],
        }

    @api.get("/expenses")
    def list_expenses(actor: Principal, project_id: UUID | None = None):
        query = select(expenses).where(expenses.c.deleted_at.is_(None)).order_by(expenses.c.date.desc(), expenses.c.created_at.desc())
        with engine.connect() as conn:
            return [public_expense(expense) for expense in db.fetch(
                conn, scope(conn, actor, query, expenses.c.project_id, project_id))]

    @api.post("/expenses")
    def create_expense(payload: ExpenseCreate, actor: Principal):
        with db.write_transaction(engine) as conn:
            authorize(conn, actor, payload.project_id, "tasks:write")
            db.get(conn, db.projects, payload.project_id)
            timestamp = db.now()
            values = expense_changes(payload.values())
            return public_expense(db.create(conn, expenses, id=db.new_id(), **values, version=1,
                                            created_at=timestamp, updated_at=timestamp))

    @api.put("/expenses/{expense_id}")
    def save_expense(expense_id: UUID, payload: ExpensePut, actor: Principal):
        with db.write_transaction(engine) as conn:
            expense = db.get(conn, expenses, expense_id)
            authorize(conn, actor, expense["project_id"], "tasks:write")
            if expense["version"] != payload.version:
                raise HTTPException(409, "Expense version has changed")
            changes = expense_changes(payload.values(patch=True), expense)
            changes.update(version=expense["version"] + 1, updated_at=db.now())
            return public_expense(db.update(conn, expenses, expense_id, changes))

    @api.delete("/expenses/{expense_id}", status_code=204)
    def delete_expense(expense_id: UUID, actor: Principal, version: Annotated[int, Query(ge=1)]):
        with db.write_transaction(engine) as conn:
            expense = db.get(conn, expenses, expense_id)
            authorize(conn, actor, expense["project_id"], "tasks:write")
            if expense["version"] != version:
                raise HTTPException(409, "Expense version has changed")
            conn.execute(expenses.update().where(expenses.c.id == str(expense_id)).values(deleted_at=db.now(), updated_at=db.now(), version=expense["version"] + 1))
        return Response(status_code=204)

    return api
