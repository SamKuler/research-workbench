from concurrent.futures import ThreadPoolExecutor
import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from workbench import db
from test_versions import make_document
from test_workbench import acceptance, client, collaboration, invite, posted, project


@pytest.mark.parametrize('kind,content', [('doc', {'type': 'doc', 'content': []}), ('deck', {})])
def test_archive_preserves_content_history_and_can_be_reopened(client, kind, content):
    doc = make_document(client, kind=kind, content=content)
    url = f"/api/documents/{doc['id']}"
    assert doc['archived_at'] is None
    original_version = client.get(url + '/versions/1').json()
    archived = client.patch(url + '/archive', json={'archived': True, 'version': 1})
    assert archived.status_code == 200
    archived = archived.json()
    assert archived['archived_at'] == archived['updated_at']
    assert archived['version'] == 2
    assert archived['content'] == content and archived['title'] == doc['title']
    assert client.get(url).json() == archived
    assert client.get(url + '/versions/1').json() == original_version
    assert client.get('/api/documents').json() == []
    assert client.get('/api/documents', params={
        'include_archived': True, 'project_id': doc['project_id'], 'kind': kind,
    }).json() == [archived]
    assert client.patch(url + '/archive', json={'archived': True, 'version': 2}).json() == archived
    assert client.put(url, json={'content': {'edited': True}, 'version': 2}).status_code == 409
    assert client.post(url + '/restore', json={'source_version': 1, 'version': 2}).status_code == 409
    assert [v['version'] for v in client.get(url + '/versions').json()] == [2, 1]
    reopened = client.patch(url + '/archive', json={'archived': False, 'version': 2}).json()
    assert reopened['archived_at'] is None and reopened['version'] == 3
    assert reopened['content'] == content
    assert client.patch(url + '/archive', json={'archived': False, 'version': 3}).json() == reopened
    assert client.get('/api/documents').json() == [reopened]
    edited = client.put(url, json={'content': {'edited': True}, 'version': 3})
    assert edited.status_code == 200 and edited.json()['version'] == 4
    restored = client.post(url + '/restore', json={'source_version': 2, 'version': 4}).json()
    assert restored['archived_at'] is None and restored['content'] == content
    assert restored['version'] == 5
    assert client.get(url + '/versions/5').json()['restored_from'] == 2


def test_archive_uses_current_version_and_serializes_competing_writes(client):
    doc = make_document(client)
    url = f"/api/documents/{doc['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.patch(url + '/archive', json={
            'archived': True, 'version': 1,
        }), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 409]
    archived = client.get(url).json()
    assert client.patch(url + '/archive', json={'archived': False, 'version': 1}).status_code == 409
    assert client.put(url, json={'content': {'stale': True}, 'version': 1}).status_code == 409
    assert client.get(url).json() == archived
    assert [v['version'] for v in client.get(url + '/versions').json()] == [2, 1]


def test_archive_permissions_project_isolation_and_actor(collaboration):
    admin, application = collaboration
    own, hidden = project(admin), project(admin)
    doc, secret = make_document(admin, own['id']), make_document(admin, hidden['id'])
    url = f"/api/documents/{doc['id']}"
    for role in ['viewer', 'runner']:
        with TestClient(application) as member:
            posted(member, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], role), role))
            assert member.patch(url + '/archive', json={'archived': True, 'version': 1}).status_code == 403
            assert member.patch(f"/api/documents/{secret['id']}/archive", json={
                'archived': True, 'version': 1,
            }).status_code == 404
            assert [d['id'] for d in member.get('/api/documents?include_archived=true').json()] == [doc['id']]
    with TestClient(application) as editor:
        posted(editor, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], 'editor'), 'editor'))
        assert editor.patch(url + '/archive', json={'archived': True, 'version': 1}).status_code == 200
        assert editor.get(url + '/versions/2').json()['actor_name'] == 'Editor'
    for permissions, expected in [(['read'], 403), (['read', 'documents:write'], 200)]:
        token = posted(admin, f"/api/projects/{own['id']}/tokens", {
            'name': 'Materials agent', 'permissions': permissions,
        })
        with TestClient(application, headers={'Authorization': f"Bearer {token['token']}"}) as agent:
            assert agent.get('/api/documents').json() == []
            assert [d['id'] for d in agent.get('/api/documents?include_archived=true').json()] == [doc['id']]
            assert agent.get(url).status_code == 200
            assert agent.get(url + '/versions/1').status_code == 200
            assert agent.patch(f"/api/documents/{secret['id']}/archive", json={
                'archived': True, 'version': 1,
            }).status_code == 404
            response = agent.patch(url + '/archive', json={'archived': False, 'version': 2})
            assert response.status_code == expected
    assert admin.get(url + '/versions/3').json()['actor_name'] == 'Materials agent'


def test_legacy_documents_migrate_as_active_without_changing_content(tmp_path):
    with sqlite3.connect(tmp_path / 'workbench.sqlite3') as conn:
        conn.executescript('''
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL,
                description TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE documents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
                title TEXT NOT NULL, kind TEXT NOT NULL, content JSON NOT NULL,
                version INTEGER NOT NULL, updated_at TEXT NOT NULL);
            INSERT INTO projects VALUES ('p', 'Legacy', '', '2026-01-01');
            INSERT INTO documents VALUES ('d', 'p', 'Old draft', 'doc', '{"value":7}', 7, '2026-01-02');
        ''')
    for _ in range(2):
        engine = db.open_database(tmp_path)
        with engine.connect() as conn:
            doc = db.get(conn, db.documents, 'd')
            assert doc['archived_at'] is None and doc['version'] == 7
            assert doc['content'] == {'value': 7}
            assert len(db.fetch(conn, select(db.document_versions))) == 1
        engine.dispose()


def test_archive_and_snapshot_roll_back_together(client, monkeypatch):
    from workbench import documents

    doc = make_document(client)
    url = f"/api/documents/{doc['id']}"
    original = documents.snapshot

    def interrupted_snapshot(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('Interrupted transaction')

    monkeypatch.setattr(documents, 'snapshot', interrupted_snapshot)
    with pytest.raises(RuntimeError, match='Interrupted transaction'):
        client.patch(url + '/archive', json={'archived': True, 'version': 1})
    assert client.get(url).json() == doc
    assert [v['version'] for v in client.get(url + '/versions').json()] == [1]
