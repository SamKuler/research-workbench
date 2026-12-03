from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from workbench import db
from test_workbench import acceptance, client, collaboration, invite, posted, project


def make_document(client, project_id=None, **fields):
    return posted(client, '/api/documents', {
        'project_id': project_id or project(client, 'Comment fixtures')['id'],
        'title': 'Sample material', 'kind': 'doc',
        'content': {'type': 'doc', 'content': [
            {'type': 'paragraph', 'content': [
                {'type': 'text', 'text': 'First '},
                {'type': 'text', 'text': 'passage', 'marks': [{'type': 'bold'}]},
            ]},
            {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Second passage'}]},
        ]}, **fields,
    })


def endpoint(document):
    return f"/api/documents/{document['id']}/comments"


def comment(client, document, **fields):
    return posted(client, endpoint(document), {
        'body': 'Review this passage', 'document_version': document['version'], **fields,
    })


def test_comments_bind_anchors_to_exact_saved_snapshot(client):
    document = make_document(client)
    url = endpoint(document)
    root = comment(client, document, anchor={'kind': 'text', 'quote': 'First passage'})
    assert root['document_id'] == document['id']
    assert root['anchor'] == {'kind': 'text', 'quote': 'First passage'}
    assert root['author_name'] == 'Admin'
    assert root['parent_id'] is None and root['version'] == 1
    assert root['created_at'] == root['updated_at']
    assert root['can_edit'] and root['can_resolve']
    assert set(root) == {'id', 'document_id', 'parent_id', 'body', 'document_version', 'anchor',
                         'author_name', 'created_at', 'updated_at', 'resolved_at', 'deleted_at',
                         'version', 'can_edit', 'can_resolve'}
    assert client.put(f"/api/documents/{document['id']}", json={
        'version': 1, 'content': {'type': 'doc', 'content': [
            {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Replacement'}]},
        ]},
    }).status_code == 200
    assert comment(client, document, anchor={'kind': 'text', 'quote': 'First passage'})['document_version'] == 1
    for version, anchor, status in [
        (2, {'kind': 'text', 'quote': 'First passage'}, 422),
        (1, {'kind': 'text', 'quote': 'Replacement'}, 422),
        (1, {'kind': 'text', 'quote': 'passageSecond'}, 422),
        (1, {'kind': 'slide', 'slide_id': 'slide-one'}, 422),
        (99, None, 404),
    ]:
        assert client.post(url, json={
            'body': 'Sample', 'document_version': version, 'anchor': anchor,
        }).status_code == status
    assert comment(client, {**document, 'version': 2}, anchor={
        'kind': 'text', 'quote': 'Replacement',
    })['document_version'] == 2


def test_slide_anchors_require_slide_id_in_requested_deck_version(client):
    deck = make_document(client, kind='deck', content={
        'slides': [{'id': 'slide-one', 'elements': [{'id': 'element-one'}]}],
    })
    assert comment(client, deck, anchor={'kind': 'slide', 'slide_id': 'slide-one'})['anchor']['slide_id'] == 'slide-one'
    for anchor in [{'kind': 'slide', 'slide_id': 'element-one'},
                   {'kind': 'slide', 'slide_id': 'missing'},
                   {'kind': 'text', 'quote': 'slide-one'}]:
        assert client.post(endpoint(deck), json={
            'body': 'Sample', 'document_version': 1, 'anchor': anchor,
        }).status_code == 422
    client.put(f"/api/documents/{deck['id']}", json={'version': 1, 'content': {'slides': []}})
    assert client.post(endpoint(deck), json={
        'body': 'Sample', 'document_version': 2,
        'anchor': {'kind': 'slide', 'slide_id': 'slide-one'},
    }).status_code == 422
    assert comment(client, deck, anchor={'kind': 'slide', 'slide_id': 'slide-one'})['document_version'] == 1


def test_threads_resolve_filter_and_soft_delete_preserve_replies(client):
    document = make_document(client)
    root = comment(client, document)
    url = endpoint(document)
    root_url = f"{url}/{root['id']}"
    reply = comment(client, document, parent_id=root['id'], body='Reply body')
    assert not reply['can_resolve'] and reply['can_edit']
    assert client.post(url, json={'body': 'Nested', 'document_version': 1,
                                  'parent_id': reply['id']}).status_code == 422
    assert client.patch(f"{url}/{reply['id']}", json={'version': 1, 'resolved': True}).status_code == 422
    resolved = client.patch(root_url, json={'version': 1, 'resolved': True}).json()
    assert resolved['resolved_at'] and resolved['version'] == 2
    assert client.get(url, params={'include_resolved': False}).json() == []
    assert [row['id'] for row in client.get(url).json()] == [root['id'], reply['id']]
    assert client.patch(root_url, json={'version': 2, 'resolved': False}).status_code == 200
    assert client.delete(root_url, params={'version': 3}).status_code == 204
    rows = client.get(url).json()
    assert rows[0]['body'] == '' and rows[0]['deleted_at'] and rows[0]['version'] == 4
    assert rows[0]['can_resolve'] and not rows[0]['can_edit']
    assert rows[1] == reply
    assert comment(client, document, parent_id=root['id'])['parent_id'] == root['id']
    assert client.patch(root_url, json={'version': 4, 'body': 'Restore'}).status_code == 403
    assert client.patch(root_url, json={'version': 4, 'resolved': True}).status_code == 200
    assert client.get(url, params={'include_resolved': False}).json() == []


def test_roles_and_owner_moderation(collaboration):
    admin, application = collaboration
    document = make_document(admin)
    root = comment(admin, document)
    url = endpoint(document)
    with ExitStack() as stack:
        members = {}
        for role in ['viewer', 'runner', 'editor']:
            member = stack.enter_context(TestClient(application))
            posted(member, '/api/auth/accept-invite', acceptance(invite(admin, document['project_id'], role), role))
            members[role] = member
        for role in ['viewer', 'runner']:
            member = members[role]
            assert not member.get(url).json()[0]['can_edit']
            assert not member.get(url).json()[0]['can_resolve']
            assert member.post(url, json={'body': 'Denied', 'document_version': 1}).status_code == 403
            assert member.patch(f"{url}/{root['id']}", json={'version': 1, 'resolved': True}).status_code == 403
            assert member.delete(f"{url}/{root['id']}?version=1").status_code == 403
        editor = members['editor']
        assert not editor.get(url).json()[0]['can_edit']
        assert editor.get(url).json()[0]['can_resolve']
        assert editor.patch(f"{url}/{root['id']}", json={'version': 1, 'body': 'Denied'}).status_code == 403
        assert editor.delete(f"{url}/{root['id']}?version=1").status_code == 403
        assert editor.patch(f"{url}/{root['id']}", json={'version': 1, 'resolved': True}).status_code == 200
        own = comment(editor, document)
        assert own['author_name'] == 'Editor' and own['can_edit']
        own_url = f"{url}/{own['id']}"
        assert editor.patch(own_url, json={'version': 1, 'body': 'Own edit'}).status_code == 200
        assert admin.patch(own_url, json={'version': 2, 'body': 'Moderated'}).status_code == 200
        assert admin.delete(own_url, params={'version': 3}).status_code == 204


def test_token_ownership_uses_identity_and_project_boundaries(collaboration):
    admin, application = collaboration
    document = make_document(admin)
    foreign = make_document(admin)
    foreign_comment = comment(admin, foreign)
    url = endpoint(document)
    with ExitStack() as stack:
        agents = []
        for permissions in [['read', 'documents:write'], ['read', 'documents:write'], ['read']]:
            token = posted(admin, f"/api/projects/{document['project_id']}/tokens", {
                'name': 'Same visible name', 'permissions': permissions,
            })
            agents.append(stack.enter_context(TestClient(application, headers={
                'Authorization': f"Bearer {token['token']}",
            })))
        first, second, reader = agents
        root = comment(first, document)
        assert root['author_name'] == 'Same visible name'
        assert first.get(url).json()[0]['can_edit']
        assert not second.get(url).json()[0]['can_edit']
        root_url = f"{url}/{root['id']}"
        assert second.patch(root_url, json={'version': 1, 'body': 'Other token'}).status_code == 403
        assert second.delete(root_url, params={'version': 1}).status_code == 403
        assert second.patch(root_url, json={'version': 1, 'resolved': True}).status_code == 200
        assert first.patch(root_url, json={'version': 2, 'body': 'Own token'}).status_code == 200
        assert reader.post(url, json={'body': 'Read only', 'document_version': 1}).status_code == 403
        assert not reader.get(url).json()[0]['can_edit'] and not reader.get(url).json()[0]['can_resolve']
        for agent in agents:
            assert agent.get(endpoint(foreign)).status_code == 404
            assert agent.post(endpoint(foreign), json={'body': 'Hidden', 'document_version': 1}).status_code == 404
            assert agent.patch(f"{endpoint(foreign)}/{foreign_comment['id']}", json={
                'body': 'Hidden', 'version': 1,
            }).status_code == 404
            assert agent.delete(f"{endpoint(foreign)}/{foreign_comment['id']}?version=1").status_code == 404
        assert first.post(url, json={'body': 'Wrong parent', 'document_version': 1,
                                    'parent_id': foreign_comment['id']}).status_code == 404
        assert first.patch(f"{url}/{foreign_comment['id']}", json={'version': 1, 'resolved': True}).status_code == 404
        other = make_document(admin, document['project_id'])
        assert first.post(endpoint(other), json={'body': 'Wrong document', 'document_version': 1,
                                               'parent_id': root['id']}).status_code == 404


def test_comment_cas_serializes_competing_edits_and_delete(client):
    document = make_document(client)
    root = comment(client, document)
    url = f"{endpoint(document)}/{root['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda body: client.patch(url, json={
            'version': 1, 'body': body,
        }), ['First edit', 'Second edit']))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response.json() for response in responses if response.status_code == 200)
    assert client.get(endpoint(document)).json() == [winner]
    assert client.delete(url, params={'version': 1}).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        patch = pool.submit(client.patch, url, json={'version': 2, 'resolved': True})
        deletion = pool.submit(client.delete, url, params={'version': 2})
        statuses = [patch.result().status_code, deletion.result().status_code]
    assert 409 in statuses and len(set(statuses) & {200, 204}) == 1
    current = client.get(endpoint(document)).json()[0]
    assert current['version'] == 3
    assert bool(current['deleted_at']) != bool(current['resolved_at'])


def test_archived_comments_are_read_only(client):
    document = make_document(client)
    root = comment(client, document)
    url = endpoint(document)
    assert client.patch(f"/api/documents/{document['id']}/archive", json={
        'version': 1, 'archived': True,
    }).status_code == 200
    row = client.get(url).json()[0]
    assert not row['can_edit'] and not row['can_resolve']
    assert client.post(url, json={'body': 'Denied', 'document_version': 1}).status_code == 409
    assert client.patch(f"{url}/{root['id']}", json={'version': 1, 'body': 'Denied'}).status_code == 409
    assert client.patch(f"{url}/{root['id']}", json={'version': 1, 'resolved': True}).status_code == 409
    assert client.delete(f"{url}/{root['id']}?version=1").status_code == 409
    assert client.get(url).json() == [row]


@pytest.mark.parametrize('payload', [
    {'body': ''}, {'body': '  '}, {'body': 'x' * 10001}, {'document_version': 0}, {'document_version': True},
    {'anchor': {'kind': 'text', 'quote': ''}}, {'anchor': {'kind': 'text', 'quote': ' '}},
    {'anchor': {'kind': 'text', 'quote': 'Admin'}},
])
def test_comment_create_rejects_invalid_body_versions_and_anchor(client, payload):
    document = make_document(client)
    assert client.post(endpoint(document), json={
        'body': 'Sample', 'document_version': 1, **payload,
    }).status_code == 422
    assert client.get(endpoint(document)).json() == []


def test_comment_patch_validation_and_missing_rows(client):
    document = make_document(client)
    root = comment(client, document)
    url = endpoint(document)
    for payload in [{'version': 1}, {'version': 1, 'body': None},
                    {'version': 1, 'resolved': None}, {'version': 1, 'resolved': 'true'},
                    {'version': 1, 'body': ''}, {'version': True, 'body': 'Text'}]:
        assert client.patch(f"{url}/{root['id']}", json=payload).status_code == 422
    assert client.delete(f"{url}/{root['id']}").status_code == 422
    assert client.patch(f"{url}/{uuid4()}", json={'version': 1, 'body': 'Text'}).status_code == 404
    assert client.get(url).json() == [root]


def test_comment_table_creation_preserves_existing_documents(tmp_path):
    engine = db.open_database(tmp_path)
    with db.write_transaction(engine) as conn:
        db.create(conn, db.projects, id='p', name='Sample', description='', created_at=db.now())
        document = db.create(conn, db.documents, id='d', project_id='p', title='Saved', kind='doc',
                             content={'type': 'doc'}, version=1, updated_at=db.now())
        db.document_comments.drop(conn)
    engine.dispose()
    for _ in range(2):
        engine = db.open_database(tmp_path)
        with engine.connect() as conn:
            assert db.get(conn, db.documents, 'd') == document
            assert db.fetch(conn, select(db.document_comments)) == []
            versions = db.fetch(conn, select(db.document_versions))
            assert len(versions) == 1 and versions[0]['content'] == document['content']
        engine.dispose()


def test_replies_inherit_root_snapshot_and_anchor(client):
    document = make_document(client)
    root = comment(client, document, anchor={'kind': 'text', 'quote': 'First passage'})
    assert client.put(f"/api/documents/{document['id']}", json={
        'version': 1, 'content': {'type': 'doc', 'content': [
            {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Next version'}]},
        ]},
    }).status_code == 200
    reply = comment(client, {**document, 'version': 2}, parent_id=root['id'],
                    anchor={'kind': 'text', 'quote': 'Next version'})
    assert reply['document_version'] == root['document_version']
    assert reply['anchor'] == root['anchor']
    assert reply['parent_id'] == root['id']
    assert client.post(endpoint(document), json={
        'body': 'Missing snapshot', 'document_version': 99, 'parent_id': root['id'],
    }).status_code == 404
