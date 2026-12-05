from io import BytesIO

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from workbench import db
from workbench.app import create_app
from test_workbench import HEADERS, acceptance, collaboration, invite, posted, project, run


@pytest.fixture
def separated_projects(collaboration):
    admin, application = collaboration
    administrative = project(admin, 'Admin-owned project')
    with TestClient(application) as owner:
        posted(owner, '/api/auth/accept-invite', acceptance(invite(admin, administrative['id'], 'viewer'), 'project-owner'))
        private = project(owner, 'Independent project')
        yield admin, owner, application, administrative, private


def test_site_admin_without_membership_cannot_enumerate_or_access_project_data(separated_projects):
    admin, owner, _, administrative, private = separated_projects
    pid = private['id']
    task = posted(owner, '/api/tasks', {'project_id': pid, 'title': 'Private task'})
    execution = run(owner, pid, task_id=task['id'])
    document = posted(owner, '/api/documents', {'project_id': pid, 'kind': 'doc', 'title': 'Private document'})
    reference = posted(owner, '/api/references', {'project_id': pid, 'title': 'Private citation'})
    posted(owner, '/api/expenses', {'project_id': pid, 'title': 'Private expense', 'amount_usd': 1, 'date': '2026-12-04', 'category': 'compute'})
    upload = owner.post('/api/artifacts', data={'project_id': pid}, files={'file': ('sample.txt', BytesIO(b'synthetic evidence'), 'text/plain')})
    assert upload.status_code == 200
    artifact = upload.json()
    assert [p['id'] for p in admin.get('/api/projects').json()] == [administrative['id']]
    for resource in ('tasks', 'runs', 'results', 'documents', 'references', 'expenses', 'artifacts'):
        assert admin.get('/api/' + resource).json() == [], resource
        assert admin.get('/api/' + resource, params={'project_id': pid}).status_code == 404
    for path in (
        f'/projects/{pid}', f'/projects/{pid}/members', f'/projects/{pid}/tokens', f'/projects/{pid}/invites',
        f'/runs/{execution["id"]}', f'/runs/{execution["id"]}/records', f'/runs/{execution["id"]}/metrics',
        f'/results/{execution["result_id"]}', f'/results/{execution["result_id"]}/versions',
        f'/results/{execution["result_id"]}/chart.svg', f'/results/{execution["result_id"]}/export',
        f'/documents/{document["id"]}', f'/documents/{document["id"]}/versions', f'/documents/{document["id"]}/comments',
        f'/references/{reference["id"]}', f'/artifacts/{artifact["id"]}/content', f'/budget?project_id={pid}',
    ):
        assert admin.get('/api' + path).status_code == 404, path
    assert admin.patch(f'/api/projects/{pid}', json={'name': 'Unauthorized'}).status_code == 404
    assert admin.post('/api/tasks', json={'project_id': pid, 'title': 'Unauthorized'}).status_code == 404
    assert admin.delete(f'/api/tasks/{task["id"]}', params={'version': task['version']}).status_code == 404
    assert admin.post(f'/api/projects/{pid}/tokens', json={'name': 'Unauthorized', 'permissions': ['read']}).status_code == 404
    assert admin.get('/api/admin/users').is_success
    assert owner.get('/api/admin/users').status_code == 403


def test_site_admin_joins_and_uses_actual_project_role(separated_projects):
    admin, owner, _, _, private = separated_projects
    pid = private['id']
    admin_id = admin.get('/api/auth/me').json()['id']
    posted(admin, '/api/auth/accept-invite', {'invite_token': invite(owner, pid, 'viewer')['invite_token']})
    assert admin.get('/api/projects/' + pid).json()['role'] == 'viewer'
    assert admin.post('/api/tasks', json={'project_id': pid, 'title': 'Denied'}).status_code == 403
    assert admin.patch('/api/projects/' + pid, json={'name': 'Denied'}).status_code == 403
    assert admin.get(f'/api/projects/{pid}/tokens').status_code == 403
    member = f'/api/projects/{pid}/members/{admin_id}'
    assert owner.patch(member, json={'role': 'editor'}).is_success
    assert admin.get('/api/projects/' + pid).json()['role'] == 'editor'
    task = posted(admin, '/api/tasks', {'project_id': pid, 'title': 'Allowed'})
    assert admin.delete('/api/tasks/' + task['id'], params={'version': task['version']}).status_code == 204
    assert admin.post(f'/api/projects/{pid}/invites', json={'role': 'viewer'}).status_code == 403
    assert admin.patch('/api/projects/' + pid, json={'name': 'Denied'}).status_code == 403
    assert owner.delete(member).status_code == 204
    assert admin.get('/api/projects/' + pid).status_code == 404
    assert admin.get('/api/admin/users').is_success
    assert owner.get('/api/projects/' + pid).json()['role'] == 'owner'


def test_cross_project_associations_use_membership_visibility(separated_projects):
    admin, owner, _, own, private = separated_projects
    task = posted(owner, '/api/tasks', {'project_id': private['id'], 'title': 'Private'})
    execution = run(owner, private['id'])
    def attach_task():
        return admin.post('/api/runs', json={'project_id': own['id'], 'task_id': task['id'], 'name': 'Invalid association'})
    def attach_artifact():
        return admin.post('/api/artifacts', data={'project_id': own['id'], 'run_id': execution['id']}, files={'file': ('sample.txt', b'synthetic', 'text/plain')})
    assert attach_task().status_code == 404
    assert attach_artifact().status_code == 404
    posted(admin, '/api/auth/accept-invite', {'invite_token': invite(owner, private['id'], 'viewer')['invite_token']})
    assert attach_task().status_code == 409
    assert attach_artifact().status_code == 409


def test_admin_personal_token_remains_limited_by_membership(separated_projects):
    admin, owner, application, _, private = separated_projects
    pid = private['id']
    posted(admin, '/api/auth/accept-invite', {'invite_token': invite(owner, pid, 'editor')['invite_token']})
    credential = posted(admin, f'/api/projects/{pid}/tokens', {'name': 'Personal', 'permissions': ['read', 'tasks:write']})
    admin_id = admin.get('/api/auth/me').json()['id']
    assert credential['member_user_id'] == admin_id
    with TestClient(application, headers={'Authorization': 'Bearer ' + credential['token']}) as token:
        posted(token, '/api/tasks', {'project_id': pid, 'title': 'Allowed'})
        assert owner.patch(f'/api/projects/{pid}/members/{admin_id}', json={'role': 'viewer'}).is_success
        assert token.post('/api/tasks', json={'project_id': pid, 'title': 'Denied'}).status_code == 403
        assert token.get('/api/projects/' + pid).is_success
        assert owner.delete(f'/api/projects/{pid}/members/{admin_id}').status_code == 204
        assert token.get('/api/projects/' + pid).status_code == 401


def test_restart_preserves_memberships_without_assigning_admin_to_orphans(tmp_path):
    application = create_app(tmp_path, 'test-secret')
    with TestClient(application, headers=HEADERS) as admin:
        retained = project(admin, 'Retained ownership')
        orphan = project(admin, 'Unassigned project')
        execution = run(admin, retained['id'])
    engine = db.open_database(tmp_path)
    with db.write_transaction(engine) as conn:
        conn.execute(db.memberships.delete().where(db.memberships.c.project_id == orphan['id']))
        conn.execute(db.runs.update().where(db.runs.c.id == execution['id']).values(actor_user_id=None))
        expected = db.fetch(conn, select(db.memberships))
    with TestClient(create_app(tmp_path, 'test-secret'), headers=HEADERS) as admin:
        assert [p['id'] for p in admin.get('/api/projects').json()] == [retained['id']]
        assert admin.get('/api/projects/' + orphan['id']).status_code == 404
    with engine.connect() as conn:
        assert db.fetch(conn, select(db.memberships)) == expected
        assert db.get(conn, db.runs, execution['id'])['actor_user_id'] is None
    engine.dispose()


def test_first_admin_bootstrap_preserves_single_user_project_access(tmp_path):
    engine = db.open_database(tmp_path)
    with db.write_transaction(engine) as conn:
        legacy = db.create(conn, db.projects, id=db.new_id(), name='Legacy single-user project', description='', created_at=db.now())
    with TestClient(create_app(tmp_path, 'test-secret'), headers=HEADERS) as admin:
        assert admin.get('/api/projects/' + legacy['id']).json()['role'] == 'owner'
    engine.dispose()


def test_write_only_project_token_can_link_visible_task_and_upload_own_run(separated_projects):
    admin, _, application, own, _ = separated_projects
    task = posted(admin, '/api/tasks', {'project_id': own['id'], 'title': 'Queued work'})
    credential = posted(admin, f"/api/projects/{own['id']}/tokens", {'name': 'Write-only', 'permissions': ['runs:write', 'artifacts:write']})
    with TestClient(application, headers={'Authorization': 'Bearer ' + credential['token']}) as token:
        execution = run(token, own['id'], task_id=task['id'])
        uploaded = token.post('/api/artifacts', data={'project_id': own['id'], 'run_id': execution['id']}, files={'file': ('sample.txt', b'synthetic', 'text/plain')})
        assert uploaded.status_code == 200
        assert token.get('/api/projects/' + own['id']).status_code == 403
