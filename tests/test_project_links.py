import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from workbench.app import create_app

HEADERS = {"Authorization": "Bearer test-secret"}
LINKS = [{"label": "GitHub", "url": "https://github.com/example/research"},
         {"label": "Overleaf", "url": "https://www.overleaf.com/project/example"}]


@pytest.fixture
def workspace(tmp_path):
    application = create_app(tmp_path, "test-secret")
    with TestClient(application, headers=HEADERS) as admin:
        yield admin, application


def test_create_update_clear_and_persist_links(workspace, tmp_path):
    admin, _ = workspace
    empty = admin.post("/api/projects", json={"name": "Default"}).json()
    assert empty["external_links"] == []
    response = admin.post("/api/projects", json={"name": "Research", "external_links": LINKS})
    assert response.status_code == 200
    project = response.json()
    assert project["external_links"] == LINKS
    path = f"/api/projects/{project['id']}"
    changed = admin.patch(path, json={"external_links": [{"label": "  Dataset  ", "url": "http://example.org/data"}]}).json()
    assert changed["external_links"] == [{"label": "Dataset", "url": "http://example.org/data"}]
    assert admin.patch(path, json={"name": "Renamed"}).json()["external_links"] == changed["external_links"]
    with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as restarted:
        assert restarted.get(path).json()["external_links"] == changed["external_links"]
        listed = next(item for item in restarted.get("/api/projects").json() if item["id"] == project["id"])
        assert listed["external_links"] == changed["external_links"]
        assert restarted.patch(path, json={"external_links": []}).json()["external_links"] == []
        assert restarted.get(path).json()["external_links"] == []


@pytest.mark.parametrize("links", [
    None,
    [{"label": "Unsafe", "url": "javascript:alert(1)"}],
    [{"label": "Unsafe", "url": "file:///tmp/file"}],
    [{"label": "Blank", "url": ""}],
    [{"label": " ", "url": "https://example.org"}],
    [{"label": "x" * 81, "url": "https://example.org"}],
    [{"label": "Link", "url": "https://example.org"}] * 21,
])
def test_invalid_links_rejected_without_mutation(workspace, links):
    admin, _ = workspace
    project = admin.post("/api/projects", json={"name": "Research", "external_links": LINKS}).json()
    path = f"/api/projects/{project['id']}"
    assert admin.patch(path, json={"external_links": links}).status_code == 422
    assert admin.post("/api/projects", json={"name": "Rejected", "external_links": links}).status_code == 422
    assert admin.get(path).json() == project
    assert len(admin.get("/api/projects").json()) == 1


def test_existing_sqlite_projects_receive_empty_links(tmp_path):
    project_id = str(uuid4())
    with sqlite3.connect(tmp_path / "workbench.sqlite3") as conn:
        conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL, created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO projects VALUES (?, ?, ?, ?)",
                     (project_id, "Existing", "Existing description", "2026-01-01T00:00:00+00:00"))
    for _ in range(2):
        with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as admin:
            project = admin.get(f"/api/projects/{project_id}").json()
            assert project["name"] == "Existing" and project["description"] == "Existing description"
            assert project["external_links"] == []
            assert project["created_at"] == "2026-01-01T00:00:00+00:00"


@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_only_project_owner_can_manage_links(workspace, role):
    admin, application = workspace
    shared = admin.post("/api/projects", json={"name": "Shared", "external_links": LINKS}).json()
    hidden = admin.post("/api/projects", json={"name": "Hidden", "external_links": LINKS}).json()
    invitation = admin.post(f"/api/projects/{shared['id']}/invites", json={"role": role}).json()
    with TestClient(application) as member:
        assert member.post("/api/auth/accept-invite", json={
            "invite_token": invitation["invite_token"], "username": role,
            "display_name": role, "password": "project-links-test-password",
        }).status_code == 200
        path = f"/api/projects/{shared['id']}"
        assert member.get(path).json()["external_links"] == LINKS
        assert member.patch(path, json={"external_links": []}).status_code == 403
        assert member.get(f"/api/projects/{hidden['id']}").status_code == 404
        assert member.patch(f"/api/projects/{hidden['id']}", json={"external_links": []}).status_code == 404
        owned = member.post("/api/projects", json={"name": "Owned"}).json()
        assert member.patch(f"/api/projects/{owned['id']}", json={"external_links": LINKS}).json()["external_links"] == LINKS
    assert admin.get(path).json()["external_links"] == LINKS
