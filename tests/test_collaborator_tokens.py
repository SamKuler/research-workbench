from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from io import BytesIO
import json
import sqlite3
from threading import Event
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from test_workbench import current_task_version

from workbench import auth, db, team
from workbench.access import Actor, PERMISSIONS, authorize
from workbench.app import create_app

PASSWORD = "synthetic-member-password"


def posted(client, url, payload):
    response = client.post(url, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_ADMIN_PASSWORD", PASSWORD)
    application = create_app(tmp_path, "synthetic-bootstrap")
    engine = db.open_database(tmp_path)
    archive_path = tmp_path / "generic.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("research-workbench/SKILL.md", "# Synthetic Skill")
    monkeypatch.setattr(team, "SKILL_ARCHIVE_PATH", archive_path)
    with ExitStack() as stack:
        admin = stack.enter_context(TestClient(application, headers={"Authorization": "Bearer synthetic-bootstrap"}))
        project = posted(admin, "/api/projects", {"name": "Synthetic project"})["id"]
        editors = []
        for name in ("sample-first", "sample-second"):
            invitation = posted(admin, f"/api/projects/{project}/invites", {"role": "editor"})
            client = stack.enter_context(TestClient(application))
            identity = posted(client, "/api/auth/accept-invite", {
                "invite_token": invitation["invite_token"], "username": name,
                "password": PASSWORD, "display_name": name,
            })
            editors.append((client, identity["id"]))
        yield application, engine, admin, project, editors
    engine.dispose()


def issue(client, project, permissions=PERMISSIONS):
    return posted(client, f"/api/projects/{project}/tokens", {
        "name": "Synthetic credential", "permissions": list(permissions),
    })


def bearer(application, token):
    return TestClient(application, headers={"Authorization": f"Bearer {token['token']}"})


def change_role(admin, project, user_id, role):
    result = admin.patch(f"/api/projects/{project}/members/{user_id}", json={"role": role})
    assert result.status_code == 200, result.text


@pytest.mark.parametrize("role", ["owner", "editor", "runner", "viewer", "token"])
def test_issuance_management_and_bundle_role_matrix(workspace, role):
    application, engine, admin, project, editors = workspace
    member, user_id = editors[0]
    change_role(admin, project, user_id, "owner" if role == "token" else role)
    existing = issue(admin, project)
    with ExitStack() as stack:
        client = stack.enter_context(bearer(application, existing)) if role == "token" else member
        expected = 200 if role in {"owner", "editor"} else 403
        payload = {"name": "Synthetic credential", "permissions": list(PERMISSIONS)}
        created = client.post(f"/api/projects/{project}/tokens", json=payload)
        assert created.status_code == expected
        assert client.get(f"/api/projects/{project}/tokens").status_code == expected
        bundle = client.post(f"/api/projects/{project}/skill-bundle", json=payload)
        assert bundle.status_code == expected
        if expected == 200:
            expected_member = user_id if role == "editor" else None
            assert created.json()["member_user_id"] == expected_member
            assert created.json()["member_display_name"] == ("sample-first" if role == "editor" else None)
            with ZipFile(BytesIO(bundle.content)) as archive:
                config = json.loads(archive.read("research-workbench/workbench-config.json"))
            with engine.connect() as conn:
                assert db.get(conn, db.api_tokens, config["token_id"])["member_user_id"] == expected_member
            with bearer(application, config) as sdk:
                assert sdk.get(f"/api/projects/{project}").status_code == 200
                assert sdk.post("/api/runs", json={"project_id": project, "name": "Synthetic run"}).status_code == 200
        assert client.delete(f"/api/projects/{project}/tokens/{existing['id']}").status_code == (
            204 if role == "owner" else 404 if role == "editor" else 403
        )


def test_editor_ownership_scope_metadata_rename_and_admin_control(workspace):
    application, _, admin, project, editors = workspace
    first, first_id = editors[0]
    second, _ = editors[1]
    own, theirs, shared = issue(first, project), issue(second, project), issue(admin, project)
    url = f"/api/projects/{project}/tokens"
    assert [item["id"] for item in first.get(url).json()] == [own["id"]]
    assert {item["id"] for item in admin.get(url).json()} == {own["id"], theirs["id"], shared["id"]}
    for token in (theirs, shared):
        assert first.delete(f"{url}/{token['id']}").status_code == 404
    identity = first.get("/api/account").json()
    assert first.patch("/api/account", json={"version": identity["version"], "display_name": "Renamed member"}).status_code == 200
    item = first.get(url).json()[0]
    assert item["member_user_id"] == first_id and item["member_display_name"] == "Renamed member"
    assert "token" not in item and "secret_hash" not in item
    other_project = posted(admin, "/api/projects", {"name": "Other synthetic project"})["id"]
    assert first.get(f"/api/projects/{other_project}/tokens").status_code == 404
    with bearer(application, own) as credential:
        assert credential.get(f"/api/projects/{project}").status_code == 200
        assert credential.get(f"/api/projects/{other_project}").status_code == 404
        assert admin.delete(f"{url}/{own['id']}").status_code == 204
        assert credential.get("/api/auth/me").status_code == 401
    assert second.delete(f"{url}/{theirs['id']}").status_code == 204


@pytest.mark.parametrize("role", ["owner", "editor", "runner", "viewer"])
def test_current_role_permission_intersection_and_run_creator(workspace, role):
    application, _, admin, project, editors = workspace
    member, user_id = editors[0]
    token = issue(member, project)
    narrow = issue(member, project, ["read"])
    foreign = posted(admin, "/api/runs", {"project_id": project, "name": "Other run"})
    document = posted(admin, "/api/documents", {"project_id": project, "title": "Synthetic material", "kind": "doc"})
    task = posted(admin, "/api/tasks", {"project_id": project, "title": "Queued task", "status": "queued"})
    with bearer(application, token) as credential:
        own = posted(credential, "/api/runs", {"project_id": project, "name": "Owned run"})
        comment = posted(credential, f"/api/documents/{document['id']}/comments", {
            "body": "Synthetic comment", "document_version": 1,
        })
        change_role(admin, project, user_id, role)
        writes = role in {"owner", "editor"}
        runs = role != "viewer"
        assert credential.get(f"/api/projects/{project}").status_code == 200
        assert credential.post("/api/documents", json={"project_id": project, "title": "New material", "kind": "doc"}).status_code == (200 if writes else 403)
        assert credential.patch(f"/api/tasks/{task['id']}", json={"version": current_task_version(credential, task['id']), "title": "Changed task"}).status_code == (200 if writes else 403)
        assert credential.post(f"/api/tasks/{task['id']}/claim").status_code == (200 if runs else 403)
        assert credential.post(f"/api/runs/{own['id']}/heartbeat", json={}).status_code == (200 if runs else 403)
        assert credential.post(f"/api/runs/{foreign['id']}/heartbeat", json={}).status_code == 403
        for run_id, expected in ((own["id"], 200 if runs else 403), (foreign["id"], 403)):
            assert credential.post("/api/artifacts", data={"project_id": project, "run_id": run_id},
                                   files={"file": ("synthetic.txt", b"sample output", "text/plain")}).status_code == expected
        assert credential.post("/api/artifacts", data={"project_id": project},
                               files={"file": ("synthetic.txt", b"sample output", "text/plain")}).status_code == (200 if writes else 403)
        visible = credential.get(f"/api/documents/{document['id']}/comments").json()[0]
        assert visible["can_edit"] is writes and visible["can_resolve"] is writes
        assert credential.patch(f"/api/documents/{document['id']}/comments/{comment['id']}", json={"version": 1, "body": "Changed comment"}).status_code == (200 if writes else 403)
        permissions = set(credential.get("/api/auth/me").json()["permissions"])
        assert ("documents:write" in permissions) is writes
        if role == "runner":
            assert "tasks:claim" in permissions and "tasks:write" not in permissions
        if writes:
            assert member.post(f"/api/runs/{foreign['id']}/heartbeat", json={}).status_code == 200
    with bearer(application, narrow) as credential:
        assert credential.post("/api/runs", json={"project_id": project, "name": "Blocked run"}).status_code == 403
        assert credential.get("/api/auth/me").json()["permissions"] == ["read"]


def test_removal_and_disable_permanently_revoke_member_keys(workspace):
    application, engine, admin, project, editors = workspace
    member, user_id = editors[0]
    token, shared = issue(member, project), issue(admin, project)
    assert admin.delete(f"/api/projects/{project}/members/{user_id}").status_code == 204
    invitation = posted(admin, f"/api/projects/{project}/invites", {"role": "editor"})
    posted(member, "/api/auth/accept-invite", {"invite_token": invitation["invite_token"]})
    with bearer(application, token) as credential:
        assert credential.get("/api/auth/me").status_code == 401
    replacement = issue(member, project)
    with engine.connect() as conn:
        user = db.get(conn, db.users, user_id)
    disabled = admin.patch(f"/api/admin/users/{user_id}", json={"version": user["version"], "disabled": True})
    assert disabled.status_code == 200
    assert admin.patch(f"/api/admin/users/{user_id}", json={"version": disabled.json()["version"], "disabled": False}).status_code == 200
    with bearer(application, replacement) as credential:
        assert credential.get("/api/auth/me").status_code == 401
    with bearer(application, shared) as credential:
        assert credential.get(f"/api/projects/{project}").status_code == 200
        assert credential.post("/api/artifacts", data={"project_id": project},
                               files={"file": ("synthetic.txt", b"sample output", "text/plain")}).status_code == 200


@pytest.mark.parametrize("transition", ["downgrade", "remove", "disable", "revoke"])
def test_change_after_authentication_prevents_pending_write(workspace, monkeypatch, transition):
    application, engine, admin, project, editors = workspace
    member, user_id = editors[0]
    token = issue(member, project)
    entered, release = Event(), Event()
    original = application.state.authenticate

    def delayed(request):
        actor = original(request)
        if actor.token:
            entered.set()
            assert release.wait(5)
        return actor

    monkeypatch.setattr(application.state, "authenticate", delayed)
    with bearer(application, token) as credential, ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(credential.post, "/api/documents", json={"project_id": project, "title": "Blocked pending write", "kind": "doc"})
        assert entered.wait(5)
        try:
            if transition == "downgrade":
                change_role(admin, project, user_id, "viewer")
            elif transition == "remove":
                assert admin.delete(f"/api/projects/{project}/members/{user_id}").status_code == 204
            elif transition == "disable":
                with engine.connect() as conn:
                    user = db.get(conn, db.users, user_id)
                assert admin.patch(f"/api/admin/users/{user_id}", json={"version": user["version"], "disabled": True}).status_code == 200
            else:
                assert admin.delete(f"/api/projects/{project}/tokens/{token['id']}").status_code == 204
        finally:
            release.set()
        assert pending.result().status_code == (403 if transition == "downgrade" else 401)
    assert admin.get("/api/documents", params={"project_id": project}).json() == []


def test_legacy_project_token_migration_preserves_scope_and_secret(tmp_path):
    project, token_id = db.new_id(), db.new_id()
    with sqlite3.connect(tmp_path / "workbench.sqlite3") as conn:
        conn.execute('''CREATE TABLE api_tokens (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            secret_hash TEXT NOT NULL UNIQUE, name TEXT NOT NULL, prefix TEXT NOT NULL,
            permissions JSON NOT NULL, expires_at TEXT, created_at TEXT NOT NULL,
            last_used_at TEXT, revoked_at TEXT)''')
        conn.execute("INSERT INTO api_tokens VALUES (?, ?, ?, ?, ?, ?, NULL, ?, NULL, NULL)", (
            token_id, project, auth.digest("synthetic-legacy-secret"), "Synthetic legacy", "wbp_legacy",
            json.dumps(["read", "tasks:write"]), db.now(),
        ))
    for _ in range(2):
        engine = db.open_database(tmp_path)
        with engine.connect() as conn:
            token = db.get(conn, db.api_tokens, token_id)
            assert token["member_user_id"] is None
            assert token["secret_hash"] == auth.digest("synthetic-legacy-secret")
            actor = Actor(token=token)
            assert authorize(conn, actor, project, "tasks:claim") == "token"
            assert authorize(conn, actor, project, "tasks:write") == "token"
            references = {row[3]: (row[2], row[4]) for row in conn.exec_driver_sql("PRAGMA foreign_key_list(api_tokens)")}
            assert references["member_user_id"] == ("users", "id")
        engine.dispose()


@pytest.mark.parametrize("transition", ["downgrade", "remove", "disable", "logout"])
def test_membership_or_session_change_prevents_pending_issuance(workspace, monkeypatch, transition):
    application, engine, admin, project, editors = workspace
    member, user_id = editors[0]
    entered, release = Event(), Event()
    original = application.state.authenticate

    def delayed(request):
        actor = original(request)
        if request.url.path.endswith("/tokens") and request.method == "POST":
            entered.set()
            assert release.wait(5)
        return actor

    monkeypatch.setattr(application.state, "authenticate", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(member.post, f"/api/projects/{project}/tokens", json={
            "name": "Pending key", "permissions": ["read"],
        })
        assert entered.wait(5)
        try:
            if transition == "downgrade":
                change_role(admin, project, user_id, "viewer")
            elif transition == "remove":
                assert admin.delete(f"/api/projects/{project}/members/{user_id}").status_code == 204
            elif transition == "disable":
                with engine.connect() as conn:
                    user = db.get(conn, db.users, user_id)
                assert admin.patch(f"/api/admin/users/{user_id}", json={"version": user["version"], "disabled": True}).status_code == 200
            else:
                assert member.post("/api/auth/logout").status_code == 200
        finally:
            release.set()
        assert pending.result().status_code == {"downgrade": 403, "remove": 404, "disable": 401, "logout": 401}[transition]
    assert admin.get(f"/api/projects/{project}/tokens").json() == []


def test_input_scope_and_member_binding_cannot_be_overridden(workspace):
    _, _, admin, project, editors = workspace
    member, _ = editors[0]
    for payload in (
        {"permissions": ["read", "project:manage"]},
        {"permissions": ["read"], "member_user_id": None},
        {"permissions": ["read"], "member_user_id": editors[1][1]},
    ):
        assert member.post(f"/api/projects/{project}/tokens", json={"name": "Invalid delegation", **payload}).status_code == 422
    assert admin.get(f"/api/projects/{project}/tokens").json() == []
