import pytest
from fastapi.testclient import TestClient

from test_workbench import client, posted, project, run, invite, acceptance
from test_pins import resource


def search(client, pid, q="needle", **params):
    response = client.get("/api/search", params={"project_id": pid, "q": q, **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_search_across_current_resources_and_direct_links(client):
    pid = project(client)["id"]
    expected = set()
    for kind in ["document", "reference", "result", "task", "milestone"]:
        item = resource(client, pid, kind, "Needle " + kind)
        expected.add((kind, item["id"]))
    execution = run(client, pid, name="Needle execution")
    expected.add(("run", execution["id"]))
    expected.add(("result", execution["result_id"]))
    rows = search(client, pid)["items"]
    assert {(row["kind"], row["id"]) for row in rows} == expected
    assert all(row["path"].startswith(f"/projects/{pid}/") for row in rows)
    assert len(search(client, pid, kind="task")["items"]) == 1


def test_document_body_search_and_literal_wildcards(client):
    pid = project(client)["id"]
    document = posted(client, "/api/documents", {"project_id": pid, "title": "Unrelated title", "kind": "doc", "content": {
        "type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "中文针测试 100%_exact <b>literal</b>"}]}],
    }})
    for query in ["中文针", "100%_exact", "%", "_"]:
        rows = search(client, pid, query)["items"]
        assert len(rows) == 1 and rows[0]["id"] == document["id"]
        assert "中文针" in rows[0]["excerpt"]
    assert search(client, pid, "paragraph")["items"] == []
    assert search(client, pid, "   ") == {"items": [], "has_more": False}


def test_search_excludes_deleted_and_old_revisions_but_labels_archives(client):
    pid = project(client)["id"]
    document = resource(client, pid, "document", "Needle archive")
    assert client.patch(f'/api/documents/{document["id"]}/archive', json={"version": document["version"], "archived": True}).status_code == 200
    for kind in ["document", "reference", "task", "milestone"]:
        item = resource(client, pid, kind, "Needle deleted")
        params = {"version": item["version"]} if kind in {"document", "milestone", "task"} else {}
        assert client.delete(f'/api/{kind}s/{item["id"]}', params=params).status_code == 204
    result = resource(client, pid, "result", "Needle obsolete")
    posted(client, f'/api/runs/{result["run_id"]}/results', {
        "key": "measurement", "title": "Current result", "kind": "metrics", "payload": {"values": {"needle": 1}}, "expected_revision": result["revision"],
    })
    rows = search(client, pid)["items"]
    assert [row["id"] for row in rows] == [document["id"]]
    assert rows[0]["archived_at"]
    assert len(search(client, pid, "Current result")["items"]) == 1


def test_search_pagination_is_stable_and_limits_are_validated(client):
    pid = project(client)["id"]
    for i in range(5):
        resource(client, pid, "task", f"Needle {i}")
    first = search(client, pid, limit=2)
    second = search(client, pid, limit=2, offset=2)
    last = search(client, pid, limit=2, offset=4)
    assert first["has_more"] and second["has_more"] and not last["has_more"]
    assert [row["title"] for page in [first, second, last] for row in page["items"]] == [f"Needle {i}" for i in range(5)]
    for params in [{"limit": 51}, {"offset": -1}, {"q": "x" * 201}, {"kind": "unknown"}]:
        assert client.get('/api/search', params={"project_id": pid, "q": "needle", **params}).status_code == 422


@pytest.mark.parametrize("role", ["viewer", "runner", "editor"])
def test_search_membership_and_project_isolation(client, role):
    permitted = project(client)["id"]
    secret = project(client, "Secret")["id"]
    visible = resource(client, permitted, "task", "Needle allowed")
    resource(client, secret, "task", "Needle private")
    invitation = invite(client, permitted, role)
    with TestClient(client.app) as member:
        posted(member, "/api/auth/accept-invite", acceptance(invitation, f"search-{role}"))
        assert [row["id"] for row in search(member, permitted)["items"]] == [visible["id"]]
        assert member.get('/api/search', params={"project_id": secret, "q": "needle"}).status_code == 404
        assert member.get('/api/search', params={"project_id": secret, "q": " "}).status_code == 404
    with TestClient(client.app) as anonymous:
        assert anonymous.get('/api/search', params={"project_id": permitted, "q": "needle"}).status_code == 401
