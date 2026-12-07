from collections import defaultdict
from datetime import datetime, timezone
from math import fsum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select

from . import db
from .access import Principal, authorize, scope
from .costs import (
    aggregate_breakdowns, expense_amount_usd, load_project_pricing, public_expense,
    run_effective_usd, run_has_missing_cost, run_reported_usd_with_breakdown,
    run_total_usd, summarize_run_costs,
)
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


def native_run_costs(runs, summaries=None):
    usd = (
        fsum(summary["reported_cost_usd"] for summary in summaries)
        if summaries is not None
        else fsum(run["cost_usd"] for run in runs)
    )
    return {"USD": usd, "CNY": fsum(run["cost_cny"] for run in runs)}


def summarize_budget(project, project_tasks, project_runs, project_expenses, pricing_map=None, run_summaries=None):
    pricing = pricing_map or {}
    task_budgets = [task["budget_usd"] for task in project_tasks if task["budget_usd"] is not None]
    allocated = fsum(task_budgets)
    summaries = run_summaries if run_summaries is not None else [
        summarize_run_costs(run, pricing) for run in project_runs
    ]
    reported_run_cost = fsum(
        run_reported_usd_with_breakdown(run, pricing, summary)
        for run, summary in zip(project_runs, summaries)
    )
    estimated_cost = fsum(summary["estimated_cost_usd"] for summary in summaries)
    run_cost = fsum((reported_run_cost, estimated_cost))
    expense_cost = fsum(expense["amount_usd"] or 0 for expense in project_expenses)
    reported_cost = fsum((reported_run_cost, expense_cost))
    spent = fsum((run_cost, expense_cost))
    budget = project["budget_usd"]
    unconverted = sum(run_total_usd(run) is None for run in project_runs) + sum(
        expense["amount_usd"] is None for expense in project_expenses)
    native_costs = native_run_costs(project_runs, summaries)
    for currency in native_costs:
        native_costs[currency] = fsum((native_costs[currency], *(expense["amount"]
            for expense in project_expenses if expense["currency"] == currency)))
    unpriced_runs = sum(summary["unpriced_usage_items"] > 0 for summary in summaries)
    unpriced_usage_items = sum(summary["unpriced_usage_items"] for summary in summaries)
    unreported_runs = sum(
        not run["cost_reported"] and not run.get("usage_breakdown")
        for run in project_runs
    )
    component_breakdown, resource_breakdown = aggregate_breakdowns(
        project_tasks, project_runs, pricing, run_summaries=summaries,
    )
    return {
        "budget_usd": budget, "allocated_usd": allocated,
        "unallocated_usd": None if budget is None else budget - allocated,
        "reported_run_cost_usd": reported_run_cost,
        "reported_cost_usd": reported_cost,
        "estimated_cost_usd": estimated_cost,
        "run_cost_usd": run_cost, "expense_cost_usd": expense_cost, "spent_usd": spent,
        "remaining_usd": None if budget is None or unconverted else budget - spent,
        "native_costs": native_costs, "unconverted_items": unconverted,
        "unreported_runs": unreported_runs,
        "unpriced_runs": unpriced_runs,
        "unpriced_usage_items": unpriced_usage_items,
        "task_budgets_set": len(task_budgets), "task_count": len(project_tasks),
        "component_breakdown": component_breakdown,
        "resource_breakdown": resource_breakdown,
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
            pricing = load_project_pricing(conn, project_id)
            project_tasks = db.fetch(conn, select(tasks.c.id, tasks.c.title, tasks.c.budget_usd, tasks.c.budget_breakdown)
                                     .where(tasks.c.project_id == project_key, tasks.c.deleted_at.is_(None))
                                     .order_by(tasks.c.created_at, tasks.c.id))
            project_runs = db.fetch(conn, select(
                runs.c.task_id, runs.c.cost_usd, runs.c.cost_cny, runs.c.cny_usd_rate, runs.c.cost_reported,
                runs.c.usage_breakdown, runs.c.created_at, runs.c.finished_at,
            ).where(runs.c.project_id == project_key))
            project_expenses = db.fetch(conn, select(expenses)
                                        .where(expenses.c.project_id == project_key, expenses.c.deleted_at.is_(None))
                                        .order_by(expenses.c.date.desc(), expenses.c.created_at.desc()))
        project_expenses = [public_expense(expense) for expense in project_expenses]
        task_runs = defaultdict(list)
        daily_runs, daily_expenses = defaultdict(list), defaultdict(list)
        run_summaries = []
        for run in project_runs:
            run_summary = summarize_run_costs(run, pricing)
            run_summaries.append(run_summary)
            task_runs[run["task_id"]].append((run, run_summary))
            day = datetime.fromisoformat(run["finished_at"] or run["created_at"]).astimezone(timezone.utc).date().isoformat()
            daily_runs[day].append(run_effective_usd(run, pricing, run_summary))
        for expense in project_expenses:
            daily_expenses[expense["date"]].append(expense["amount_usd"] or 0)
        summary = summarize_budget(
            project, project_tasks, project_runs, project_expenses, pricing, run_summaries=run_summaries,
        )
        return {
            "project_id": project_key,
            **summary,
            "tasks": [{
                "task_id": task["id"], "title": task["title"], "budget_usd": task["budget_usd"],
                "spent_usd": fsum(run_effective_usd(run, pricing, s) for run, s in task_runs[task["id"]]),
                "native_costs": native_run_costs(
                    [run for run, _ in task_runs[task["id"]]],
                    [s for _, s in task_runs[task["id"]]],
                ),
                "unconverted_items": sum(run_total_usd(run) is None for run, _ in task_runs[task["id"]]),
                "run_count": len(task_runs[task["id"]]),
                "unreported_runs": sum(run_has_missing_cost(run, pricing, s) for run, s in task_runs[task["id"]]),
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
