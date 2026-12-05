import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from workbench import db
from workbench.app import create_app
from test_workbench import current_task_version, client, posted, project, run, HEADERS


def entries(client, pid):
    response = client.get('/api/trash', params={'project_id': pid})
    assert response.status_code == 200
    return response.json()


def restore(client, row):
    return client.post(f'/api/trash/{row["kind"]}/{row["id"]}/restore', json={'deleted_at': row['deleted_at']})


def purge(client, row):
    return client.delete(f'/api/trash/{row["kind"]}/{row["id"]}', params={'deleted_at': row['deleted_at']})


@pytest.mark.parametrize('kind,body', [
    ('references', {'title': 'Synthetic paper', 'notes': 'Evidence notes'}),
    ('expenses', {'title': 'Synthetic cost', 'amount': 12, 'currency': 'CNY', 'usd_rate': .14, 'date': '2026-01-01'}),
    ('documents', {'title': 'Synthetic document', 'kind': 'doc', 'content': {'type': 'doc', 'content': [{'type': 'paragraph'}]}}),
    ('documents', {'title': 'Synthetic deck', 'kind': 'deck', 'content': {'slides': []}}),
])
def test_restore_same_identity_and_stale_deletion_stamp(client, kind, body):
    pid = project(client)['id']
    original = posted(client, '/api/' + kind, {**body, 'project_id': pid})
    path = f'/api/{kind}/{original["id"]}'
    query = {'version': original['version']} if kind in ('expenses', 'documents') else {}
    assert client.delete(path, params=query).status_code == 204
    old = entries(client, pid)[0]
    assert client.get('/api/' + kind, params={'project_id': pid}).json() == []
    if kind != 'expenses':
        assert client.get(path).status_code == 404
    if kind == 'documents':
        assert client.get(path + '/versions').status_code == 404
        assert client.get(path + '/comments').status_code == 404
    if kind == 'expenses':
        assert client.get('/api/budget', params={'project_id': pid}).json()['expense_cost_usd'] == 0
    assert restore(client, old).status_code == 204
    restored = client.get('/api/' + kind, params={'project_id': pid}).json()[0]
    assert restored['id'] == original['id'] and restored['version'] == original['version'] + 2
    for field in ('content', 'notes', 'amount', 'currency', 'usd_rate'):
        if field in original: assert restored[field] == original[field]
    if kind == 'expenses':
        assert client.get('/api/budget', params={'project_id': pid}).json()['expense_cost_usd'] == pytest.approx(1.68)
    query = {'version': restored['version']} if kind in ('expenses', 'documents') else {}
    assert client.delete(path, params=query).status_code == 204
    assert restore(client, old).status_code == 409
    assert purge(client, old).status_code == 409
    fresh = entries(client, pid)[0]
    assert purge(client, fresh).status_code == 204
    assert entries(client, pid) == []
    assert restore(client, fresh).status_code == 404


def test_task_restore_preserves_run_binding_and_blocks_new_work(client):
    pid = project(client)['id']
    task = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Synthetic task', 'budget_usd': 8})
    execution = run(client, pid, task_id=task['id'])
    assert client.delete('/api/tasks/' + task['id'], params={"version": current_task_version(client, task['id'])}).status_code == 409
    assert client.patch('/api/runs/' + execution['id'], json={'status': 'completed', 'cost_usd': 2}).status_code == 200
    assert client.delete('/api/tasks/' + task['id'], params={"version": current_task_version(client, task['id'])}).status_code == 204
    row = entries(client, pid)[0]
    assert client.get('/api/runs/' + execution['id']).json()['task_id'] == task['id']
    assert client.post('/api/tasks/' + task['id'] + '/claim').status_code == 404
    assert client.post('/api/runs', json={'project_id': pid, 'task_id': task['id'], 'name': 'Blocked'}).status_code == 404
    assert client.post('/api/runs', json={'project_id': pid, 'parent_run_id': execution['id'], 'name': 'Blocked rerun'}).status_code == 404
    budget = client.get('/api/budget', params={'project_id': pid}).json()
    assert budget['allocated_usd'] == 0 and budget['run_cost_usd'] == 2
    assert restore(client, row).status_code == 204
    assert client.get('/api/budget', params={'project_id': pid}).json()['allocated_usd'] == 8
    assert client.get('/api/runs/' + execution['id']).json()['task_id'] == task['id']


def test_document_history_comments_and_archive_survive_restore_then_purge(client, tmp_path):
    pid = project(client)['id']
    doc = posted(client, '/api/documents', {'project_id': pid, 'title': 'Material', 'kind': 'doc'})
    posted(client, f'/api/documents/{doc["id"]}/comments', {'body': 'Note', 'document_version': 1})
    archived = client.patch(f'/api/documents/{doc["id"]}/archive', json={'version': 1, 'archived': True}).json()
    assert client.delete(f'/api/documents/{doc["id"]}', params={'version': 1}).status_code == 409
    assert client.delete(f'/api/documents/{doc["id"]}', params={'version': archived['version']}).status_code == 204
    assert restore(client, entries(client, pid)[0]).status_code == 204
    read = client.get(f'/api/documents/{doc["id"]}').json()
    assert read['archived_at'] == archived['archived_at']
    assert len(client.get(f'/api/documents/{doc["id"]}/comments').json()) == 1
    assert len(client.get(f'/api/documents/{doc["id"]}/versions').json()) == 4
    assert client.delete(f'/api/documents/{doc["id"]}', params={'version': read['version']}).status_code == 204
    assert purge(client, entries(client, pid)[0]).status_code == 204
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        assert conn.scalar(select(db.document_versions.c.version).where(db.document_versions.c.document_id == doc['id'])) is None
        assert conn.scalar(select(db.document_comments.c.id).where(db.document_comments.c.document_id == doc['id'])) is None
    engine.dispose()


def test_project_roles_restore_and_purge_permissions(client):
    pid = project(client)['id']
    task = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Synthetic'})
    assert client.delete('/api/tasks/' + task['id'], params={"version": current_task_version(client, task['id'])}).status_code == 204
    row = entries(client, pid)[0]
    for role, expected in [('viewer', 403), ('editor', 204)]:
        inv = posted(client, f'/api/projects/{pid}/invites', {'role': role})
        with TestClient(client.app) as member:
            posted(member, '/api/auth/accept-invite', {'invite_token': inv['invite_token'], 'username': role, 'password': 'synthetic-password'})
            assert purge(member, row).status_code == 403
            assert restore(member, row).status_code == expected
    assert entries(client, pid) == []
    assert client.delete('/api/tasks/' + task['id'], params={"version": current_task_version(client, task['id'])}).status_code == 204
    row = entries(client, pid)[0]
    token = posted(client, f'/api/projects/{pid}/tokens', {'name': 'Scope', 'permissions': ['read', 'tasks:write']})
    with TestClient(client.app, headers={'Authorization': 'Bearer ' + token['token']}) as agent:
        assert purge(agent, row).status_code == 403
        assert restore(agent, row).status_code == 204


def test_soft_delete_migration_retains_original_rows(tmp_path):
    import sqlite3
    with TestClient(create_app(tmp_path, 'test-secret'), headers=HEADERS) as api:
        pid = project(api)['id']
        task = posted(api, '/api/tasks', {'project_id': pid, 'title': 'Legacy'})
    with sqlite3.connect(tmp_path / 'workbench.sqlite3') as conn:
        for table in ['tasks', 'references', 'expenses', 'documents']:
            conn.execute(f'ALTER TABLE "{table}" DROP COLUMN deleted_at')
    with TestClient(create_app(tmp_path, 'test-secret'), headers=HEADERS) as api:
        actual = api.get('/api/tasks', params={'project_id': pid}).json()[0]
        assert actual['id'] == task['id'] and actual['deleted_at'] is None
        assert entries(api, pid) == []


def test_milestone_purge_detaches_visible_and_trashed_tasks(client, tmp_path):
    pid = project(client)['id']
    first = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Visible'})
    second = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Trashed'})
    engine = db.open_database(tmp_path)
    stamp = db.now()
    milestone_id = db.new_id()
    with db.write_transaction(engine) as conn:
        conn.execute(db.milestones.insert().values(id=milestone_id, project_id=pid, title='Phase', description='', deliverable='', version=1, created_at=stamp, updated_at=stamp, deleted_at=stamp))
        conn.execute(db.tasks.update().where(db.tasks.c.project_id == pid).values(milestone_id=milestone_id))
    assert client.delete('/api/tasks/' + second['id'], params={"version": current_task_version(client, second['id'])}).status_code == 204
    item = next(e for e in entries(client, pid) if e['kind'] == 'milestone')
    assert restore(client, item).status_code == 204
    with db.write_transaction(engine) as conn:
        restored = db.get(conn, db.milestones, milestone_id)
        assert restored['version'] == 2
        conn.execute(db.milestones.update().where(db.milestones.c.id == milestone_id).values(deleted_at=db.now()))
    item = next(e for e in entries(client, pid) if e['kind'] == 'milestone')
    assert purge(client, item).status_code == 204
    with engine.connect() as conn:
        assert db.get(conn, db.tasks, first['id'])['milestone_id'] is None
        assert db.get(conn, db.tasks, second['id'], include_deleted=True)['milestone_id'] is None
    engine.dispose()
