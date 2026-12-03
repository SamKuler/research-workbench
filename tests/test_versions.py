from concurrent.futures import ThreadPoolExecutor
import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from workbench import db
from test_workbench import acceptance, client, collaboration, invite, posted, project, run


def make_document(client, project_id=None, **fields):
    return posted(client, '/api/documents', {
        'project_id': project_id or project(client)['id'], 'title': 'Initial', 'kind': 'doc', **fields,
    })


@pytest.mark.parametrize('kind,content', [('doc', {'type': 'doc', 'content': []}), ('deck', {}), ('doc', None)])
def test_document_history_restore_and_noop(client, kind, content):
    doc = make_document(client, kind=kind, content=content)
    url = f"/api/documents/{doc['id']}"
    first = client.get(url + '/versions/1').json()
    assert first['content'] == content and first['kind'] == kind
    assert first['document_id'] == doc['id'] and first['actor_name']
    saved = client.put(url, json={'content': {'revision': 2}, 'title': 'Second', 'version': 1})
    assert saved.status_code == 200 and saved.json()['version'] == 2
    second = client.get(url + '/versions/2').json()
    noop = client.put(url, json={'content': {'revision': 2}, 'version': 2})
    assert noop.json() == saved.json()
    assert len(client.get(url + '/versions').json()) == 2
    assert client.put(url, json={'content': {'revision': 2}, 'version': 1}).status_code == 409
    restored = posted(client, url + '/restore', {'source_version': 1, 'version': 2})
    assert restored['version'] == 3 and restored['content'] == content and restored['title'] == 'Initial'
    assert client.get(url + '/versions/3').json()['restored_from'] == 1
    assert client.get(url + '/versions/1').json() == first
    assert client.get(url + '/versions/2').json() == second
    history = client.get(url + '/versions').json()
    assert [v['version'] for v in history] == [3, 2, 1]
    assert set(history[0]) == {'version', 'title', 'created_at', 'actor_name', 'restored_from'}
    assert client.post(url + '/restore', json={'source_version': 1, 'version': 2}).status_code == 409
    assert client.post(url + '/restore', json={'source_version': 99, 'version': 3}).status_code == 404
    assert client.get(url).json() == restored
    assert client.get(url + '/versions/99').status_code == 404


def test_restore_optimistic_lock_serializes_concurrent_requests(client):
    doc = make_document(client)
    url = f"/api/documents/{doc['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(url + '/restore', json={
            'source_version': 1, 'version': 1,
        }), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert [v['version'] for v in client.get(url + '/versions').json()] == [2, 1]


def test_history_permissions_and_actor_names(collaboration):
    admin, application = collaboration
    own, hidden = project(admin), project(admin)
    doc, secret = make_document(admin, own['id']), make_document(admin, hidden['id'])
    url = f"/api/documents/{doc['id']}"
    with TestClient(application) as viewer:
        posted(viewer, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], 'viewer'), 'viewer'))
        assert viewer.get(url + '/versions').is_success
        assert viewer.get(url + '/versions/1').is_success
        assert viewer.post(url + '/restore', json={'source_version': 1, 'version': 1}).status_code == 403
        for suffix in ['/versions', '/versions/1']:
            assert viewer.get(f"/api/documents/{secret['id']}" + suffix).status_code == 404
        assert viewer.post(f"/api/documents/{secret['id']}/restore", json={
            'source_version': 1, 'version': 1,
        }).status_code == 404
    with TestClient(application) as editor:
        posted(editor, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], 'editor'), 'editor'))
        assert editor.put(url, json={'content': {}, 'version': 1}).is_success
        assert editor.get(url + '/versions/2').json()['actor_name'] == 'Editor'
    token = posted(admin, f"/api/projects/{own['id']}/tokens", {
        'name': 'Paper automation', 'permissions': ['read', 'documents:write'],
    })
    with TestClient(application, headers={'Authorization': f"Bearer {token['token']}"}) as agent:
        assert agent.post(url + '/restore', json={'source_version': 1, 'version': 2}).is_success
        assert agent.get(url + '/versions/3').json()['actor_name'] == 'Paper automation'


def test_legacy_database_gets_only_current_snapshot_and_parent_column(tmp_path):
    with sqlite3.connect(tmp_path / 'workbench.sqlite3') as conn:
        conn.executescript('''
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL,
                description TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE documents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                title TEXT NOT NULL, kind TEXT NOT NULL, content JSON NOT NULL,
                version INTEGER NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE runs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                task_id TEXT, name TEXT NOT NULL, status TEXT NOT NULL, stage TEXT,
                total INTEGER, completed INTEGER NOT NULL, cost_usd FLOAT NOT NULL,
                input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
                config JSON NOT NULL, error TEXT, created_at TEXT NOT NULL,
                heartbeat_at TEXT NOT NULL, finished_at TEXT, result_id TEXT NOT NULL);
            INSERT INTO projects VALUES ('p', 'Legacy', '', '2026-01-01');
            INSERT INTO documents VALUES ('d', 'p', 'Old draft', 'doc', '{"value":7}', 7, '2026-01-02');
            INSERT INTO runs VALUES ('r', 'p', NULL, 'Old run', 'completed', NULL,
                NULL, 0, 0, 0, 0, '{}', NULL, '2026-01-01', '2026-01-01', NULL, 'result');
        ''')
    for _ in range(2):
        engine = db.open_database(tmp_path)
        with engine.connect() as conn:
            versions = db.fetch(conn, select(db.document_versions))
            assert len(versions) == 1
            assert versions[0] == {
                'document_id': 'd', 'version': 7, 'title': 'Old draft', 'content': {'value': 7},
                'created_at': '2026-01-02', 'actor_name': '历史基线', 'restored_from': None,
            }
            assert db.get(conn, db.runs, 'r')['parent_run_id'] is None
        engine.dispose()


def test_rerun_inherits_task_and_preserves_results(client):
    p = project(client)
    task = posted(client, '/api/tasks', {'project_id': p['id'], 'title': 'Evaluation'})
    parent = run(client, p['id'], task_id=task['id'], config={'seed': 1})
    posted(client, f"/api/runs/{parent['id']}/records", {'records': [{'sample_id': 'one', 'score': .3}]})
    assert client.patch(f"/api/runs/{parent['id']}", json={'status': 'completed'}).is_success
    result_url = f"/api/results/{parent['result_id']}"
    original = client.get(result_url).json()
    child = run(client, p['id'], parent_run_id=parent['id'], config={'seed': 2})
    assert child['parent_run_id'] == parent['id'] and child['task_id'] == task['id']
    assert child['result_id'] != parent['result_id'] and child['config'] == {'seed': 2}
    assert client.get(f"/api/runs/{child['id']}/records").json() == []
    posted(client, f"/api/runs/{child['id']}/records", {'records': [{'sample_id': 'one', 'score': .9}]})
    assert client.get(result_url).json() == original
    assert client.get(f"/api/runs/{parent['id']}/records").json()[0]['score'] == .3
    assert client.get(f"/api/runs?project_id={p['id']}").json()[0]['parent_run_id'] == parent['id']


@pytest.mark.parametrize('terminal_order', [('old', 'new'), ('new', 'old')])
@pytest.mark.parametrize('latest_status,expected', [('failed', 'failed'), ('completed', 'done'), ('cancelled', 'todo')])
def test_task_status_tracks_any_active_then_latest_run(client, terminal_order, latest_status, expected):
    p = project(client)
    task = posted(client, '/api/tasks', {'project_id': p['id'], 'title': 'Concurrent'})
    old = run(client, p['id'], task_id=task['id'])
    new = run(client, p['id'], parent_run_id=old['id'])
    items = {'old': old, 'new': new}
    statuses = {'old': 'completed', 'new': latest_status}
    for index, key in enumerate(terminal_order):
        response = client.patch(f"/api/runs/{items[key]['id']}", json={'status': statuses[key]})
        assert response.is_success
        assert client.get('/api/tasks').json()[0]['status'] == ('running' if index == 0 else expected)


def test_parent_project_task_and_permission_boundaries(collaboration):
    admin, application = collaboration
    first, second = project(admin), project(admin)
    task = posted(admin, '/api/tasks', {'project_id': first['id'], 'title': 'Parent task'})
    different = posted(admin, '/api/tasks', {'project_id': first['id'], 'title': 'Other task'})
    parent = run(admin, first['id'], task_id=task['id'])
    hidden = run(admin, second['id'])
    for task_id in [None, different['id']]:
        assert admin.post('/api/runs', json={
            'project_id': first['id'], 'name': 'Mismatch', 'parent_run_id': parent['id'], 'task_id': task_id,
        }).status_code == 409
    assert admin.post('/api/runs', json={
        'project_id': first['id'], 'name': 'Mismatch', 'parent_run_id': hidden['id'],
    }).status_code == 409
    with TestClient(application) as runner:
        posted(runner, '/api/auth/accept-invite', acceptance(invite(admin, first['id'], 'runner'), 'runner'))
        assert runner.post('/api/runs', json={
            'project_id': first['id'], 'name': 'Hidden parent', 'parent_run_id': hidden['id'],
        }).status_code == 404
        child = run(runner, first['id'], parent_run_id=parent['id'])
        assert child['task_id'] == task['id']
    token = posted(admin, f"/api/projects/{first['id']}/tokens", {
        'name': 'Write only', 'permissions': ['runs:write'],
    })
    with TestClient(application, headers={'Authorization': f"Bearer {token['token']}"}) as agent:
        assert agent.post('/api/runs', json={
            'project_id': first['id'], 'name': 'Unreadable parent', 'parent_run_id': parent['id'],
        }).status_code == 403


def test_document_json_type_changes_are_new_versions(client):
    doc = make_document(client, content={'value': True, 'other': []})
    url = f"/api/documents/{doc['id']}"
    changed = client.put(url, json={'content': {'value': 1, 'other': []}, 'version': 1})
    assert changed.is_success and changed.json()['version'] == 2
    reordered = client.put(url, json={'content': {'other': [], 'value': 1}, 'version': 2})
    assert reordered.json() == changed.json()
    assert client.get(url + '/versions/1').json()['content']['value'] is True


def test_snapshot_and_document_update_roll_back_together(client, monkeypatch):
    from workbench import documents

    doc = make_document(client)
    url = f"/api/documents/{doc['id']}"
    history = client.get(url + '/versions').json()
    original = documents.snapshot

    def interrupted_snapshot(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('Interrupted transaction')

    monkeypatch.setattr(documents, 'snapshot', interrupted_snapshot)
    with pytest.raises(RuntimeError, match='Interrupted transaction'):
        client.put(url, json={'content': {'changed': True}, 'version': 1})
    assert client.get(url).json() == doc
    assert client.get(url + '/versions').json() == history
