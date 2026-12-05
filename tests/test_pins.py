import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from workbench import db

from workbench.app import create_app
from test_workbench import current_task_version, client, posted, project, run, invite, acceptance, HEADERS


def resource(client, pid, kind, title="Synthetic pinned item"):
    if kind == "result":
        execution = run(client, pid)
        return posted(client, f'/api/runs/{execution["id"]}/results', {
            "key": "measurement", "title": title, "kind": "metrics",
            "payload": {"values": {"score": 1}},
        })
    fields = {"kind": "doc"} if kind == "document" else {}
    return posted(client, f"/api/{kind}s", {"project_id": pid, "title": title, **fields})


def pin(client, kind, item, pinned=True, **kwargs):
    return client.put(f'/api/pins/{kind}/{item["id"]}', json={"pinned": pinned}, **kwargs)


def listed(client, pid, **kwargs):
    response = client.get("/api/pins", params={"project_id": pid}, **kwargs)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("kind", ["document", "reference", "result", "task", "milestone"])
def test_pin_idempotence_and_metadata_independence(client, kind):
    pid = project(client)["id"]
    item = resource(client, pid, kind)
    path = f'/api/{kind}s/{item["id"]}'
    before = client.get(path).json() if kind != "task" else client.get("/api/tasks", params={"project_id": pid}).json()[0]
    saved = pin(client, kind, item)
    assert saved.status_code == 200, saved.text
    assert saved.json()["pinned_at"]
    assert pin(client, kind, item).json() == saved.json()
    assert listed(client, pid) == [saved.json()]
    after = client.get(path).json() if kind != "task" else client.get("/api/tasks", params={"project_id": pid}).json()[0]
    assert after == before
    assert pin(client, kind, item, False).json()["pinned_at"] is None
    assert pin(client, kind, item, False).json()["pinned_at"] is None
    assert listed(client, pid) == []


def test_pins_survive_restart(tmp_path):
    with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as first:
        pid = project(first)["id"]
        item = resource(first, pid, "document")
        saved = pin(first, "document", item).json()
    with TestClient(create_app(tmp_path, "test-secret"), headers=HEADERS) as reopened:
        assert listed(reopened, pid) == [saved]


def test_result_pin_precedes_pagination_and_survives_revision(client):
    pid = project(client)["id"]
    old = resource(client, pid, "result", "Old result")
    middle = resource(client, pid, "result", "Middle result")
    newest = resource(client, pid, "result", "Newest result")
    saved = pin(client, "result", old).json()
    params = {"project_id": pid, "kind": "metrics", "limit": 1, "pinned_first": True}
    assert client.get("/api/results", params=params).json()[0]["id"] == old["id"]
    assert client.get("/api/results", params={**params, "offset": 1}).json()[0]["id"] == newest["id"]
    assert client.get("/api/results", params={**params, "offset": 2}).json()[0]["id"] == middle["id"]
    assert client.get("/api/results", params={**params, "pinned_first": False}).json()[0]["id"] == newest["id"]
    updated = posted(client, f'/api/runs/{old["run_id"]}/results', {
        "key": "measurement", "title": "Old result", "kind": "metrics",
        "payload": {"values": {"score": 2}}, "expected_revision": old["revision"],
    })
    assert updated["id"] == old["id"] and updated["revision"] > old["revision"]
    assert listed(client, pid) == [saved]
    assert client.get("/api/results", params=params).json()[0]["revision"] == updated["revision"]
    assert client.get("/api/results", params={**params, "search": "Middle"}).json()[0]["id"] == middle["id"]
    assert client.get("/api/results", params={**params, "run_id": newest["run_id"]}).json()[0]["id"] == newest["id"]
    assert pin(client, "result", old, False).status_code == 200
    assert listed(client, pid) == []


@pytest.mark.parametrize("kind", ["document", "reference", "task", "milestone"])
def test_deleted_resources_hide_pins_and_restoration_preserves_them(client, tmp_path, kind):
    pid = project(client)["id"]
    item = resource(client, pid, kind)
    saved = pin(client, kind, item).json()
    path = f'/api/{kind}s/{item["id"]}'
    params = {"version": item["version"]} if kind in {"document", "milestone", "task"} else {}
    assert client.delete(path, params=params).status_code == 204
    assert listed(client, pid) == []
    assert pin(client, kind, item).status_code == 404
    deleted = client.get("/api/trash", params={"project_id": pid}).json()[0]
    assert client.post(f'/api/trash/{kind}/{item["id"]}/restore', json={"deleted_at": deleted["deleted_at"]}).status_code == 204
    assert listed(client, pid) == [saved]
    params = {"version": item["version"] + 2} if kind in {"document", "milestone", "task"} else {}
    assert client.delete(path, params=params).status_code == 204
    deleted = client.get("/api/trash", params={"project_id": pid}).json()[0]
    assert client.delete(f'/api/trash/{kind}/{item["id"]}', params={"deleted_at": deleted["deleted_at"]}).status_code == 204
    assert listed(client, pid) == []
    assert pin(client, kind, item).status_code == 404
    engine = db.open_database(tmp_path)
    try:
        with engine.connect() as conn:
            assert conn.scalar(select(db.project_pins.c.resource_id).where(
                db.project_pins.c.kind == kind, db.project_pins.c.resource_id == item["id"],
            )) is None
    finally:
        engine.dispose()


def test_pins_do_not_follow_tasks_moved_to_another_project(client):
    first, second = project(client)["id"], project(client, "Second project")["id"]
    item = resource(client, first, "task")
    saved = pin(client, "task", item).json()
    assert client.patch(f'/api/tasks/{item["id"]}', json={"version": current_task_version(client, item["id"]), "project_id": second}).status_code == 200
    assert listed(client, first) == listed(client, second) == []
    assert client.patch(f'/api/tasks/{item["id"]}', json={"version": current_task_version(client, item["id"]), "project_id": first}).status_code == 200
    assert listed(client, first) == []
    assert client.patch(f'/api/tasks/{item["id"]}', json={"version": current_task_version(client, item["id"]), "project_id": second}).status_code == 200
    changed = pin(client, "task", item).json()
    assert changed["pinned_at"] != saved["pinned_at"]
    assert listed(client, second) == [changed]
    assert listed(client, first) == []


def test_shared_pin_permissions_and_site_admin_isolation(client):
    pid = project(client)["id"]
    item = resource(client, pid, "document")
    with TestClient(client.app) as member:
        posted(member, "/api/auth/accept-invite", acceptance(invite(client, pid, "viewer"), "pin-viewer"))
        member_id = member.get("/api/auth/me").json()["id"]
        for role in ("viewer", "runner"):
            assert client.patch(f'/api/projects/{pid}/members/{member_id}', json={"role": role}).status_code == 200
            assert pin(member, "document", item).status_code == 403
            assert listed(member, pid) == []
        assert client.patch(f'/api/projects/{pid}/members/{member_id}', json={"role": "editor"}).status_code == 200
        assert pin(member, "document", item).status_code == 200
        assert len(listed(member, pid)) == 1
        private = project(member, "Member-owned project")["id"]
        private_item = resource(member, private, "document")
        assert pin(member, "document", private_item).status_code == 200
        assert client.get("/api/pins", params={"project_id": private}).status_code == 404
        assert pin(client, "document", private_item).status_code == 404
        assert len(listed(client, pid)) == 1
    token = posted(client, f'/api/projects/{pid}/tokens', {
        "name": "All existing permissions", "permissions": ["read", "runs:write", "tasks:write", "documents:write", "artifacts:write"],
    })
    headers = {"Authorization": "Bearer " + token["token"]}
    assert len(listed(client, pid, headers=headers)) == 1
    assert pin(client, "document", item, False, headers=headers).status_code == 403
    assert client.get("/api/pins", params={"project_id": private}, headers=headers).status_code == 404
    assert pin(client, "document", private_item, headers=headers).status_code == 404


def test_pin_payload_validation_and_unknown_resources(client):
    pid = project(client)["id"]
    item = resource(client, pid, "task")
    assert client.put(f'/api/pins/task/{item["id"]}', json={"pinned": True, "project_id": pid}).status_code == 422
    assert client.put(f'/api/pins/budget/{item["id"]}', json={"pinned": True}).status_code == 422
    assert client.put('/api/pins/task/00000000-0000-0000-0000-000000000001', json={"pinned": True}).status_code == 404


def test_pin_details_join_current_metadata_without_content_or_duplicate_revisions(client):
    pid = project(client)['id']
    items = {kind: resource(client, pid, kind, f'Synthetic {kind}') for kind in ('document', 'reference', 'result', 'task', 'milestone')}
    deck = posted(client, '/api/documents', {'project_id': pid, 'kind': 'deck', 'title': 'Synthetic deck'})
    for kind, item in items.items():
        assert pin(client, kind, item).status_code == 200
    assert pin(client, 'document', deck).status_code == 200
    archived = client.patch('/api/documents/' + deck['id'] + '/archive', json={'archived': True, 'version': deck['version']})
    assert archived.status_code == 200
    result = items['result']
    latest = posted(client, f'/api/runs/{result["run_id"]}/results', {
        'key': result['key'], 'title': 'Revised measurement', 'kind': 'metrics',
        'payload': {'values': {'score': 7}}, 'expected_revision': result['revision'],
    })
    document = items['document']
    updated = client.put('/api/documents/' + document['id'], json={
        'title': 'Revised document', 'content': {'type': 'doc', 'content': []}, 'version': document['version'],
    })
    assert updated.status_code == 200
    response = client.get('/api/pins', params={'project_id': pid, 'include_details': True})
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 6 and len({(row['kind'], row['resource_id']) for row in rows}) == 6
    assert rows[0]['resource_id'] == deck['id']
    assert rows[0]['resource_kind'] == 'deck' and rows[0]['archived_at']
    by_id = {row['resource_id']: row for row in rows}
    assert by_id[result['id']]['title'] == latest['title'] and by_id[result['id']]['version'] == latest['revision']
    assert by_id[document['id']]['title'] == updated.json()['title']
    assert by_id[items['task']['id']]['status'] == items['task']['status']
    assert all(set(row) == {'kind', 'resource_id', 'pinned_at', 'title', 'resource_kind', 'version', 'status', 'archived_at'} for row in rows)
    assert all(set(row) == {'kind', 'resource_id', 'pinned_at'} for row in listed(client, pid))
    assert client.delete('/api/tasks/' + items['task']['id'], params={"version": current_task_version(client, items['task']['id'])}).status_code == 204
    assert len(client.get('/api/pins', params={'project_id': pid, 'include_details': True}).json()) == 5


def test_pin_details_use_project_read_access_and_hide_inaccessible_titles(client):
    pid = project(client)['id']
    item = resource(client, pid, 'document', 'Shared summary')
    assert pin(client, 'document', item).status_code == 200
    with TestClient(client.app) as viewer:
        posted(viewer, '/api/auth/accept-invite', acceptance(invite(client, pid, 'viewer'), 'summary-viewer'))
        params = {'project_id': pid, 'include_details': True}
        assert viewer.get('/api/pins', params=params).json()[0]['title'] == item['title']
        private = project(viewer, 'Private summaries')['id']
        hidden = resource(viewer, private, 'reference', 'Private title')
        assert pin(viewer, 'reference', hidden).status_code == 200
        assert client.get('/api/pins', params={'project_id': private, 'include_details': True}).status_code == 404
        assert len(client.get('/api/pins', params=params).json()) == 1
    token = posted(client, f'/api/projects/{pid}/tokens', {'name': 'Summary reader', 'permissions': ['read']})
    assert client.get('/api/pins', params=params, headers={'Authorization': 'Bearer ' + token['token']}).json()[0]['title'] == item['title']
