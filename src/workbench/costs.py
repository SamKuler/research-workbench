from collections import defaultdict
from math import fsum, isfinite

from sqlalchemy import select

from . import db


def cny_in_usd(amount, rate):
    if amount == 0:
        return 0.0
    return None if rate is None else amount * rate


def run_total_usd(run):
    converted = cny_in_usd(run["cost_cny"], run["cny_usd_rate"])
    return None if converted is None else run["cost_usd"] + converted


def reported_run_usd(run):
    return run["cost_usd"] + (cny_in_usd(run["cost_cny"], run["cny_usd_rate"]) or 0)


def expense_amount_usd(expense):
    if expense["currency"] == "USD":
        return expense["amount"]
    return cny_in_usd(expense["amount"], expense["usd_rate"])


def public_expense(expense):
    return {**expense, "amount_usd": expense_amount_usd(expense)}


def public_pricing_item(row):
    return {
        "resource": row["resource"],
        "rates": [
            {
                "metric": rate["metric"],
                "unit_size": rate["unit_size"],
                "usd_per_unit": rate["usd_per_unit"],
            }
            for rate in (row["rates"] or ())
        ],
    }


def load_project_pricing(conn, project_id):
    rows = db.fetch(
        conn,
        select(db.project_pricing)
        .where(db.project_pricing.c.project_id == str(project_id))
        .order_by(db.project_pricing.c.resource.asc()),
    )
    return {row["resource"]: public_pricing_item(row) for row in rows}


def load_pricing_by_projects(conn, project_ids):
    ids = sorted({str(pid) for pid in project_ids if pid})
    if not ids:
        return {}
    rows = db.fetch(
        conn,
        select(db.project_pricing)
        .where(db.project_pricing.c.project_id.in_(ids))
        .order_by(db.project_pricing.c.resource.asc()),
    )
    by_project = {pid: {} for pid in ids}
    for row in rows:
        by_project[row["project_id"]][row["resource"]] = public_pricing_item(row)
    return by_project


def normalize_usage_item(item):
    raw_metrics = item.get("metrics") or {}
    return {
        "component": item["component"],
        "resource": item["resource"],
        "metrics": {key: float(value) for key, value in raw_metrics.items()},
        "cost_usd": item.get("cost_usd"),
        "cost_source": item.get("cost_source"),
    }


def _safe_fsum(values):
    try:
        total = fsum(values)
    except OverflowError:
        return None
    return total if isfinite(total) else None


def estimate_usage_item(item, rule):
    if rule is None:
        return None, []
    rates_by_metric = {rate["metric"]: rate for rate in (rule.get("rates") or ())}
    metrics = item.get("metrics") or {}
    parts = []
    billed = []
    for metric, value in metrics.items():
        rate = rates_by_metric.get(metric)
        if rate is None:
            continue
        unit_size = rate.get("unit_size")
        usd_per_unit = rate.get("usd_per_unit")
        if (
            unit_size is None
            or usd_per_unit is None
            or not isfinite(value)
            or not isfinite(unit_size)
            or not isfinite(usd_per_unit)
            or unit_size <= 0
            or usd_per_unit < 0
            or value < 0
        ):
            return None, []
        part = (value / unit_size) * usd_per_unit
        if not isfinite(part):
            return None, []
        billed.append(metric)
        parts.append(part)
    if not billed:
        return None, []
    total = _safe_fsum(parts)
    if total is None:
        return None, []
    return total, sorted(billed)


def resolve_usage_item(item, pricing_map):
    base = normalize_usage_item(item)
    raw_cost = base["cost_usd"]
    raw_source = base["cost_source"]

    if raw_cost is not None:
        if raw_source == "estimated":
            estimated = float(raw_cost)
            effective = estimated
            resolved_source = "estimated"
            billed_metrics = []
        else:
            estimated = None
            effective = float(raw_cost)
            resolved_source = "reported"
            billed_metrics = []
    else:
        estimated, billed_metrics = estimate_usage_item(base, pricing_map.get(base["resource"]))
        if estimated is not None:
            effective = estimated
            resolved_source = "estimated"
        else:
            effective = None
            resolved_source = "unpriced"

    return {
        **base,
        "estimated_cost_usd": estimated,
        "effective_cost_usd": effective,
        "resolved_cost_source": resolved_source,
        "billed_metrics": billed_metrics,
    }


def resolve_usage_breakdown(breakdown, pricing_map):
    if breakdown is None:
        return None
    return [resolve_usage_item(item, pricing_map) for item in breakdown]


def summarize_run_costs(run, pricing_map):
    resolved = resolve_usage_breakdown(run.get("usage_breakdown"), pricing_map)
    if not resolved:
        return {
            "usage_breakdown": resolved,
            "reported_cost_usd": float(run["cost_usd"]),
            "estimated_cost_usd": 0.0,
            "unpriced_usage_items": 0,
        }
    items_reported = _safe_fsum(
        item["cost_usd"] for item in resolved if item["resolved_cost_source"] == "reported"
    ) or 0.0
    items_estimated = _safe_fsum(
        item["estimated_cost_usd"] for item in resolved if item["resolved_cost_source"] == "estimated"
    ) or 0.0
    unpriced = sum(1 for item in resolved if item["resolved_cost_source"] == "unpriced")
    reported_usd = max(float(run["cost_usd"]), items_reported)
    if run["cost_reported"] and float(run["cost_usd"]) > items_reported + 1e-9:
        return {
            "usage_breakdown": resolved,
            "reported_cost_usd": reported_usd,
            "estimated_cost_usd": 0.0,
            "unpriced_usage_items": 0,
        }
    return {
        "usage_breakdown": resolved,
        "reported_cost_usd": reported_usd,
        "estimated_cost_usd": items_estimated,
        "unpriced_usage_items": unpriced,
    }


def run_reported_usd_with_breakdown(run, pricing_map, summary=None):
    info = summary if summary is not None else summarize_run_costs(run, pricing_map)
    return info["reported_cost_usd"] + (cny_in_usd(run["cost_cny"], run["cny_usd_rate"]) or 0.0)


def run_effective_usd(run, pricing_map, summary=None):
    info = summary if summary is not None else summarize_run_costs(run, pricing_map)
    return run_reported_usd_with_breakdown(run, pricing_map, info) + info["estimated_cost_usd"]


def run_has_missing_cost(run, pricing_map, summary=None):
    info = summary if summary is not None else summarize_run_costs(run, pricing_map)
    if run.get("usage_breakdown"):
        return info["unpriced_usage_items"] > 0
    return not run["cost_reported"]


def aggregate_breakdowns(project_tasks, project_runs, pricing_map, run_summaries=None):
    def new_bucket(key):
        return {
            "key": key,
            "budget_usd_values": [],
            "limits": defaultdict(list),
            "metrics": defaultdict(list),
            "reported_cost_values": [],
            "estimated_cost_values": [],
            "unpriced_items": 0,
            "peers": set(),
        }

    comp_buckets = {}
    res_buckets = {}

    def bucket_for(store, key):
        if key not in store:
            store[key] = new_bucket(key)
        return store[key]

    for task in project_tasks:
        for item in task.get("budget_breakdown") or ():
            comp, res = item["component"], item["resource"]
            for store, primary, peer in ((comp_buckets, comp, res), (res_buckets, res, comp)):
                bucket = bucket_for(store, primary)
                bucket["peers"].add(peer)
                if item.get("budget_usd") is not None:
                    bucket["budget_usd_values"].append(item["budget_usd"])
                for metric, limit in (item.get("limits") or {}).items():
                    if limit is not None:
                        bucket["limits"][metric].append(float(limit))

    summaries = run_summaries if run_summaries is not None else [
        summarize_run_costs(run, pricing_map) for run in project_runs
    ]
    for run, summary in zip(project_runs, summaries):
        resolved = summary["usage_breakdown"] or ()
        items_reported = _safe_fsum(
            item["cost_usd"] for item in resolved if item["resolved_cost_source"] == "reported"
        ) or 0.0
        covered_by_total = bool(run.get("cost_reported") and float(run["cost_usd"]) > items_reported + 1e-9)
        for item in resolved:
            comp, res = item["component"], item["resource"]
            for store, primary, peer in ((comp_buckets, comp, res), (res_buckets, res, comp)):
                bucket = bucket_for(store, primary)
                bucket["peers"].add(peer)
                if item["resolved_cost_source"] == "reported":
                    bucket["reported_cost_values"].append(item["cost_usd"])
                elif not covered_by_total:
                    if item["resolved_cost_source"] == "estimated":
                        bucket["estimated_cost_values"].append(item["estimated_cost_usd"])
                    else:
                        bucket["unpriced_items"] += 1
                for metric, value in (item.get("metrics") or {}).items():
                    if value is not None:
                        bucket["metrics"][metric].append(float(value))

    def finalize(store, label_field, peers_field, *, include_pricing=False):
        rows = []
        for key, b in store.items():
            reported = fsum(b["reported_cost_values"])
            estimated = fsum(b["estimated_cost_values"])
            total_cost = fsum((reported, estimated))
            row = {
                "key": key,
                label_field: key,
                "budget_usd": fsum(b["budget_usd_values"]) if b["budget_usd_values"] else None,
                "limits": {metric: fsum(vals) for metric, vals in sorted(b["limits"].items())},
                "metrics": {metric: fsum(vals) for metric, vals in sorted(b["metrics"].items())},
                "reported_cost_usd": reported,
                "estimated_cost_usd": estimated,
                "total_cost_usd": total_cost,
                "unpriced_items": b["unpriced_items"],
                peers_field: sorted(b["peers"]),
            }
            if include_pricing:
                row["has_pricing"] = key in pricing_map
            rows.append(row)
        rows.sort(key=lambda r: (-r["total_cost_usd"], -(r["budget_usd"] if r["budget_usd"] is not None else -1.0), r["key"]))
        return rows

    return (
        finalize(comp_buckets, "component", "resources"),
        finalize(res_buckets, "resource", "components", include_pricing=True),
    )
