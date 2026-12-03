from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import sqlite3
from threading import Barrier

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from workbench import accounts, auth, db
from workbench.app import create_app

PASSWORD = "synthetic-password-123"
NEW_PASSWORD = "新密码🔐synthetic-456"
HEADERS = {"Authorization": "Bearer synthetic-access-token"}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_ADMIN_PASSWORD", PASSWORD)
    app = create_app(tmp_path, "synthetic-access-token")
    engine = db.open_database(tmp_path)
    password_hash = auth.passwords.hash(PASSWORD)
    with db.write_transaction(engine) as conn:
        viewer = db.create(conn, db.users, id=db.new_id(), username="sample-viewer",
                           display_name="Sample Viewer", password_hash=password_hash, is_admin=False)
        other = db.create(conn, db.users, id=db.new_id(), username="sample-other",
                          display_name="Sample Other", password_hash=password_hash, is_admin=False)
        administrator = auth.find_user(conn, "admin")
    with TestClient(app, headers=HEADERS) as api:
        yield app, api, engine, viewer, other, administrator
    engine.dispose()


def session(app, username="sample-viewer", password=PASSWORD):
    client = TestClient(app)
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return client


def issue_reset(api, user):
    response = api.post(f"/api/admin/users/{user['id']}/password-reset")
    assert response.status_code == 200, response.text
    return response.json()["reset_token"]


def test_legacy_account_schema_migration_preserves_rows(tmp_path):
    path = tmp_path / "workbench.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.executescript('''
            CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE,
              display_name TEXT NOT NULL, password_hash TEXT NOT NULL, is_admin BOOLEAN NOT NULL);
            CREATE TABLE sessions (secret_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
              expires_at TEXT NOT NULL);
            INSERT INTO users VALUES ('legacy-user', 'sample-legacy', 'Sample Legacy', 'synthetic-hash', 0);
            INSERT INTO sessions VALUES ('synthetic-session-hash', 'legacy-user', '2099-01-01T00:00:00+00:00');
        ''')
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        user = db.get(conn, db.users, "legacy-user")
        stored = conn.execute(select(db.sessions)).mappings().one()
        session_id = stored["id"]
        assert user["username"] == "sample-legacy" and user["version"] == 1
        assert user["disabled_at"] is None and user["last_login_at"] is None
        assert session_id and stored["created_at"] is None and stored["last_seen_at"] is None
        assert stored["secret_hash"] == "synthetic-session-hash"
    engine.dispose()
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        assert conn.scalar(select(db.sessions.c.id)) == session_id
        assert conn.scalar(select(db.users.c.password_hash)) == "synthetic-hash"
    engine.dispose()


def test_profile_compare_and_swap_and_permission_boundaries(workspace):
    app, api, engine, viewer, other, _ = workspace
    client = session(app)
    profile = client.get("/api/account").json()
    assert set(profile) == {"id", "username", "display_name", "is_admin", "version", "last_login_at"}
    renamed = client.patch("/api/account", json={"display_name": "  示例名称  ", "version": profile["version"]})
    assert renamed.status_code == 200
    assert renamed.json()["display_name"] == "示例名称"
    assert renamed.json()["username"] == viewer["username"]
    assert renamed.json()["version"] == profile["version"] + 1
    assert client.patch("/api/account", json={"display_name": "stale", "version": profile["version"]}).status_code == 409
    assert client.patch("/api/account", json={"display_name": "changed", "version": 2, "is_admin": True}).status_code == 422
    assert client.get("/api/admin/users").status_code == 403
    assert client.patch(f"/api/admin/users/{other['id']}", json={"disabled": True, "version": 1}).status_code == 403
    assert client.post(f"/api/admin/users/{other['id']}/password-reset").status_code == 403
    with engine.connect() as conn:
        assert not db.get(conn, db.users, viewer["id"])["is_admin"]
        assert db.get(conn, db.users, other["id"])["display_name"] == other["display_name"]


def test_profile_concurrent_updates_have_one_winner(workspace):
    app, _, _, _, _, _ = workspace
    client = session(app)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda name: client.patch("/api/account", json={
            "display_name": name, "version": 1,
        }).status_code, ["Sample First", "Sample Second"]))
    assert sorted(statuses) == [200, 409]
    assert client.get("/api/account").json()["version"] == 2


def test_project_token_cannot_access_any_account_operation(workspace):
    _, api, _, viewer, _, _ = workspace
    project = api.post("/api/projects", json={"name": "Synthetic project"}).json()
    token = api.post(f"/api/projects/{project['id']}/tokens", json={
        "name": "Synthetic token", "permissions": ["read"],
    })
    assert token.status_code == 200, token.text
    headers = {"Authorization": f"Bearer {token.json()['token']}"}
    checks = [
        ("GET", "/account", None),
        ("PATCH", "/account", {"display_name": "Sample", "version": 1}),
        ("POST", "/account/password", {"current_password": PASSWORD, "new_password": NEW_PASSWORD}),
        ("GET", "/account/sessions", None),
        ("POST", "/account/sessions/revoke-others", None),
        ("DELETE", f"/account/sessions/{db.new_id()}", None),
        ("GET", "/admin/users", None),
        ("PATCH", f"/admin/users/{viewer['id']}", {"disabled": True, "version": 1}),
        ("POST", f"/admin/users/{viewer['id']}/password-reset", None),
    ]
    for method, path, payload in checks:
        response = api.request(method, "/api" + path, headers=headers, json=payload)
        assert response.status_code == 403, (method, path, response.text)


def test_password_change_keeps_current_session_and_revokes_other_credentials(workspace):
    app, api, engine, viewer, _, _ = workspace
    client = session(app)
    second = session(app)
    reset_token = issue_reset(api, viewer)
    wrong = client.post("/api/account/password", json={"current_password": "wrong", "new_password": NEW_PASSWORD})
    assert wrong.status_code == 400
    assert client.get("/api/account").status_code == 200
    assert second.get("/api/account").status_code == 200
    changed = client.post("/api/account/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert changed.status_code == 200
    assert client.get("/api/account").status_code == 200
    assert second.get("/api/account").status_code == 401
    assert client.post("/api/auth/password-reset/preview", json={"reset_token": reset_token}).status_code == 404
    fresh = TestClient(app)
    assert fresh.post("/api/auth/login", json={"username": viewer["username"], "password": PASSWORD}).status_code == 401
    assert fresh.post("/api/auth/login", json={"username": viewer["username"], "password": NEW_PASSWORD}).status_code == 200
    with engine.connect() as conn:
        assert auth.passwords.verify(NEW_PASSWORD, db.get(conn, db.users, viewer["id"])["password_hash"])


def test_password_change_race_cannot_overwrite_new_password(workspace, monkeypatch):
    app, _, engine, viewer, _, _ = workspace
    client = session(app)
    barrier = Barrier(2)
    operation = accounts.password_operation

    def synchronized_verify(function, *args):
        result = operation(function, *args)
        if function == auth.passwords.verify:
            barrier.wait(timeout=10)
        return result

    monkeypatch.setattr(accounts, "password_operation", synchronized_verify)
    candidates = ["synthetic-new-password-a", "synthetic-new-password-b"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda password: client.post("/api/account/password", json={
            "current_password": PASSWORD, "new_password": password,
        }), candidates))
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    winner = candidates[next(index for index, reply in enumerate(replies) if reply.status_code == 200)]
    with engine.connect() as conn:
        assert auth.passwords.verify(winner, db.get(conn, db.users, viewer["id"])["password_hash"])


def test_session_metadata_ownership_and_revoke_others(workspace):
    app, _, engine, viewer, _, _ = workspace
    client, second, foreign = session(app), session(app), session(app, "sample-other")
    rows = client.get("/api/account/sessions").json()
    assert len(rows) == 2 and sum(row["current"] for row in rows) == 1
    assert all(row["created_at"] and row["last_seen_at"] and row["user_agent"] for row in rows)
    assert all("secret_hash" not in row for row in rows)
    foreign_id = foreign.get("/api/account/sessions").json()[0]["id"]
    assert client.delete(f"/api/account/sessions/{foreign_id}").status_code == 404
    assert foreign.get("/api/account").status_code == 200
    assert client.post("/api/account/sessions/revoke-others").status_code == 200
    assert second.get("/api/account").status_code == 401
    own = client.get("/api/account/sessions").json()
    assert len(own) == 1 and own[0]["current"]
    assert client.delete(f"/api/account/sessions/{own[0]['id']}").status_code == 204
    assert client.get("/api/account").status_code == 401
    with engine.connect() as conn:
        assert conn.scalar(select(db.sessions.c.id).where(db.sessions.c.user_id == viewer["id"])) is None


def test_expired_sessions_are_hidden(workspace):
    app, _, engine, viewer, _, _ = workspace
    client = session(app)
    with db.write_transaction(engine) as conn:
        conn.execute(db.sessions.insert().values(secret_hash=auth.digest("synthetic-expired-session"),
                     user_id=viewer["id"], expires_at="2000-01-01T00:00:00+00:00"))
    response = client.get("/api/account/sessions")
    assert response.status_code == 200
    assert len(response.json()) == 1


def test_admin_status_cas_revokes_sessions_and_pending_resets(workspace):
    app, api, _, viewer, _, _ = workspace
    client = session(app)
    token = issue_reset(api, viewer)
    project = api.post("/api/projects", json={"name": "Synthetic membership"}).json()
    invite = api.post(f"/api/projects/{project['id']}/invites", json={"role": "viewer"}).json()
    joined = client.post("/api/auth/accept-invite", json={
        "invite_token": invite["invite_token"], "username": viewer["username"],
        "password": PASSWORD, "display_name": viewer["display_name"],
    })
    assert joined.status_code == 200, joined.text
    listed = next(row for row in api.get("/api/admin/users").json() if row["id"] == viewer["id"])
    assert listed["project_count"] == 1
    path = f"/api/admin/users/{viewer['id']}"
    disabled = api.patch(path, json={"disabled": True, "version": listed["version"]})
    assert disabled.status_code == 200 and disabled.json()["disabled_at"]
    assert disabled.json()["version"] == listed["version"] + 1
    assert client.get("/api/account").status_code == 401
    assert api.post(path + "/password-reset").status_code == 409
    assert api.post("/api/auth/password-reset/preview", json={"reset_token": token}).status_code == 404
    assert TestClient(app).post("/api/auth/login", json={"username": viewer["username"], "password": PASSWORD}).status_code == 401
    assert api.patch(path, json={"disabled": False, "version": listed["version"]}).status_code == 409
    restored = api.patch(path, json={"disabled": False, "version": disabled.json()["version"]})
    assert restored.status_code == 200 and restored.json()["disabled_at"] is None
    assert session(app).get("/api/account").status_code == 200
    assert client.get("/api/account").status_code == 401


def test_last_admin_and_self_disable_protection(workspace):
    _, api, engine, _, _, administrator = workspace
    path = f"/api/admin/users/{administrator['id']}"
    denied = api.patch(path, json={"disabled": True, "version": 1})
    assert denied.status_code == 409
    with db.write_transaction(engine) as conn:
        db.create(conn, db.users, id=db.new_id(), username="sample-second-admin",
                  display_name="Sample Admin", password_hash=administrator["password_hash"], is_admin=True)
    assert api.patch(path, json={"disabled": True, "version": 1}).status_code == 409
    with engine.connect() as conn:
        assert db.get(conn, db.users, administrator["id"])["disabled_at"] is None


def test_reset_preview_reissue_expiry_and_atomic_consumption(workspace, monkeypatch):
    app, api, engine, viewer, _, _ = workspace
    client = session(app)
    first = issue_reset(api, viewer)
    with engine.connect() as conn:
        stored = conn.execute(select(db.password_resets)).mappings().one()
        assert stored["secret_hash"] == auth.digest(first) and first != stored["secret_hash"]
        assert datetime.fromisoformat(stored["expires_at"]) - datetime.fromisoformat(stored["created_at"]) == timedelta(hours=24)
    second = issue_reset(api, viewer)
    assert api.post("/api/auth/password-reset/preview", json={"reset_token": first}).status_code == 404
    preview = TestClient(app).post("/api/auth/password-reset/preview", json={"reset_token": second})
    assert preview.status_code == 200
    assert set(preview.json()) == {"username", "display_name", "expires_at"}
    with db.write_transaction(engine) as conn:
        conn.execute(db.password_resets.update().where(db.password_resets.c.secret_hash == auth.digest(second)).values(
            expires_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()))
    assert api.post("/api/auth/password-reset", json={"reset_token": second, "new_password": NEW_PASSWORD}).status_code == 404
    third = issue_reset(api, viewer)
    barrier = Barrier(2)
    operation = accounts.password_operation

    def synchronized_hash(function, *args):
        result = operation(function, *args)
        barrier.wait(timeout=10)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(accounts, "password_operation", synchronized_hash)
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda _: TestClient(app).post("/api/auth/password-reset", json={
                "reset_token": third, "new_password": NEW_PASSWORD,
            }).status_code, range(2)))
    assert sorted(statuses) == [200, 404]
    assert client.get("/api/account").status_code == 401
    assert api.post("/api/auth/password-reset/preview", json={"reset_token": third}).status_code == 404
    assert session(app, password=NEW_PASSWORD).get("/api/account").status_code == 200
    with engine.connect() as conn:
        consumed = conn.execute(select(db.password_resets).where(db.password_resets.c.secret_hash == auth.digest(third))).mappings().one()
        assert consumed["consumed_at"] and consumed["revoked_at"] is None


@pytest.mark.parametrize("path,payload", [
    ("/api/account/password", {"current_password": "synthetic-sensitive-current", "new_password": "short"}),
    ("/api/auth/password-reset", {"reset_token": "synthetic-sensitive-reset", "new_password": "short"}),
    ("/api/auth/password-reset/preview", {"reset_token": {"private": "synthetic-sensitive-reset"}}),
])
def test_secret_validation_never_echoes_inputs(workspace, path, payload):
    _, api, _, _, _, _ = workspace
    response = api.post(path, json=payload)
    assert response.status_code == 422
    assert "synthetic-sensitive" not in response.text
    assert all("input" not in error and "ctx" not in error for error in response.json()["detail"])


def test_public_reset_endpoints_are_rate_limited(workspace):
    app, _, _, _, _, _ = workspace
    client = TestClient(app)
    for path, body in [
        ("/api/auth/password-reset/preview", {"reset_token": "synthetic-invalid"}),
        ("/api/auth/password-reset", {"reset_token": "synthetic-invalid", "new_password": NEW_PASSWORD}),
    ]:
        responses = [client.post(path, json=body) for _ in range(11)]
        assert [response.status_code for response in responses[:10]] == [404] * 10
        assert responses[-1].status_code == 429 and responses[-1].headers["retry-after"]


def test_administrators_cannot_disable_each_other_concurrently(workspace):
    app, api, engine, _, _, administrator = workspace
    with db.write_transaction(engine) as conn:
        second = db.create(conn, db.users, id=db.new_id(), username="sample-second-admin",
                           display_name="Sample Admin", password_hash=administrator["password_hash"], is_admin=True)
    other_admin = session(app, second["username"])
    requests = [(api, second["id"]), (other_admin, administrator["id"])]
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda request: request[0].patch(
            f"/api/admin/users/{request[1]}", json={"disabled": True, "version": 1},
        ).status_code, requests))
    assert sorted(statuses) == [200, 401]
    with engine.connect() as conn:
        active = list(conn.scalars(select(db.users.c.id).where(
            db.users.c.is_admin.is_(True), db.users.c.disabled_at.is_(None),
        )))
        assert len(active) == 1
