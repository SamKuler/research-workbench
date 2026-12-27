from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import stat
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from workbench import db, team
from workbench.app import create_app
from workbench.auth import digest


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    archive_path = tmp_path / 'generic.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('research-workbench/SKILL.md', '# Research Workbench')
        archive.writestr('research-workbench/scripts/workbench.py', 'print("workbench")')
        archive.writestr('research-workbench/.gitignore', '__pycache__/\n')
    monkeypatch.setattr(team, 'SKILL_ARCHIVE_PATH', archive_path, raising=False)
    monkeypatch.setenv('WORKBENCH_ADMIN_PASSWORD', 'admin-password-for-test')
    directory = tmp_path / 'data'
    application = create_app(directory, 'test-secret')
    with TestClient(application, headers={'Authorization': 'Bearer test-secret'}) as admin:
        project = admin.post('/api/projects', json={'name': '研究项目'}).json()
        yield admin, application, project, directory, archive_path


def download(admin, project_id, **fields):
    return admin.post(f'/api/projects/{project_id}/skill-bundle', json={
        'name': 'Project Skill', 'permissions': ['read', 'runs:write'], **fields,
    })


def unpack(response):
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        config = json.loads(archive.read('research-workbench/workbench-config.json'))
    return config


def credential(application, config):
    return TestClient(application, headers={'Authorization': f"Bearer {config['token']}"})


def test_bundle_metadata_contents_and_secret_storage(bundle):
    admin, application, project, directory, archive_path = bundle
    original = archive_path.read_bytes()
    expiry = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    response = download(admin, project['id'], expires_at=expiry, permissions=['read', 'read', 'runs:write'])
    config = unpack(response)
    assert config['url'] == 'http://testserver'
    assert config['project_id'] == project['id']
    assert config['project_name'] == project['name']
    assert config['permissions'] == ['read', 'runs:write']
    assert config['expires_at'] == expiry
    assert response.headers['content-type'] == 'application/zip'
    assert response.headers['cache-control'] == 'private, no-store'
    assert response.headers['pragma'] == 'no-cache'
    assert response.headers['x-workbench-token-id'] == config['token_id']
    assert response.headers['content-disposition'] == (
        f'attachment; filename="research-workbench-{project["id"]}-skill.zip"'
    )
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.read('research-workbench/SKILL.md') == b'# Research Workbench'
        assert archive.read('research-workbench/scripts/workbench.py') == b'print("workbench")'
        assert set(archive.read('research-workbench/.gitignore').decode().splitlines()) >= {
            'workbench-config.json', '.venv/', '__pycache__/',
        }
        info = archive.getinfo('research-workbench/workbench-config.json')
        assert info.create_system == 3
        assert stat.S_IMODE(info.external_attr >> 16) == 0o600
    assert archive_path.read_bytes() == original
    engine = db.open_database(directory)
    try:
        with engine.connect() as conn:
            stored = db.get(conn, db.api_tokens, config['token_id'])
            assert stored['secret_hash'] == digest(config['token'])
        for path in directory.rglob('*'):
            if path.is_file():
                assert config['token'].encode() not in path.read_bytes()
    finally:
        engine.dispose()
    metadata = admin.get(f'/api/projects/{project["id"]}/tokens').json()
    assert len(metadata) == 1 and metadata[0]['id'] == config['token_id']
    assert 'token' not in metadata[0] and 'secret_hash' not in metadata[0]
    assert admin.get(f'/api/projects/{project["id"]}/skill-bundle').status_code in {404, 405}


def test_owner_personal_skill_can_start_a_manually_claimed_task(bundle):
    admin, application, project, _, _ = bundle
    pid = project['id']
    owner_id = admin.get('/api/auth/me').json()['id']
    task = admin.post('/api/tasks', json={'project_id': pid, 'title': 'Trial', 'status': 'queued'}).json()
    assert admin.post(f"/api/tasks/{task['id']}/claim").is_success
    config = unpack(download(admin, pid, personal=True))
    with credential(application, config) as agent:
        run = agent.post('/api/runs', json={'project_id': pid, 'task_id': task['id'], 'name': 'Trial'})
        assert run.status_code == 200, run.text
    tokens = admin.get(f'/api/projects/{pid}/tokens').json()
    assert tokens[0]['member_user_id'] == owner_id


def test_bundle_token_scope_permissions_and_revocation(bundle):
    admin, application, project, _, _ = bundle
    other = admin.post('/api/projects', json={'name': 'Other'}).json()
    config = unpack(download(admin, project['id']))
    with credential(application, config) as client:
        assert client.get(f'/api/projects/{project["id"]}').status_code == 200
        assert client.get(f'/api/projects/{other["id"]}').status_code == 404
        assert client.post('/api/runs', json={'project_id': project['id'], 'name': 'Run'}).status_code == 200
        assert client.post('/api/documents', json={'project_id': project['id'], 'title': 'Doc', 'kind': 'doc'}).status_code == 403
        assert download(client, project['id']).status_code == 403
        assert admin.delete(f'/api/projects/{project["id"]}/tokens/{config["token_id"]}').status_code == 204
        assert client.get('/api/projects').status_code == 401
    readonly = unpack(download(admin, project['id'], permissions=['read']))
    with credential(application, readonly) as client:
        assert client.get(f'/api/projects/{project["id"]}').status_code == 200
        assert client.post('/api/runs', json={'project_id': project['id'], 'name': 'Run'}).status_code == 403


def test_bundle_token_expiration(bundle):
    admin, application, project, directory, _ = bundle
    past = datetime.now(timezone.utc) - timedelta(days=1)
    assert download(admin, project['id'], expires_at=past.isoformat()).status_code == 422
    assert admin.get(f'/api/projects/{project["id"]}/tokens').json() == []
    config = unpack(download(admin, project['id'], expires_at=(past + timedelta(days=2)).isoformat()))
    engine = db.open_database(directory)
    try:
        with engine.begin() as conn:
            db.update(conn, db.api_tokens, config['token_id'], {'expires_at': past.isoformat()})
    finally:
        engine.dispose()
    with credential(application, config) as client:
        assert client.get('/api/projects').status_code == 401


@pytest.mark.parametrize('role', ['owner', 'editor', 'runner', 'viewer'])
def test_bundle_project_owner_and_collaborator_can_download(bundle, role):
    admin, application, project, _, _ = bundle
    other = admin.post('/api/projects', json={'name': 'Other'}).json()
    invitation = admin.post(f'/api/projects/{project["id"]}/invites', json={
        'role': 'editor' if role == 'owner' else role,
    }).json()
    with TestClient(application) as member:
        joined = member.post('/api/auth/accept-invite', json={
            'invite_token': invitation['invite_token'], 'username': 'member',
            'display_name': 'Member', 'password': 'member-password-for-test',
        })
        assert joined.status_code == 200
        if role == 'owner':
            assert admin.patch(f'/api/projects/{project["id"]}/members/{joined.json()["id"]}', json={'role': 'owner'}).status_code == 200
        assert download(member, project['id']).status_code == (200 if role in {'owner', 'editor'} else 403)
        assert download(member, other['id']).status_code == 404
    with TestClient(application) as anonymous:
        assert download(anonymous, project['id']).status_code == 401


def test_missing_bundle_does_not_issue_token(bundle):
    admin, _, project, _, archive_path = bundle
    archive_path.unlink()
    assert download(admin, project['id']).status_code == 503
    assert admin.get(f'/api/projects/{project["id"]}/tokens').json() == []


def test_corrupt_bundle_rolls_back_token(bundle):
    admin, _, project, _, archive_path = bundle
    archive_path.write_bytes(b'corrupt archive')
    assert download(admin, project['id']).status_code == 503
    assert admin.get(f'/api/projects/{project["id"]}/tokens').json() == []


def test_bundle_packaging_failure_rolls_back_token(bundle, monkeypatch):
    admin, application, project, _, _ = bundle

    def fail_packaging(*_):
        raise RuntimeError('packaging failed')

    monkeypatch.setattr(team, 'build_skill_bundle', fail_packaging)
    with TestClient(application, headers={'Authorization': 'Bearer test-secret'}, raise_server_exceptions=False) as client:
        assert download(client, project['id']).status_code == 500
    assert admin.get(f'/api/projects/{project["id"]}/tokens').json() == []
