import pytest
from fastapi.testclient import TestClient
from test_workbench import client, posted, project, run


def task_version(client, task):
    return client.get('/api/tasks/' + task['id']).json()['version']


def task(client, pid):
    return posted(client, '/api/tasks', {'project_id': pid, 'title': 'Synthetic task'})


def test_delete_task_retains_completed_runs_and_results(client):
    pid = project(client)['id']
    item = task(client, pid)
    first = run(client, pid, task_id=item['id'])
    assert client.patch('/api/runs/' + first['id'], json={'status': 'completed', 'cost_usd': 1.25, 'cost_cny': 9}).status_code == 200
    second = run(client, pid, parent_run_id=first['id'])
    assert client.patch('/api/runs/' + second['id'], json={'status': 'failed', 'cost_usd': 0.75}).status_code == 200
    before_runs = client.get('/api/runs', params={'project_id': pid}).json()
    before_results = client.get('/api/results', params={'project_id': pid}).json()
    assert client.delete('/api/tasks/' + item['id'], params={'version': task_version(client, item)}).status_code == 204
    assert client.get('/api/tasks', params={'project_id': pid}).json() == []
    after_runs = client.get('/api/runs', params={'project_id': pid}).json()
    assert after_runs == before_runs
    row = client.get('/api/trash', params={'project_id': pid}).json()[0]
    assert client.delete('/api/trash/task/' + item['id'], params={'deleted_at': row['deleted_at']}).status_code == 204
    assert client.get('/api/runs', params={'project_id': pid}).json() == [{**r, 'task_id': None} for r in before_runs]
    assert client.get('/api/results', params={'project_id': pid}).json() == before_results
    assert client.delete('/api/tasks/' + item['id'], params={'version': 1}).status_code == 404


def test_active_run_blocks_delete_then_cancellation_allows_it(client):
    pid = project(client)['id']
    item = task(client, pid)
    active = run(client, pid, task_id=item['id'])
    assert client.delete('/api/tasks/' + item['id'], params={'version': task_version(client, item)}).status_code == 409
    assert client.get('/api/tasks', params={'project_id': pid}).json()[0]['id'] == item['id']
    assert client.get('/api/runs/' + active['id']).json()['task_id'] == item['id']
    assert client.patch('/api/runs/' + active['id'], json={'status': 'cancelled'}).status_code == 200
    assert client.delete('/api/tasks/' + item['id'], params={'version': task_version(client, item)}).status_code == 204


@pytest.mark.parametrize(('role', 'expected'), [('owner', 204), ('editor', 204), ('runner', 403), ('viewer', 403)])
def test_member_delete_permissions(client, role, expected):
    pid = project(client)['id']
    item = task(client, pid)
    invitation = posted(client, f'/api/projects/{pid}/invites', {'role': 'editor' if role == 'owner' else role})
    with TestClient(client.app) as member:
        posted(member, '/api/auth/accept-invite', {'invite_token': invitation['invite_token'], 'username': 'synthetic-member', 'password': 'synthetic-password', 'display_name': 'Synthetic'})
        if role == 'owner':
            own = posted(member, '/api/projects', {'name': 'Owned project'})
            item = task(member, own['id'])
        assert member.delete('/api/tasks/' + item['id'], params={'version': item['version']}).status_code == expected


def test_token_delete_scope_and_project_boundary(client):
    pid = project(client)['id']
    other = project(client, 'Other')['id']
    item = task(client, pid)
    foreign = task(client, other)
    for permissions, expected in [(['read'], 403), (['runs:write'], 403), (['tasks:write'], 204)]:
        token = posted(client, f'/api/projects/{pid}/tokens', {'name': 'Synthetic', 'permissions': permissions})
        headers = {'Authorization': 'Bearer ' + token['token']}
        assert client.delete('/api/tasks/' + foreign['id'], headers=headers, params={'version': foreign['version']}).status_code == 404
        assert client.delete('/api/tasks/' + item['id'], headers=headers, params={'version': item['version']}).status_code == expected
