from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from workbench import db
from workbench.app import create_app

HEADERS = {"Authorization": "Bearer test-secret"}


@pytest.fixture
def workspace(tmp_path):
    application = create_app(tmp_path, "test-secret")
    with TestClient(application, headers=HEADERS) as admin:
        project = admin.post("/api/projects", json={"name": "Literature"}).json()
        yield admin, application, project["id"]


def create_reference(client, project_id, **fields):
    response = client.post("/api/references", json={
        "project_id": project_id, "title": "Related work", **fields,
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_reference_crud_persists_across_restart(workspace, tmp_path):
    admin, _, project_id = workspace
    item = create_reference(admin, project_id, authors="A. Researcher; B. Researcher", year=2025,
                            venue="Conference", url="https://example.org/paper", doi="10.1234/paper")
    assert item["notes"] == "" and item["reading_status"] == "unread"
    assert item["version"] == 1 and item["created_at"] == item["updated_at"]
    path = f"/api/references/{item['id']}"
    response = admin.put(path, json={"version": 1, "notes": "Useful baseline", "reading_status": "read",
                                     "year": None, "url": ""})
    assert response.status_code == 200
    saved = response.json()
    assert saved["version"] == 2 and saved["notes"] == "Useful baseline"
    assert saved["year"] is None and saved["url"] == "" and saved["reading_status"] == "read"
    assert saved["title"] == item["title"] and saved["created_at"] == item["created_at"]
    assert saved["updated_at"] > saved["created_at"]
    with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as restarted:
        assert restarted.get(path).json() == saved
        assert restarted.get("/api/references", params={"project_id": project_id}).json() == [saved]
        response = restarted.delete(path)
        assert response.status_code == 204 and response.content == b""
        assert restarted.get(path).status_code == 404
        assert restarted.get("/api/references", params={"project_id": project_id}).json() == []
        assert restarted.delete(path).status_code == 404


def test_simultaneous_edits_use_version_lock(workspace):
    admin, _, project_id = workspace
    item = create_reference(admin, project_id)
    path = f"/api/references/{item['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda title: admin.put(path, json={"version": 1, "title": title}),
                                  ["First edit", "Second edit"]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response.json() for response in responses if response.status_code == 200)
    assert winner["version"] == 2
    assert admin.get(path).json() == winner
    assert admin.put(path, json={"notes": "Missing version"}).status_code == 422


@pytest.mark.parametrize("permissions", [["read"], ["read", "documents:write"], ["documents:write"]])
def test_project_token_isolation_and_permissions(workspace, permissions):
    admin, application, project_id = workspace
    item = create_reference(admin, project_id)
    second = admin.post("/api/projects", json={"name": "Private"}).json()
    hidden = create_reference(admin, second["id"])
    credential = admin.post(f"/api/projects/{project_id}/tokens", json={
        "name": "Bibliography", "permissions": permissions,
    }).json()
    with TestClient(application, headers={"Authorization": f"Bearer {credential['token']}"}) as client:
        readable = "read" in permissions
        writable = "documents:write" in permissions
        path = f"/api/references/{item['id']}"
        assert client.get(path).status_code == (200 if readable else 403)
        listing = client.get("/api/references")
        assert listing.status_code == (200 if readable else 403)
        if readable:
            assert [entry["id"] for entry in listing.json()] == [item["id"]]
        assert client.get("/api/references", params={"project_id": second["id"]}).status_code == 404
        hidden_path = f"/api/references/{hidden['id']}"
        assert client.get(hidden_path).status_code == 404
        assert client.put(hidden_path, json={"version": 1, "title": "Attempt"}).status_code == 404
        assert client.delete(hidden_path).status_code == 404
        assert client.post("/api/references", json={"project_id": second["id"], "title": "Attempt"}).status_code == 404
        created = client.post("/api/references", json={"project_id": project_id, "title": "New"})
        assert created.status_code == (200 if writable else 403)
        assert client.put(path, json={"version": 1, "notes": "Edit"}).status_code == (200 if writable else 403)
        assert client.delete(path).status_code == (204 if writable else 403)
    assert admin.get(hidden_path).json() == hidden
    if not writable:
        assert admin.get(path).json() == item


def test_viewer_reads_only_joined_project(workspace):
    admin, application, project_id = workspace
    item = create_reference(admin, project_id)
    other = admin.post("/api/projects", json={"name": "Other"}).json()
    hidden = create_reference(admin, other["id"])
    invitation = admin.post(f"/api/projects/{project_id}/invites", json={"role": "viewer"}).json()
    with TestClient(application) as viewer:
        joined = viewer.post("/api/auth/accept-invite", json={
            "invite_token": invitation["invite_token"], "username": "reader",
            "display_name": "Reader", "password": "strong-reader-password",
        })
        assert joined.status_code == 200
        assert viewer.get("/api/references").json() == [item]
        assert viewer.get(f"/api/references/{hidden['id']}").status_code == 404
        path = f"/api/references/{item['id']}"
        assert viewer.get(path).json() == item
        assert viewer.post("/api/references", json={"project_id": project_id, "title": "New"}).status_code == 403
        assert viewer.put(path, json={"version": 1, "notes": "Edit"}).status_code == 403
        assert viewer.delete(path).status_code == 403


@pytest.mark.parametrize("fields", [
    {"url": "javascript:alert(1)"}, {"url": "data:text/html,unsafe"}, {"url": "file:///tmp/paper"},
    {"url": "ftp://example.org/paper"}, {"url": "https://"}, {"url": "//example.org/paper"},
    {"title": "  "}, {"reading_status": "finished"}, {"year": True}, {"notes": None},
])
def test_invalid_reference_fields_do_not_change_data(workspace, fields):
    admin, _, project_id = workspace
    item = create_reference(admin, project_id)
    path = f"/api/references/{item['id']}"
    assert admin.post("/api/references", json={"project_id": project_id, "title": "New", **fields}).status_code == 422
    assert admin.put(path, json={"version": 1, **fields}).status_code == 422
    assert admin.get(path).json() == item
    assert admin.get("/api/references").json() == [item]


def test_unknown_project_and_reference(workspace):
    admin, _, _ = workspace
    missing = str(uuid4())
    assert admin.post("/api/references", json={"project_id": missing, "title": "New"}).status_code == 404
    assert admin.get(f"/api/references/{missing}").status_code == 404
    assert admin.put(f"/api/references/{missing}", json={"version": 1, "notes": "Edit"}).status_code == 404
    assert admin.delete(f"/api/references/{missing}").status_code == 404


def test_existing_database_adds_reference_table(tmp_path):
    engine = db.open_database(tmp_path)
    with engine.begin() as conn:
        db.references.drop(conn)
        existing = db.create(conn, db.projects, id=db.new_id(), name="Existing project",
                             description="", created_at=db.now())
    engine.dispose()
    with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as client:
        assert client.get(f"/api/projects/{existing['id']}").json()["name"] == "Existing project"
        item = create_reference(client, existing["id"])
        assert client.get(f"/api/references/{item['id']}").json() == item
