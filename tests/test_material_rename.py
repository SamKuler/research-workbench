from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from test_versions import make_document
from test_workbench import acceptance, client, collaboration, invite, posted, project


@pytest.mark.parametrize('kind,content', [
    ('doc', {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Body text'}]}]}),
    ('deck', {'slides': [{'id': 's1', 'elements': []}]}),
])
def test_rename_updates_title_preserves_content_and_records_history(client, kind, content):
    doc = make_document(client, kind=kind, title='原始标题', content=content)
    url = f"/api/documents/{doc['id']}"
    pin = client.put(f"/api/pins/document/{doc['id']}", json={'pinned': True})
    assert pin.status_code == 200

    renamed = client.patch(url, json={'title': '  更新后的材料标题  ', 'version': 1})
    assert renamed.status_code == 200
    renamed = renamed.json()
    assert renamed['title'] == '更新后的材料标题'
    assert renamed['version'] == 2
    assert renamed['content'] == content
    assert client.get(url).json() == renamed

    # Same title after trimming is a no-op and does not bump version.
    same = client.patch(url, json={'title': ' 更新后的材料标题 ', 'version': 2})
    assert same.status_code == 200
    assert same.json() == renamed

    history = client.get(url + '/versions').json()
    assert [(v['version'], v['title']) for v in history] == [(2, '更新后的材料标题'), (1, '原始标题')]
    assert client.get(url + '/versions/2').json()['content'] == content

    # Search and shared pins reflect the renamed title immediately.
    search = client.get('/api/search', params={'project_id': doc['project_id'], 'q': '更新后的材料标题'}).json()
    assert [item['id'] for item in search['items']] == [doc['id']]
    pins = client.get('/api/pins', params={'project_id': doc['project_id'], 'include_details': True}).json()
    assert pins[0]['title'] == '更新后的材料标题'

    # Restoring v1 restores the original title.
    restored = client.post(url + '/restore', json={'source_version': 1, 'version': 2})
    assert restored.status_code == 200
    assert restored.json()['title'] == '原始标题'
    assert restored.json()['version'] == 3


def test_rename_rejects_invalid_archived_deleted_and_stale_inputs(client):
    doc = make_document(client, title='初始文档')
    url = f"/api/documents/{doc['id']}"

    for bad_payload in [
        {'title': '', 'version': 1},
        {'title': '   ', 'version': 1},
        {'title': None, 'version': 1},
        {'title': 'x' * 301, 'version': 1},
        {'title': '合法标题', 'version': 1, 'content': {}},
    ]:
        assert client.patch(url, json=bad_payload).status_code == 422

    # Stale version rejected.
    assert client.patch(url, json={'title': '冲突标题', 'version': 99}).status_code == 409

    # Archived material cannot be renamed until unarchived.
    archived = client.patch(url + '/archive', json={'archived': True, 'version': 1}).json()
    assert client.patch(url, json={'title': '归档时改名', 'version': archived['version']}).status_code == 409

    unarchived = client.patch(url + '/archive', json={'archived': False, 'version': archived['version']}).json()
    ok = client.patch(url, json={'title': '恢复后改名', 'version': unarchived['version']})
    assert ok.status_code == 200
    assert ok.json()['title'] == '恢复后改名'

    # Soft-deleted material returns 404.
    deleted = client.delete(url, params={'version': ok.json()['version']})
    assert deleted.status_code == 204
    assert client.patch(url, json={'title': '回收站改名', 'version': ok.json()['version'] + 1}).status_code == 404


def test_rename_serializes_concurrent_writes(client):
    doc = make_document(client, title='并发基线')
    url = f"/api/documents/{doc['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda idx: client.patch(url, json={
            'title': f'并发标题 {idx}', 'version': 1,
        }), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 409]
    current = client.get(url).json()
    assert current['version'] == 2
    assert current['title'] in {'并发标题 0', '并发标题 1'}
    assert [v['version'] for v in client.get(url + '/versions').json()] == [2, 1]


def test_rename_permissions_project_isolation_and_actor(collaboration):
    admin, application = collaboration
    own, hidden = project(admin), project(admin)
    doc, secret = make_document(admin, own['id'], title='初始名'), make_document(admin, hidden['id'], title='隐藏名')
    url = f"/api/documents/{doc['id']}"

    for role in ['viewer', 'runner']:
        with TestClient(application) as member:
            posted(member, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], role), role))
            assert member.patch(url, json={'title': '无权改名', 'version': 1}).status_code == 403
            assert member.patch(f"/api/documents/{secret['id']}", json={'title': '越权改名', 'version': 1}).status_code == 404

    with TestClient(application) as editor:
        posted(editor, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], 'editor'), 'editor'))
        renamed = editor.patch(url, json={'title': '协作者改名', 'version': 1})
        assert renamed.status_code == 200
        assert editor.get(url + '/versions/2').json()['actor_name'] == 'Editor'

    for permissions, expected in [(['read'], 403), (['read', 'documents:write'], 200)]:
        token = posted(admin, f"/api/projects/{own['id']}/tokens", {
            'name': 'Rename agent', 'permissions': permissions,
        })
        with TestClient(application, headers={'Authorization': f"Bearer {token['token']}"}) as agent:
            assert agent.patch(f"/api/documents/{secret['id']}", json={'title': '越权', 'version': 1}).status_code == 404
            response = agent.patch(url, json={'title': '代理改名', 'version': 2})
            assert response.status_code == expected

    assert admin.get(url + '/versions/3').json()['actor_name'] == 'Rename agent'


def test_rename_and_snapshot_roll_back_together(client, monkeypatch):
    from workbench import documents

    doc = make_document(client, title='回滚前标题')
    url = f"/api/documents/{doc['id']}"
    original = documents.snapshot

    def interrupted_snapshot(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('Interrupted transaction')

    monkeypatch.setattr(documents, 'snapshot', interrupted_snapshot)
    with pytest.raises(RuntimeError, match='Interrupted transaction'):
        client.patch(url, json={'title': '回滚后不应存在', 'version': 1})
    assert client.get(url).json() == doc
    assert [v['version'] for v in client.get(url + '/versions').json()] == [1]
