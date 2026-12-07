"""Transactional project notifications and heartbeat episode detection."""
from datetime import datetime, timedelta, timezone
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.sqlite import insert

from . import db
from .access import Principal

STALE_AFTER = timedelta(seconds=120)
MENTION = re.compile(r"(?<![\w@.+-])@([a-zA-Z0-9_.-]+)(?![\w@])")


def active_recipients(conn, project_id, user_ids):
    users, members = db.users, db.memberships
    return set(conn.scalars(select(users.c.id).join(
        members, members.c.user_id == users.c.id,
    ).where(members.c.project_id == project_id, users.c.id.in_(set(user_ids) - {None}),
            users.c.disabled_at.is_(None))))


def emit(conn, *, project_id, recipients, kind, target_kind, target_id, event_key, title, body=""):
    for user_id in active_recipients(conn, project_id, recipients):
        conn.execute(insert(db.notifications).values(
            id=db.new_id(), user_id=user_id, project_id=project_id, kind=kind,
            target_kind=target_kind, target_id=target_id, event_key=event_key,
            title=title, body=body[:400], created_at=db.now(),
        ).on_conflict_do_nothing(index_elements=["user_id", "event_key"]))


def actor_user(conn, actor):
    if actor.user:
        return actor.user["id"]
    return conn.scalar(select(db.api_tokens.c.member_user_id).where(
        db.api_tokens.c.id == actor.token["id"],
    )) if actor.token else None


def comment_changed(conn, document, comment, actor, *, previous_body=None):
    names = {name.lower() for name in MENTION.findall(comment["body"])}
    if previous_body is not None:
        names -= {name.lower() for name in MENTION.findall(previous_body)}
    mentioned = set(conn.scalars(select(db.users.c.id).where(db.users.c.username.in_(names))))
    sender = actor_user(conn, actor)
    reply_to = None
    if previous_body is None and comment["parent_id"]:
        parent = conn.execute(select(db.document_comments).where(
            db.document_comments.c.id == comment["parent_id"],
            db.document_comments.c.deleted_at.is_(None),
        )).mappings().first()
        if parent:
            reply_to = parent["actor_user_id"]
            if reply_to is None and parent["actor_token_id"]:
                reply_to = conn.scalar(select(db.api_tokens.c.member_user_id).where(
                    db.api_tokens.c.id == parent["actor_token_id"],
                ))
    for recipient in (mentioned | {reply_to}) - {None, sender}:
        mention = recipient in mentioned
        emit(conn, project_id=document["project_id"], recipients=[recipient],
             kind="comment_mention" if mention else "comment_reply", target_kind="comment",
             target_id=comment["id"], event_key=f"comment:{comment['id']}",
             title=f"{comment['author_name']} {'提到了你' if mention else '回复了你的评论'} · {document['title']}",
             body=comment["body"])


def notify_assignment(conn, task, actor, event_key):
    recipient = task["assignee_user_id"]
    if recipient != actor_user(conn, actor):
        emit(conn, project_id=task["project_id"], recipients=[recipient], kind="task_assigned",
             target_kind="task", target_id=task["id"], event_key=event_key,
             title=f"任务已分配给你 · {task['title']}")


def run_recipients(conn, run):
    recipients = {run["actor_user_id"]}
    if run["actor_token_id"]:
        recipients.add(conn.scalar(select(db.api_tokens.c.member_user_id).where(
            db.api_tokens.c.id == run["actor_token_id"],
        )))
    if run["task_id"]:
        task = conn.execute(select(db.tasks).where(db.tasks.c.id == run["task_id"],
                                                  db.tasks.c.deleted_at.is_(None))).mappings().first()
        if task:
            recipients.add(task["assignee_user_id"])
    return recipients


def run_changed(conn, run):
    """Call after every accepted run communication, including metrics/results."""
    notices = db.notifications
    stale = (run["status"] == "running" and datetime.now(timezone.utc)
             - datetime.fromisoformat(run["heartbeat_at"]) > STALE_AFTER)
    episode = f"run-stale:{run['id']}:{run['heartbeat_at']}"
    resolved = notices.update().where(notices.c.target_kind == "run", notices.c.target_id == run["id"],
                                      notices.c.kind == "run_stale", notices.c.resolved_at.is_(None))
    if stale:
        resolved = resolved.where(notices.c.event_key != episode)
    conn.execute(resolved.values(resolved_at=db.now()))
    if run["status"] == "failed":
        emit(conn, project_id=run["project_id"], recipients=run_recipients(conn, run),
             kind="run_failed", target_kind="run", target_id=run["id"],
             event_key=f"run-failed:{run['id']}", title=f"运行失败 · {run['name']}", body=run["error"] or "")
    elif stale:
        emit(conn, project_id=run["project_id"], recipients=run_recipients(conn, run),
             kind="run_stale", target_kind="run", target_id=run["id"], event_key=episode,
             title=f"运行心跳中断 · {run['name']}", body="已超过 120 秒未收到运行更新")


def sweep_stale_runs(engine):
    unresolved = select(db.notifications.c.target_id).where(
        db.notifications.c.kind == "run_stale", db.notifications.c.resolved_at.is_(None),
    )
    candidate_filter = or_(db.runs.c.status == "running", db.runs.c.id.in_(unresolved))
    with engine.connect() as conn:
        has_unresolved = conn.scalar(unresolved.limit(1)) is not None
        active_heartbeats = [] if has_unresolved else conn.scalars(
            select(db.runs.c.heartbeat_at).where(db.runs.c.status == "running"),
        ).all()
    cutoff = datetime.now(timezone.utc) - STALE_AFTER
    if not has_unresolved and not any(
        datetime.fromisoformat(heartbeat) < cutoff for heartbeat in active_heartbeats
    ):
        return
    with db.write_transaction(engine) as conn:
        for run in db.fetch(conn, select(db.runs).where(candidate_filter)):
            run_changed(conn, run)


def visible_query(user_id):
    n, members, users = db.notifications, db.memberships, db.users
    comments, documents, tasks, runs = db.document_comments, db.documents, db.tasks, db.runs
    comment_exists = select(comments.c.id).join(documents, documents.c.id == comments.c.document_id).where(
        comments.c.id == n.c.target_id, comments.c.deleted_at.is_(None),
        documents.c.deleted_at.is_(None), documents.c.project_id == n.c.project_id,
    ).exists()
    task_exists = select(tasks.c.id).where(tasks.c.id == n.c.target_id,
        tasks.c.deleted_at.is_(None), tasks.c.project_id == n.c.project_id).exists()
    run_exists = select(runs.c.id).where(runs.c.id == n.c.target_id,
        runs.c.project_id == n.c.project_id).exists()
    return select(n).join(members, and_(members.c.project_id == n.c.project_id,
                                       members.c.user_id == n.c.user_id)).join(users, users.c.id == n.c.user_id).where(
        n.c.user_id == user_id, users.c.disabled_at.is_(None), or_(
            and_(n.c.target_kind == "comment", comment_exists),
            and_(n.c.target_kind == "task", task_exists), and_(n.c.target_kind == "run", run_exists),
        ),
    )


def public_notice(conn, notice):
    base = f"/projects/{notice['project_id']}"
    if notice["target_kind"] == "comment":
        document = conn.execute(select(db.documents.c.id, db.documents.c.kind).join(
            db.document_comments, db.document_comments.c.document_id == db.documents.c.id,
        ).where(db.document_comments.c.id == notice["target_id"])).mappings().one()
        href = f"{base}/materials/{document['kind']}/{document['id']}?comment={notice['target_id']}"
    else:
        href = f"{base}/{notice['target_kind']}s/{notice['target_id']}"
    return {key: value for key, value in notice.items() if key not in {"user_id", "event_key"}} | {"href": href}


def router(engine):
    api = APIRouter(prefix="/notifications")

    def user_id(actor):
        if actor.token or not actor.user:
            raise HTTPException(403, "A user account is required")
        return actor.user["id"]

    @api.get("")
    def inbox(actor: Principal, unread: bool = False,
              limit: Annotated[int, Query(ge=1, le=100)] = 20,
              offset: Annotated[int, Query(ge=0)] = 0):
        query = visible_query(user_id(actor))
        with engine.connect() as conn:
            unread_query = query.where(db.notifications.c.read_at.is_(None), db.notifications.c.resolved_at.is_(None))
            unread_count = conn.scalar(select(func.count()).select_from(unread_query.subquery()))
            selected = unread_query if unread else query
            rows = db.fetch(conn, selected.order_by(db.notifications.c.created_at.desc(), db.notifications.c.id.desc())
                            .offset(offset).limit(limit + 1))
            return {"items": [public_notice(conn, row) for row in rows[:limit]],
                    "unread_count": unread_count, "has_more": len(rows) > limit}

    @api.post("/read-all")
    def read_all(actor: Principal):
        query = visible_query(user_id(actor)).with_only_columns(db.notifications.c.id)
        with db.write_transaction(engine) as conn:
            count = conn.execute(db.notifications.update().where(db.notifications.c.id.in_(query),
                db.notifications.c.read_at.is_(None)).values(read_at=db.now())).rowcount
            return {"updated": count}

    @api.post("/{notification_id}/read")
    def mark_read(notification_id: UUID, actor: Principal):
        query = visible_query(user_id(actor)).where(db.notifications.c.id == str(notification_id))
        with db.write_transaction(engine) as conn:
            row = conn.execute(query).mappings().first()
            if row is None:
                raise HTTPException(404, "Notification not found")
            saved = db.update(conn, db.notifications, notification_id, {"read_at": row["read_at"] or db.now()})
            return public_notice(conn, saved)

    return api
