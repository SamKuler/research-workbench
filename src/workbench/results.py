from decimal import Decimal, localcontext
from functools import lru_cache
from io import StringIO
from json import JSONDecodeError, dumps, loads
from math import isfinite
from pathlib import Path
from statistics import mean
from threading import Lock
from typing import Annotated
from uuid import UUID

import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties, findfont, get_font
from sklearn.metrics import confusion_matrix, f1_score, roc_auc_score
from sqlalchemy import and_, case, func, select

from fastapi import APIRouter, Form, HTTPException, Query, Response, UploadFile
from pydantic import ValidationError

from . import db
from .pins import pinned_at
from .experiments import experiment_run_ids
from .notifications import run_changed
from .costs import run_total_usd
from .access import Principal, authorize, authorize_run, scope
from .artifacts import artifact_view
from .result_schemas import AggregateRequest, ResultPatch, ResultPublish
from .result_data import MAX_IMPORT_BYTES, aggregate_table, parse_table, table_csv

METRIC_DEFINITION = {
    "positive_class": "label 1",
    "tpr": "TP / (TP + FN) for paired labels and predictions; higher is better",
    "fpr": "FP / (FP + TN) for paired labels and predictions; lower is better",
    "f1": "2 TP / (2 TP + FP + FN) for paired labels and predictions",
    "balanced_accuracy": "Mean of positive and negative recall; requires both classes",
    "auroc": "ROC AUC over records with a label and probability score; requires both classes",
    "mean_score": "Arithmetic mean of supplied native benchmark scores",
    "weighted_fitness": "Arithmetic mean of native_score × weight over records containing both",
    "cost_usd": "Cumulative native USD run cost",
    "total_cost_usd": "Native USD plus CNY converted at the recorded rate; null while a positive CNY amount has no rate",
}
_chart_lock = Lock()


def summarize(rows, run):
    pairs = [(row["y_true"], row["y_pred"]) for row in rows
             if row["y_true"] is not None and row["y_pred"] is not None]
    truth, predictions = zip(*pairs) if pairs else ([], [])
    tn, fp, fn, tp = (
        map(int, confusion_matrix(truth, predictions, labels=[0, 1]).ravel())
        if pairs else (0, 0, 0, 0)
    )
    tpr = tp / (tp + fn) if tp + fn else None
    fpr = fp / (fp + tn) if fp + tn else None
    roc_pairs = [(row["y_true"], row["score"]) for row in rows
                 if row["y_true"] is not None and row["score"] is not None]
    roc_truth, roc_scores = zip(*roc_pairs) if roc_pairs else ([], [])
    native_scores = [row["native_score"] for row in rows if row["native_score"] is not None]
    weighted = [(row["native_score"], row["weight"]) for row in rows
                if row["native_score"] is not None and row["weight"] is not None]
    fitness = None
    if weighted:
        with localcontext() as context:
            context.prec = 50
            weighted_sum = sum(Decimal(str(score)) * Decimal(str(weight))
                               for score, weight in weighted)
            fitness = float(weighted_sum / len(weighted))
        if not isfinite(fitness):
            raise HTTPException(422, "Weighted fitness exceeds the supported numeric range")
    metrics = {
        "tpr": tpr,
        "fpr": fpr,
        "f1": float(f1_score(truth, predictions)) if 2 * tp + fp + fn else None,
        "balanced_accuracy": (tpr + 1 - fpr) / 2 if tpr is not None and fpr is not None else None,
        "auroc": float(roc_auc_score(roc_truth, roc_scores)) if len(set(roc_truth)) == 2 else None,
        "mean_score": mean(native_scores) if native_scores else None,
        "weighted_fitness": fitness,
        "cost_usd": run["cost_usd"],
        "total_cost_usd": run_total_usd(run),
    }
    counts = {
        "records": len(rows), "labeled": len(pairs), "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "total": run["total"], "weighted_samples": len(weighted), "scored_samples": len(native_scores),
    }
    return metrics, counts


@lru_cache(maxsize=1)
def title_fonts():
    available = []
    families = ("DejaVu Sans", "Noto Sans CJK SC", "Noto Sans CJK JP",
                "PingFang SC", "Arial Unicode MS", "WenQuanYi Micro Hei")
    for family in families:
        try:
            available.append(findfont(FontProperties(family=family), fallback_to_default=False))
        except ValueError:
            continue
    return available


def chart_title(axes, title):
    visible = title[:90]
    for path in title_fonts():
        font = get_font(path)
        if all(character.isspace() or font.get_char_index(ord(character)) for character in visible):
            axes.set_title(visible, fontproperties=FontProperties(fname=path), parse_math=False)
            return
    axes.set_title("Run classification metrics", parse_math=False)


def render_chart(title, metrics):
    definitions = [
        ("tpr", "TPR"), ("fpr", "FPR ↓"), ("f1", "F1"),
        ("balanced_accuracy", "Balanced\naccuracy"), ("auroc", "AUROC"),
    ]
    with _chart_lock:
        figure = Figure(figsize=(7.2, 3.8), layout="constrained")
        axes = figure.subplots()
        for index, (key, _) in enumerate(definitions):
            value = metrics[key]
            if value is None:
                axes.text(index, 0.04, "N/A", ha="center", color="#53637b")
            else:
                color = "#ad582b" if key == "fpr" else "#285e88"
                axes.bar(index, value, color=color, width=0.6)
                axes.text(index, value + 0.03, f"{value:.2f}", ha="center")
        axes.set_xlim(-0.65, len(definitions) - 0.35)
        axes.set_ylim(0, 1.12)
        axes.set_xticks(range(len(definitions)), [label for _, label in definitions])
        axes.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
        axes.set_ylabel("Metric value")
        chart_title(axes, title)
        axes.grid(axis="y", alpha=0.2)
        target = StringIO()
        figure.savefig(target, format="svg", metadata={"Date": None})
        return target.getvalue()


def publish(conn, run):
    rows = db.fetch(conn, select(db.records).where(db.records.c.run_id == run["id"])
                    .order_by(db.records.c.sample_id))
    metrics, counts = summarize(rows, run)
    last_revision = conn.scalar(select(func.max(db.results.c.revision))
                                .where(db.results.c.id == run["result_id"]))
    conn.execute(db.results.insert().values(
        id=run["result_id"], revision=(last_revision or 0) + 1, project_id=run["project_id"],
        run_id=run["id"], title=run["name"], created_at=db.now(), metrics=metrics, counts=counts,
        status="provisional" if run["status"] == "running" else "final",
        source_config={
            **run["config"], "run_status": run["status"], "metric_definition": METRIC_DEFINITION,
            "cost_reported": run["cost_reported"],
            "cost_cny": run["cost_cny"], "cny_usd_rate": run["cny_usd_rate"],
        },
        chart=render_chart(run["name"], metrics) if counts["labeled"] or metrics["auroc"] is not None else "",
    ))


def result_view(conn, result, *, include_payload=True):
    visible = {key: value for key, value in result.items() if key != "chart"}
    if not include_payload:
        visible["payload"] = {}
    elif "_metric_points_revision" in visible["payload"]:
        points = db.metric_point_versions
        watermark = visible["payload"]["_metric_points_revision"]
        latest = select(points.c.step, func.max(points.c.revision).label("revision")).where(
            points.c.result_id == visible["id"], points.c.revision <= watermark,
        ).group_by(points.c.step).subquery()
        query = select(points.c.step, points.c.value).join(latest, and_(
            points.c.step == latest.c.step, points.c.revision == latest.c.revision,
        )).where(points.c.result_id == visible["id"]).order_by(points.c.step)
        name = visible["source_config"]["metric_name"]
        visible["payload"] = {
            "chart_type": "line", "x_label": "Step", "y_label": name,
            "series": [{"name": name, "points": [
                {"x": point["step"], "y": point["value"]} for point in db.fetch(conn, query)
            ]}],
        }
    elif visible["kind"] in ("image", "file"):
        artifact = db.get(conn, db.artifacts, visible["payload"]["artifact_id"])
        visible["payload"] = {**visible["payload"], "artifact": artifact_view(artifact)}
    return visible


def store_result(conn, run, *, key, title, kind, payload, source_config,
                 expected_revision=None, previous=None):
    if previous is None:
        previous = conn.execute(select(db.results).where(
            db.results.c.run_id == run["id"], db.results.c.key == key,
        ).order_by(db.results.c.revision.desc()).limit(1)).mappings().first()
    current_revision = previous["revision"] if previous else 0
    if expected_revision is not None and expected_revision != current_revision:
        raise HTTPException(409, "Result revision has changed")
    if previous and previous["kind"] != kind:
        raise HTTPException(409, "A result key retains its original kind")
    if "metadata" in source_config:
        prior_source = previous["source_config"] if previous else {}
        if source_config["metadata"] is None:
            source_config["metadata"] = prior_source.get("metadata", {})
        if "lineage" in prior_source and "lineage" not in source_config and previous["payload"] == payload:
            source_config["lineage"] = prior_source["lineage"]
    if kind in ("image", "file"):
        artifact = db.get(conn, db.artifacts, payload["artifact_id"])
        if artifact["project_id"] != run["project_id"] or artifact["run_id"] not in (None, run["id"]):
            raise HTTPException(422, "Artifact must belong to this run or its project")
        if kind == "image" and artifact["mime"] not in ("image/png", "image/jpeg"):
            raise HTTPException(422, "Image results require a PNG or JPEG artifact")
    content = {
        "title": title, "kind": kind, "key": key, "payload": payload,
        "source_config": source_config,
        "status": "provisional" if run["status"] == "running" else "final",
        "metrics": payload["values"] if kind == "metrics" else {},
        "counts": {"rows": len(payload["rows"]), "columns": len(payload["columns"])} if kind == "table" else {},
    }
    if previous and dumps({key: previous[key] for key in content}, sort_keys=True) == dumps(content, sort_keys=True):
        return dict(previous)
    row = {
        **content, "id": previous["id"] if previous else db.new_id(),
        "revision": current_revision + 1, "project_id": run["project_id"],
        "run_id": run["id"], "created_at": db.now(),
    }
    row["chart"] = ""
    conn.execute(db.results.insert().values(**row))
    return row


def publish_metrics(conn, run, names=None, *, changes=()):
    if names is None:
        names = conn.scalars(select(db.metric_history.c.name).where(
            db.metric_history.c.run_id == run["id"],
        ).distinct()).all()
    changed_by_name = {}
    for point in changes:
        changed_by_name.setdefault(point["name"], []).append(point)
    for name in sorted(names):
        previous = conn.execute(select(db.results).where(
            db.results.c.run_id == run["id"], db.results.c.key == f"metric:{name}",
        ).order_by(db.results.c.revision.desc()).limit(1)).mappings().first()
        next_revision = previous["revision"] + 1 if previous else 1
        watermark = previous["payload"].get("_metric_points_revision") if previous else None
        if watermark is None:
            # A legacy snapshot remains immutable; seed the incremental history once.
            points = db.fetch(conn, select(db.metric_history).where(
                db.metric_history.c.run_id == run["id"], db.metric_history.c.name == name,
            ).order_by(db.metric_history.c.step))
        else:
            points = changed_by_name.get(name, [])
        row = store_result(conn, run, key=f"metric:{name}", title=name, kind="chart",
                           payload={"_metric_points_revision": next_revision if points else watermark},
                           source_config={"run_status": run["status"], "metric_name": name})
        if points:
            conn.execute(db.metric_point_versions.insert(), [
                {"result_id": row["id"], "revision": row["revision"],
                 "step": point["step"], "value": point["value"]} for point in points
            ])


def finalize_results(conn, run):
    latest = select(db.results.c.id, func.max(db.results.c.revision).label("revision")).where(
        db.results.c.run_id == run["id"],
    ).group_by(db.results.c.id).subquery()
    query = select(db.results).join(latest, and_(
        db.results.c.id == latest.c.id, db.results.c.revision == latest.c.revision,
    )).where(db.results.c.kind != "classification", db.results.c.status == "provisional")
    for row in db.fetch(conn, query):
        conn.execute(db.results.insert().values(**{
            **row, "revision": row["revision"] + 1, "status": "final", "created_at": db.now(),
            "source_config": {**row["source_config"], "run_status": run["status"]},
        }))


def group_by_condition(query, pinned_first):
    """Keep each experiment and its conditions contiguous before paginating."""
    r, run = db.results.c, db.runs.c
    child = db.experiments.alias("condition")
    parent = db.experiments.alias("parent")
    archive = and_(run.experiment_id.is_(None),
                   func.coalesce(run.config["kind"].as_string(), "") == "meeting_archive")
    order = []
    if pinned_first:
        pin = pinned_at(db.results, "result")
        # The UI has two separate groups without a parent: unassigned and historical runs.
        order.append(func.max(pin).over(partition_by=(parent.c.id, archive)).desc())
    order.extend([parent.c.id.is_(None), archive, parent.c.created_at, parent.c.id])
    if pinned_first:
        order.append(func.max(pin).over(partition_by=func.coalesce(child.c.id, run.id)).desc())
    return (query.join(db.runs, run.id == r.run_id)
            .outerjoin(child, and_(child.c.id == run.experiment_id, child.c.project_id == r.project_id))
            .outerjoin(parent, and_(parent.c.id == child.c.parent_id, parent.c.project_id == r.project_id))
            .add_columns(parent.c.id.label("parent_id"),
                         case((parent.c.deleted_at.is_(None), parent.c.title)).label("parent_title"),
                         child.c.id.label("experiment_id"),
                         case((child.c.deleted_at.is_(None), child.c.title)).label("experiment_title"),
                         run.name.label("run_name"), archive.label("is_archive"))
            .order_by(*order, child.c.created_at, child.c.id,
                      case((parent.c.id.is_(None), run.created_at)).desc(),
                      case((parent.c.id.is_(None), run.id))))


def router(engine, artifact_directory: Path | None = None):
    api = APIRouter()
    results = db.results
    public_columns = [column for column in results.columns if column.name != "chart"]

    @api.get("/results")
    def list_results(actor: Principal, project_id: UUID | None = None, run_id: UUID | None = None,
                     kind: str | None = None, search: str | None = None, experiment_id: UUID | None = None,
                     limit: Annotated[int, Query(ge=1, le=1000)] = 200,
                     offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0, include_payload: bool = False,
                     pinned_first: bool = False, group_by_experiment: bool = False,
                     hide_empty_summaries: bool = False):
        latest_query = select(results.c.id, func.max(results.c.revision).label("revision"))
        with engine.connect() as conn:
            latest = scope(conn, actor, latest_query, results.c.project_id, project_id)
            if run_id is not None:
                authorize_run(conn, actor, db.get(conn, db.runs, run_id))
                latest = latest.where(results.c.run_id == str(run_id))
            if experiment_id is not None:
                latest = latest.where(results.c.run_id.in_(experiment_run_ids(conn, actor, experiment_id, project_id)))
            latest = latest.group_by(results.c.id).subquery()
            columns = public_columns if include_payload else [column for column in public_columns if column.name != "payload"]
            query = select(*columns).join(
                latest, and_(results.c.id == latest.c.id, results.c.revision == latest.c.revision)
            )
            if kind is not None:
                query = query.where(results.c.kind == kind)
            if search:
                query = query.where(results.c.title.icontains(search, autoescape=True) |
                                    results.c.key.icontains(search, autoescape=True))
            if hide_empty_summaries:
                query = query.where(~and_(results.c.key == "summary", results.c.kind == "classification",
                                          func.coalesce(results.c.counts["records"].as_integer(), -1) == 0))
            if group_by_experiment:
                query = group_by_condition(query, pinned_first)
            if pinned_first:
                query = query.order_by(pinned_at(results, "result").desc())
            query = query.order_by(results.c.created_at.desc(), results.c.id).limit(limit).offset(offset)
            return [result_view(conn, row, include_payload=include_payload) for row in db.fetch(conn, query)]

    def load_version(conn, result_id, revision, actor):
        query = select(results).where(results.c.id == str(result_id))
        if revision is not None:
            query = query.where(results.c.revision == revision)
        row = conn.execute(query.order_by(results.c.revision.desc()).limit(1)).mappings().first()
        if row is None:
            raise HTTPException(404, "Result revision not found")
        authorize(conn, actor, row["project_id"])
        return dict(row)

    def publish_custom(conn, run_id, request, actor, *, lineage=None):
        run = db.get(conn, db.runs, run_id)
        authorize_run(conn, actor, run, "runs:write")
        source = {"metadata": request.metadata if "metadata" in request.model_fields_set else None,
                  "run_status": run["status"]}
        if lineage is not None:
            source["lineage"] = lineage
        row = store_result(conn, run, key=request.key, title=request.title, kind=request.kind,
                           payload=request.payload, source_config=source,
                           expected_revision=request.expected_revision)
        run = db.update(conn, db.runs, run["id"], {"heartbeat_at": db.now()})
        run_changed(conn, run)
        return result_view(conn, row)

    @api.post("/runs/{run_id}/results")
    def create_result(run_id: UUID, payload: ResultPublish, actor: Principal):
        with db.write_transaction(engine) as conn:
            return publish_custom(conn, run_id, payload, actor)

    @api.post("/runs/{run_id}/results/import", max_body_size=MAX_IMPORT_BYTES + 64 * 1024)
    def import_result(run_id: UUID, actor: Principal, file: UploadFile,
                      key: Annotated[str, Form()], title: Annotated[str, Form()],
                      metadata: Annotated[str | None, Form()] = None,
                      expected_revision: Annotated[int | None, Form(ge=0, le=2**63 - 1)] = None):
        with engine.connect() as conn:
            authorize_run(conn, actor, db.get(conn, db.runs, run_id), "runs:write")
        content = file.file.read(MAX_IMPORT_BYTES + 1)
        table = parse_table(content, file.filename or "")
        try:
            request = ResultPublish(key=key, title=title, kind="table", payload=table,
                                    **({"metadata": loads(metadata)} if metadata is not None else {}),
                                    expected_revision=expected_revision)
        except (JSONDecodeError, ValidationError) as exc:
            raise HTTPException(422, str(exc)) from None
        with db.write_transaction(engine) as conn:
            return publish_custom(conn, run_id, request, actor)

    @api.get("/results/{result_id}")
    def read_result(result_id: UUID, actor: Principal,
                    revision: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None):
        with engine.connect() as conn:
            return result_view(conn, load_version(conn, result_id, revision, actor))

    @api.patch("/results/{result_id}")
    def edit_result(result_id: UUID, payload: ResultPatch, actor: Principal):
        with db.write_transaction(engine) as conn:
            current = load_version(conn, result_id, None, actor)
            run = db.get(conn, db.runs, current["run_id"])
            authorize_run(conn, actor, run, "runs:write")
            if current["key"] == "summary" or current["key"].startswith("metric:"):
                raise HTTPException(422, "Automatic results are maintained by the run")
            source = current["source_config"]
            row = store_result(
                conn, run, previous=current, expected_revision=payload.expected_revision,
                key=current["key"], kind=current["kind"], title=payload.title or current["title"],
                payload=current["payload"],
                source_config={**source, "metadata": {**source.get("metadata", {}), **payload.metadata}},
            )
            return result_view(conn, row)

    @api.get("/results/{result_id}/versions")
    def list_versions(result_id: UUID, actor: Principal,
                      limit: Annotated[int, Query(ge=1, le=1000)] = 100,
                      offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0):
        with engine.connect() as conn:
            load_version(conn, result_id, None, actor)
            fields = [results.c[name] for name in ("id", "revision", "title", "kind", "key", "status", "created_at")]
            return db.fetch(conn, select(*fields).where(results.c.id == str(result_id))
                            .order_by(results.c.revision.desc()).limit(limit).offset(offset))

    @lru_cache(maxsize=16)
    def snapshot(serialized):
        from .result_render import render_result
        row = loads(serialized)
        if row["kind"] == "classification":
            values = {key: value for key, value in row["metrics"].items()
                      if value is not None and (key not in ("cost_usd", "total_cost_usd")
                                                or row["source_config"].get("cost_reported"))}
            row = {**row, "kind": "metrics", "payload": {"values": values}}
        return render_result(row, artifact_directory)

    @api.get("/results/{result_id}/chart.svg")
    def read_chart(result_id: UUID, actor: Principal,
                   revision: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None):
        with engine.connect() as conn:
            row = load_version(conn, result_id, revision, actor)
            visible = result_view(conn, row) if not row["chart"] else None
        chart = row["chart"] or snapshot(dumps(visible, sort_keys=True))
        return Response(chart, media_type="image/svg+xml", headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        })

    @api.get("/results/{result_id}/export")
    def export_result(result_id: UUID, actor: Principal, format: str = "json",
                      revision: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None):
        with engine.connect() as conn:
            row = result_view(conn, load_version(conn, result_id, revision, actor))
        if format == "json":
            content, mime = dumps(row, ensure_ascii=False, allow_nan=False), "application/json"
        elif format == "csv" and row["kind"] == "table":
            content, mime = table_csv(row["payload"]), "text/csv; charset=utf-8"
        else:
            raise HTTPException(422, "Export supports JSON for any result or CSV for tables")
        return Response(content, media_type=mime, headers={
            "Content-Disposition": f'attachment; filename="{result_id}-v{row["revision"]}.{format}"',
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
        })

    @api.post("/results/{result_id}/aggregate")
    def aggregate_result(result_id: UUID, payload: AggregateRequest, actor: Principal):
        with db.write_transaction(engine) as conn:
            source = load_version(conn, result_id, payload.revision, actor)
            authorize_run(conn, actor, db.get(conn, db.runs, source["run_id"]), "runs:write")
            if source["kind"] != "table":
                raise HTTPException(422, "Aggregation requires a table result")
            if payload.key == source["key"]:
                raise HTTPException(422, "Aggregation output requires a distinct result key")
            try:
                request = ResultPublish(key=payload.key, title=payload.title, kind="table",
                                        payload=aggregate_table(source["payload"], payload),
                                        expected_revision=payload.expected_revision)
            except (ValidationError, OverflowError) as exc:
                raise HTTPException(422, str(exc)) from None
            lineage = {"result_id": source["id"], "revision": source["revision"], "recipe": {
                "group_by": payload.group_by,
                "aggregations": [item.model_dump(by_alias=True) for item in payload.aggregations],
            }}
            return publish_custom(conn, source["run_id"], request, actor, lineage=lineage)

    return api
