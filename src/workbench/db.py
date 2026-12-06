from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import (
    JSON, Boolean, Column, Float, ForeignKey, ForeignKeyConstraint, Integer, MetaData, String, Table, Text,
    URL, Index, UniqueConstraint, create_engine, event, inspect, literal, select,
)

metadata = MetaData()


def table(name, *columns):
    return Table(name, metadata, *columns)


def identifier():
    return Column("id", String, primary_key=True)


def reference(name, target, *, nullable=False, primary_key=False):
    return Column(
        name, String, ForeignKey(f"{target}.id"), nullable=nullable,
        primary_key=primary_key, index=not primary_key,
    )


def text_field(name, *, nullable=False):
    return Column(name, Text, nullable=nullable)


users = table(
    "users", identifier(), Column("username", String, nullable=False, unique=True),
    text_field("display_name"), text_field("password_hash"),
    Column("is_admin", Boolean, nullable=False),
    Column("version", Integer, nullable=False, server_default="1"),
    text_field("disabled_at", nullable=True), text_field("last_login_at", nullable=True),
)
sessions = table(
    "sessions", Column("secret_hash", String, primary_key=True),
    reference("user_id", "users"), Column("expires_at", String, nullable=False, index=True),
    Column("id", String, nullable=False, default=lambda: str(uuid4())),
    text_field("created_at", nullable=True), text_field("last_seen_at", nullable=True),
    text_field("user_agent", nullable=True), text_field("ip_address", nullable=True),
)
password_resets = table(
    "password_resets", identifier(), reference("user_id", "users"),
    Column("secret_hash", String, nullable=False, unique=True),
    text_field("created_at"), text_field("expires_at"),
    text_field("consumed_at", nullable=True), text_field("revoked_at", nullable=True),
    reference("created_by", "users"),
)
projects = table("projects", identifier(), text_field("name"), text_field("description"),
                 text_field("created_at"), Column("budget_usd", Float),
                 Column("external_links", JSON, nullable=False, server_default="[]"))
project_pins = table(
    "project_pins", Column("kind", String, primary_key=True),
    Column("resource_id", String, primary_key=True), reference("project_id", "projects"),
    text_field("pinned_at"),
)
memberships = table(
    "memberships", reference("project_id", "projects", primary_key=True),
    reference("user_id", "users", primary_key=True), text_field("role"),
)
invites = table(
    "invites", identifier(), reference("project_id", "projects"),
    Column("secret_hash", String, nullable=False, unique=True), text_field("role"),
    text_field("created_at"), text_field("expires_at"),
    text_field("consumed_at", nullable=True), text_field("revoked_at", nullable=True),
)
api_tokens = table(
    "api_tokens", identifier(), reference("project_id", "projects"),
    reference("member_user_id", "users", nullable=True),
    Column("secret_hash", String, nullable=False, unique=True),
    text_field("name"), text_field("prefix"), Column("permissions", JSON, nullable=False),
    text_field("expires_at", nullable=True), text_field("created_at"),
    text_field("last_used_at", nullable=True), text_field("revoked_at", nullable=True),
)
milestones = table(
    "milestones", identifier(), reference("project_id", "projects"), text_field("title"),
    text_field("description"), text_field("deliverable"),
    text_field("start_date", nullable=True), text_field("due_date", nullable=True),
    text_field("created_at"), text_field("updated_at"),
    Column("version", Integer, nullable=False, server_default="1"), text_field("deleted_at", nullable=True),
)
tasks = table(
    "tasks", identifier(), text_field("deleted_at", nullable=True), reference("project_id", "projects"),
    reference("milestone_id", "milestones", nullable=True), text_field("title"),
    text_field("description"), Column("agent_instructions", Text, nullable=False, server_default=""),
    text_field("status"), text_field("priority"),
    text_field("due_at", nullable=True), Column("budget_usd", Float),
    Column("budget_breakdown", JSON),
    text_field("created_at"), text_field("updated_at"),
    Column("version", Integer, nullable=False, server_default="1"),
    reference("assignee_user_id", "users", nullable=True),
    reference("claimed_by_user_id", "users", nullable=True),
    reference("claimed_by_token_id", "api_tokens", nullable=True),
    text_field("claimed_at", nullable=True),
)
experiments = table(
    "experiments", identifier(), reference("project_id", "projects"),
    reference("parent_id", "experiments", nullable=True), text_field("title"),
    text_field("description"), Column("config", JSON, nullable=False),
    reference("task_id", "tasks", nullable=True), reference("milestone_id", "milestones", nullable=True),
    Column("budget_usd", Float), Column("budget_cny", Float),
    Column("target_runs", Integer, nullable=False, server_default="1"), text_field("due_at", nullable=True),
    text_field("created_at"), text_field("updated_at"),
    Column("version", Integer, nullable=False, server_default="1"), text_field("deleted_at", nullable=True),
)
runs = table(
    "runs", identifier(), reference("project_id", "projects"),
    reference("experiment_id", "experiments", nullable=True),
    reference("task_id", "tasks", nullable=True), reference("parent_run_id", "runs", nullable=True),
    text_field("name"), text_field("status"),
    text_field("stage", nullable=True), Column("total", Integer),
    Column("completed", Integer, nullable=False), Column("cost_usd", Float, nullable=False),
    Column("cost_reported", Boolean, nullable=False, server_default="0"),
    Column("cost_cny", Float, nullable=False, server_default="0"), Column("cny_usd_rate", Float),
    Column("input_tokens", Integer, nullable=False), Column("output_tokens", Integer, nullable=False),
    Column("usage_breakdown", JSON),
    Column("config", JSON, nullable=False), text_field("error", nullable=True),
    text_field("created_at"), text_field("heartbeat_at"), text_field("finished_at", nullable=True),
    text_field("result_id"),
    reference("actor_user_id", "users", nullable=True),
    reference("actor_token_id", "api_tokens", nullable=True),
)
records = table(
    "records", reference("run_id", "runs", primary_key=True),
    Column("sample_id", String, primary_key=True),
    Column("y_true", Integer), Column("y_pred", Integer), Column("score", Float),
    Column("native_score", Float), Column("weight", Float), Column("metadata", JSON),
)
metric_history = table(
    "metric_history", reference("run_id", "runs", primary_key=True),
    Column("name", String, primary_key=True), Column("step", Integer, primary_key=True),
    Column("value", Float, nullable=False),
)
results = table(
    "results", Column("id", String, primary_key=True), Column("revision", Integer, primary_key=True),
    reference("project_id", "projects"), reference("run_id", "runs"),
    text_field("title"), text_field("status"), text_field("created_at"),
    Column("metrics", JSON, nullable=False), Column("counts", JSON, nullable=False),
    Column("source_config", JSON, nullable=False), text_field("chart"),
    Column("kind", String, nullable=False, server_default="classification"),
    Column("key", String, nullable=False, server_default="summary"),
    Column("payload", JSON, nullable=False, server_default="{}"),
)
metric_point_versions = table(
    "metric_point_versions", Column("result_id", String, primary_key=True),
    Column("revision", Integer, primary_key=True), Column("step", Integer, primary_key=True),
    Column("value", Float, nullable=False),
    ForeignKeyConstraint(["result_id", "revision"], ["results.id", "results.revision"]),
)
notifications = table(
    "notifications", identifier(), reference("user_id", "users"), reference("project_id", "projects"),
    text_field("kind"), text_field("target_kind"), text_field("target_id"), text_field("event_key"),
    text_field("title"), text_field("body"), text_field("created_at"),
    text_field("read_at", nullable=True), text_field("resolved_at", nullable=True),
    UniqueConstraint("user_id", "event_key", name="uq_notifications_user_event"),
    Index("ix_notifications_user_created", "user_id", "created_at", "id"),
)
documents = table(
    "documents", identifier(), text_field("deleted_at", nullable=True), reference("project_id", "projects"), text_field("title"),
    text_field("kind"), Column("content", JSON, nullable=False),
    Column("version", Integer, nullable=False), text_field("updated_at"),
    text_field("archived_at", nullable=True),
)
document_versions = table(
    "document_versions", reference("document_id", "documents", primary_key=True),
    Column("version", Integer, primary_key=True), text_field("title"),
    Column("content", JSON, nullable=False), text_field("created_at"),
    text_field("actor_name", nullable=True), Column("restored_from", Integer),
)
document_comments = table(
    "document_comments", identifier(), reference("document_id", "documents"),
    reference("parent_id", "document_comments", nullable=True),
    text_field("body"), Column("document_version", Integer, nullable=False),
    Column("anchor", JSON), reference("actor_user_id", "users", nullable=True),
    reference("actor_token_id", "api_tokens", nullable=True), text_field("author_name"),
    text_field("created_at"), text_field("updated_at"),
    text_field("resolved_at", nullable=True), text_field("deleted_at", nullable=True),
    Column("version", Integer, nullable=False),
    ForeignKeyConstraint(["document_id", "document_version"],
                         ["document_versions.document_id", "document_versions.version"]),
)
references = table(
    "references", identifier(), text_field("deleted_at", nullable=True), reference("project_id", "projects"), text_field("title"),
    text_field("authors"), Column("year", Integer), text_field("venue"), text_field("url"),
    text_field("doi"), Column("doi_normalized", String, nullable=False, server_default="", index=True),
    Column("bibliography", JSON, nullable=False, server_default="{}"),
    text_field("notes"), text_field("reading_status"),
    Column("version", Integer, nullable=False), text_field("created_at"), text_field("updated_at"),
)
expenses = table(
    "expenses", identifier(), text_field("deleted_at", nullable=True), reference("project_id", "projects"), text_field("title"),
    text_field("category"), Column("amount_usd", Float, nullable=False),
    Column("amount", Float, nullable=False),
    Column("currency", String, nullable=False, server_default="USD"), Column("usd_rate", Float),
    text_field("date"),
    text_field("note"), text_field("created_at"), text_field("updated_at"),
    Column("version", Integer, nullable=False),
)
artifacts = table(
    "artifacts", identifier(), reference("project_id", "projects"),
    reference("run_id", "runs", nullable=True), text_field("name"), text_field("mime"),
    Column("size", Integer, nullable=False),
)
project_pricing = table(
    "project_pricing", reference("project_id", "projects", primary_key=True),
    Column("resource", String, primary_key=True),
    Column("rates", JSON, nullable=False, server_default="[]"),
    text_field("updated_at"),
)


TRASH_TABLES = (experiments, tasks, documents, references, expenses, milestones)


def open_database(data_dir: Path):
    engine = create_engine(URL.create("sqlite+pysqlite", database=str(data_dir / "workbench.sqlite3")))

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")

    with engine.begin() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        metadata.create_all(conn)
        for relation in TRASH_TABLES:
            columns = {column["name"] for column in inspect(conn).get_columns(relation.name)}
            if "deleted_at" not in columns:
                conn.exec_driver_sql(f'ALTER TABLE "{relation.name}" ADD COLUMN deleted_at TEXT')
        task_columns = {column["name"] for column in inspect(conn).get_columns("tasks")}
        if "milestone_id" not in task_columns:
            conn.exec_driver_sql("ALTER TABLE tasks ADD COLUMN milestone_id TEXT REFERENCES milestones(id)")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_tasks_milestone_id ON tasks (milestone_id)")
        for name, definition in (
            ("version", "INTEGER NOT NULL DEFAULT 1"),
            ("assignee_user_id", "TEXT REFERENCES users(id)"),
            ("claimed_by_user_id", "TEXT REFERENCES users(id)"),
            ("claimed_by_token_id", "TEXT REFERENCES api_tokens(id)"),
            ("claimed_at", "TEXT"),
            ("budget_breakdown", "JSON"),
            ("agent_instructions", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in task_columns:
                conn.exec_driver_sql(f'ALTER TABLE tasks ADD COLUMN "{name}" {definition}')
        for name in ("assignee_user_id", "claimed_by_user_id", "claimed_by_token_id"):
            conn.exec_driver_sql(f'CREATE INDEX IF NOT EXISTS ix_tasks_{name} ON tasks ("{name}")')
        reference_columns = {column["name"] for column in inspect(conn).get_columns("references")}
        for name, definition in (("doi_normalized", "TEXT NOT NULL DEFAULT ''"), ("bibliography", "JSON NOT NULL DEFAULT '{}'")):
            if name not in reference_columns:
                conn.exec_driver_sql(f'ALTER TABLE "references" ADD COLUMN "{name}" {definition}')
        conn.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_references_doi_normalized ON "references" (doi_normalized)')
        from .reference_formats import normalize_doi
        for row in conn.execute(select(references.c.id, references.c.doi).where(
            references.c.doi_normalized == "", references.c.doi != "",
        )).mappings():
            conn.execute(references.update().where(references.c.id == row["id"]).values(
                doi_normalized=normalize_doi(row["doi"]),
            ))
        user_columns = {column["name"] for column in inspect(conn).get_columns("users")}
        for name, definition in (
            ("version", "INTEGER NOT NULL DEFAULT 1"),
            ("disabled_at", "TEXT"), ("last_login_at", "TEXT"),
        ):
            if name not in user_columns:
                conn.exec_driver_sql(f'ALTER TABLE users ADD COLUMN "{name}" {definition}')
        token_columns = {column["name"] for column in inspect(conn).get_columns("api_tokens")}
        if "member_user_id" not in token_columns:
            conn.exec_driver_sql("ALTER TABLE api_tokens ADD COLUMN member_user_id TEXT REFERENCES users(id)")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_api_tokens_member_user_id ON api_tokens (member_user_id)")
        session_columns = {column["name"] for column in inspect(conn).get_columns("sessions")}
        for name in ("id", "created_at", "last_seen_at", "user_agent", "ip_address"):
            if name not in session_columns:
                conn.exec_driver_sql(f'ALTER TABLE sessions ADD COLUMN "{name}" TEXT')
        for secret_hash in conn.scalars(select(sessions.c.secret_hash).where(sessions.c.id.is_(None))):
            conn.execute(sessions.update().where(sessions.c.secret_hash == secret_hash).values(id=new_id()))
        conn.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS ix_sessions_id ON sessions (id)')
        project_columns = {column["name"] for column in inspect(conn).get_columns("projects")}
        if "external_links" not in project_columns:
            conn.exec_driver_sql("ALTER TABLE projects ADD COLUMN external_links JSON NOT NULL DEFAULT '[]'")
        if "budget_usd" not in project_columns:
            conn.exec_driver_sql("ALTER TABLE projects ADD COLUMN budget_usd FLOAT")
        result_columns = {column["name"] for column in inspect(conn).get_columns("results")}
        for name, definition in (
            ("kind", "TEXT NOT NULL DEFAULT 'classification'"),
            ("key", "TEXT NOT NULL DEFAULT 'summary'"),
            ("payload", "JSON NOT NULL DEFAULT '{}'"),
        ):
            if name not in result_columns:
                conn.exec_driver_sql(f'ALTER TABLE results ADD COLUMN "{name}" {definition}')
        conn.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS ix_results_run_key_revision '
                             'ON results (run_id, "key", revision)')
        document_columns = {column["name"] for column in inspect(conn).get_columns("documents")}
        if "archived_at" not in document_columns:
            conn.exec_driver_sql("ALTER TABLE documents ADD COLUMN archived_at TEXT")
        run_columns = {column["name"] for column in inspect(conn).get_columns("runs")}
        if "experiment_id" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN experiment_id TEXT REFERENCES experiments(id)")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_runs_experiment_id ON runs (experiment_id)")
        if "cost_cny" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN cost_cny FLOAT NOT NULL DEFAULT 0")
        if "cny_usd_rate" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN cny_usd_rate FLOAT")
        if "cost_reported" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN cost_reported BOOLEAN NOT NULL DEFAULT 0")
            conn.exec_driver_sql("UPDATE runs SET cost_reported = 1 WHERE cost_usd > 0")
        if "actor_user_id" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN actor_user_id TEXT REFERENCES users(id)")
        if "actor_token_id" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN actor_token_id TEXT REFERENCES api_tokens(id)")
        if "parent_run_id" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN parent_run_id TEXT REFERENCES runs(id)")
            conn.exec_driver_sql("CREATE INDEX ix_runs_parent_run_id ON runs (parent_run_id)")
        if "usage_breakdown" not in run_columns:
            conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN usage_breakdown JSON")
        pricing_columns = {column["name"] for column in inspect(conn).get_columns("project_pricing")}
        if "rates" not in pricing_columns:
            conn.exec_driver_sql("DROP TABLE project_pricing")
            project_pricing.create(conn)
        expense_columns = {column["name"] for column in inspect(conn).get_columns("expenses")}
        if "amount" not in expense_columns:
            conn.exec_driver_sql("ALTER TABLE expenses ADD COLUMN amount FLOAT NOT NULL DEFAULT 0")
            conn.exec_driver_sql("UPDATE expenses SET amount = amount_usd")
        if "currency" not in expense_columns:
            conn.exec_driver_sql("ALTER TABLE expenses ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD'")
        if "usd_rate" not in expense_columns:
            conn.exec_driver_sql("ALTER TABLE expenses ADD COLUMN usd_rate FLOAT")
            conn.exec_driver_sql("UPDATE expenses SET usd_rate = 1 WHERE currency = 'USD'")
        current_snapshots = select(
            documents.c.id, documents.c.version, documents.c.title, documents.c.content,
            documents.c.updated_at, literal("历史基线"),
        ).where(~select(document_versions.c.document_id).where(
            document_versions.c.document_id == documents.c.id,
            document_versions.c.version == documents.c.version,
        ).exists())
        conn.execute(document_versions.insert().from_select(
            ["document_id", "version", "title", "content", "created_at", "actor_name"],
            current_snapshots,
        ))
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_documents_project_updated "
            "ON documents (project_id, updated_at DESC, id DESC)"
        )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_runs_project_status_created "
            "ON runs (project_id, status, created_at DESC, id DESC)"
        )
        conn.exec_driver_sql(
            'CREATE INDEX IF NOT EXISTS ix_references_project_updated '
            'ON "references" (project_id, updated_at DESC, id)'
        )
    return engine


@contextmanager
def write_transaction(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        yield conn


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id():
    return str(uuid4())


def fetch(conn, query):
    return [dict(row) for row in conn.execute(query).mappings()]


def get(conn, relation, row_id, *, include_deleted=False):
    query = select(relation).where(relation.c.id == str(row_id))
    if relation in TRASH_TABLES and not include_deleted:
        query = query.where(relation.c.deleted_at.is_(None))
    row = conn.execute(query).mappings().first()
    if row is None:
        raise HTTPException(404, "Resource not found")
    return dict(row)


def create(conn, relation, **data):
    conn.execute(relation.insert().values(**data))
    return get(conn, relation, data["id"])


def update(conn, relation, row_id, changes):
    if changes:
        if relation is tasks:
            changes = {**changes, "version": tasks.c.version + 1}
        conn.execute(relation.update().where(relation.c.id == str(row_id)).values(**changes))
    return get(conn, relation, row_id, include_deleted=bool(changes.get("deleted_at")))
