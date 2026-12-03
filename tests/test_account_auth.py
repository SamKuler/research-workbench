from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from uuid import UUID

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from workbench import auth, db
from workbench.app import create_app

HEADERS = {"Authorization": "Bearer synthetic-bootstrap"}
PASSWORD = "synthetic-password-123"
ACCEPT = "/api/auth/accept-invite"
PREVIEW = "/api/auth/invite-preview"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_ADMIN_PASSWORD", PASSWORD)
    application = create_app(tmp_path, "synthetic-bootstrap")
    engine = db.open_database(tmp_path)
    with TestClient(application, headers=HEADERS) as admin:
        yield application, engine, admin
    engine.dispose()


def project(admin):
    response = admin.post("/api/projects", json={"name": "Synthetic project"})
    assert response.is_success, response.text
    return response.json()["id"]


def invite(admin, project_id):
    response = admin.post(f"/api/projects/{project_id}/invites", json={"role": "viewer"})
    assert response.is_success, response.text
    return response.json()


def register(client, invitation, username="synthetic-user"):
    response = client.post(ACCEPT, json={
        "invite_token": invitation["invite_token"], "mode": "register",
        "username": username, "password": PASSWORD, "display_name": "Synthetic User",
    })
    assert response.is_success, response.text
    return response.json()


def test_session_metadata_and_throttled_activity(workspace):
    application, engine, _ = workspace
    with TestClient(application, headers={"User-Agent": "Synthetic browser"}) as client:
        assert client.post("/api/auth/login", json={"token": "synthetic-bootstrap"}).is_success
        with engine.connect() as conn:
            initial = conn.execute(select(db.sessions)).mappings().one()
            user = db.get(conn, db.users, initial["user_id"])
        assert str(UUID(initial["id"])) == initial["id"]
        assert initial["created_at"] == initial["last_seen_at"] == user["last_login_at"]
        assert initial["user_agent"] == "Synthetic browser"
        assert initial["ip_address"] == "testclient"
        assert initial["secret_hash"] == auth.digest(client.cookies.get(auth.COOKIE))
        assert client.get("/api/auth/me").is_success
        with engine.connect() as conn:
            assert conn.scalar(select(db.sessions.c.last_seen_at)) == initial["last_seen_at"]
        earlier = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat(timespec="microseconds")
        with db.write_transaction(engine) as conn:
            conn.execute(db.sessions.update().values(last_seen_at=earlier))
        assert client.get("/api/auth/me").is_success
        with engine.connect() as conn:
            updated = conn.scalar(select(db.sessions.c.last_seen_at))
        assert updated > initial["last_seen_at"]
        assert client.get("/api/auth/me").is_success
        with engine.connect() as conn:
            assert conn.scalar(select(db.sessions.c.last_seen_at)) == updated


def test_live_user_and_disabled_state_for_cookie_bootstrap_and_password(workspace):
    application, engine, admin = workspace
    with TestClient(application) as client:
        assert client.post("/api/auth/login", json={"token": "synthetic-bootstrap"}).is_success
        with db.write_transaction(engine) as conn:
            conn.execute(db.users.update().where(db.users.c.username == "admin").values(
                display_name="Current name", disabled_at=db.now(),
            ))
        assert client.get("/api/auth/me").status_code == 401
        assert admin.get("/api/auth/me").status_code == 401
        assert client.post("/api/auth/login", json={"token": "synthetic-bootstrap"}).status_code == 401
        assert client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD}).status_code == 401
        with db.write_transaction(engine) as conn:
            conn.execute(db.users.update().values(disabled_at=None))
        assert admin.get("/api/auth/me").json()["display_name"] == "Current name"
        assert client.get("/api/auth/me").json()["display_name"] == "Current name"


def test_password_changed_during_login_cannot_create_session(workspace, monkeypatch):
    application, engine, _ = workspace
    entered, release = Event(), Event()
    original_verify = auth.passwords.verify

    def blocked_verify(*args):
        result = original_verify(*args)
        entered.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(auth.passwords, "verify", blocked_verify)
    with TestClient(application) as client, ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(client.post, "/api/auth/login", json={"username": "admin", "password": PASSWORD})
        assert entered.wait(5)
        with db.write_transaction(engine) as conn:
            conn.execute(db.users.update().values(password_hash=auth.passwords.hash("replacement-password")))
        release.set()
        assert pending.result().status_code == 401
        with engine.connect() as conn:
            assert conn.scalar(select(func.count()).select_from(db.sessions)) == 0


def test_invite_preview_lifecycle_and_rate_limit(workspace):
    application, engine, admin = workspace
    invitation = invite(admin, project(admin))
    body = {"invite_token": invitation["invite_token"]}
    with TestClient(application) as client:
        response = client.post(PREVIEW, json=body)
        assert response.json() == {
            "project_name": "Synthetic project", "role": "viewer", "expires_at": invitation["expires_at"],
        }
        with db.write_transaction(engine) as conn:
            conn.execute(db.invites.update().where(db.invites.c.id == invitation["id"]).values(revoked_at=db.now()))
        assert client.post(PREVIEW, json=body).status_code == 404
        for _ in range(8):
            assert client.post(PREVIEW, json={"invite_token": "invalid"}).status_code == 404
        response = client.post(PREVIEW, json=body)
        assert response.status_code == 429
        assert int(response.headers["retry-after"]) > 0


def test_explicit_modes_and_existing_member_preserve_invite(workspace):
    application, engine, admin = workspace
    project_id = project(admin)
    with TestClient(application) as client:
        first = invite(admin, project_id)
        identity = register(client, first)
        assert client.post(PREVIEW, json={"invite_token": first["invite_token"]}).status_code == 404
        second = invite(admin, project_id)
        payload = {"invite_token": second["invite_token"], "username": "synthetic-user", "password": PASSWORD}
        assert client.post(ACCEPT, json={**payload, "mode": "register"}).status_code == 409
        assert client.post(ACCEPT, json={**payload, "mode": "login", "password": "wrong"}).status_code == 401
        assert client.post(ACCEPT, json={**payload, "mode": "login", "username": "missing"}).status_code == 401
        existing = client.post(ACCEPT, json={**payload, "mode": "login"})
        assert existing.is_success
        assert existing.json()["id"] == identity["id"]
        assert existing.json()["project_id"] == project_id
        assert client.post(PREVIEW, json={"invite_token": second["invite_token"]}).is_success
        with engine.connect() as conn:
            assert conn.scalar(select(func.count()).select_from(db.memberships).where(
                db.memberships.c.project_id == project_id, db.memberships.c.user_id == identity["id"],
            )) == 1


def test_current_session_accept_and_explicit_other_identity(workspace):
    application, engine, admin = workspace
    with TestClient(application) as client:
        first = register(client, invite(admin, project(admin)), "first")
        cookie = client.cookies.get(auth.COOKIE)
        next_project = project(admin)
        response = client.post(ACCEPT, json={"invite_token": invite(admin, next_project)["invite_token"]})
        assert response.is_success and response.json()["id"] == first["id"]
        assert client.cookies.get(auth.COOKIE) == cookie
        second = register(client, invite(admin, project(admin)), "second")
        assert second["id"] != first["id"]
        assert client.get("/api/auth/me").json()["id"] == second["id"]
        with engine.connect() as conn:
            assert conn.scalar(select(func.count()).select_from(db.sessions)) == 2


def test_disabled_invite_and_unauthenticated_session(workspace):
    application, engine, admin = workspace
    with TestClient(application) as client:
        identity = register(client, invite(admin, project(admin)))
        invitation = invite(admin, project(admin))
        token_only = {"invite_token": invitation["invite_token"]}
        with db.write_transaction(engine) as conn:
            conn.execute(db.users.update().where(db.users.c.id == identity["id"]).values(disabled_at=db.now()))
        assert client.post(ACCEPT, json=token_only).status_code == 401
        assert client.post(ACCEPT, json={**token_only, "mode": "login", "username": "synthetic-user", "password": PASSWORD}).status_code == 401
        client.cookies.clear()
        assert client.post(ACCEPT, json=token_only).status_code == 401
        assert client.post(PREVIEW, json=token_only).is_success


def test_invite_atomic_competing_registrations(workspace):
    application, engine, admin = workspace
    project_id = project(admin)
    invitation = invite(admin, project_id)
    with TestClient(application) as first, TestClient(application) as second:
        def accept(pair):
            client, username = pair
            return client.post(ACCEPT, json={
                "invite_token": invitation["invite_token"], "mode": "register",
                "username": username, "password": PASSWORD,
            })
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(accept, ((first, "candidate-a"), (second, "candidate-b"))))
        assert sorted(response.status_code for response in responses) == [200, 404]
        with engine.connect() as conn:
            assert conn.scalar(select(func.count()).select_from(db.users)) == 2
            assert conn.scalar(select(func.count()).select_from(db.sessions)) == 1
            assert conn.scalar(select(func.count()).select_from(db.memberships).where(db.memberships.c.project_id == project_id)) == 2


def test_invite_rejects_project_token_and_incomplete_credentials(workspace):
    application, _, admin = workspace
    project_id = project(admin)
    invitation = invite(admin, project_id)
    token = admin.post(f"/api/projects/{project_id}/tokens", json={"name": "Synthetic token", "permissions": ["read"]}).json()["token"]
    body = {"invite_token": invitation["invite_token"]}
    with TestClient(application, headers={"Authorization": f"Bearer {token}"}) as client:
        assert client.post(ACCEPT, json=body).status_code == 403
        assert client.post(ACCEPT, json={**body, "mode": "login"}).status_code == 422
        assert client.post(ACCEPT, json={**body, "username": "missing-password"}).status_code == 422
