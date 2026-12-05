from datetime import datetime

from fastapi.testclient import TestClient

from workbench import planning
from test_workbench import current_task_version, client, posted, project, run, invite, acceptance


def milestone(client, pid, **fields):
    return posted(client, '/api/milestones', {'project_id': pid, 'title': 'Synthetic milestone', **fields})


def task(client, pid, mid, **fields):
    return posted(client, '/api/tasks', {'project_id': pid, 'milestone_id': mid, 'title': 'Synthetic task', **fields})


def test_milestone_dates_versions_and_derived_progress(client, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert str(tz) == 'Asia/Shanghai'
            return cls(2026, 12, 4, 0, 30, tzinfo=tz)
    monkeypatch.setattr(planning, 'datetime', Clock)
    pid = project(client)['id']
    row = milestone(client, pid, start_date='2026-12-01', due_date='2026-12-03', deliverable='Synthetic report')
    assert row['progress'] == {'total': 0, 'done': 0, 'running': 0, 'failed': 0, 'percent': None}
    assert row['status'] == 'todo' and row['overdue'] is True
    assert client.post('/api/milestones', json={'project_id': pid, 'title': 'Bad interval', 'start_date': '2026-12-05', 'due_date': '2026-12-04'}).status_code == 422
    path = '/api/milestones/' + row['id']
    assert client.patch(path, json={'version': 1, 'start_date': '2026-12-05'}).status_code == 422
    assert client.patch(path, json={'version': 1, 'status': 'done'}).status_code == 422
    saved = client.patch(path, json={'version': 1, 'due_date': '2026-12-04'}).json()
    assert saved['version'] == 2 and saved['overdue'] is False
    assert client.patch(path, json={'version': 1, 'title': 'Stale write'}).status_code == 409
    assert client.delete(path, params={'version': 1}).status_code == 409
    cleared = client.patch(path, json={'version': 2, 'start_date': None}).json()
    assert cleared['start_date'] is None and cleared['due_date'] == '2026-12-04'
    assert client.patch(path, json={'version': 3, 'start_date': None}).json()['version'] == 3
    item = task(client, pid, row['id'], status='failed')
    assert client.get(path).json()['status'] == 'running'
    assert client.get(path).json()['progress']['failed'] == 1
    assert client.patch('/api/tasks/' + item['id'], json={"version": current_task_version(client, item['id']), 'status': 'done'}).status_code == 200
    complete = client.get(path).json()
    assert complete['status'] == 'done' and complete['progress']['percent'] == 100
    assert client.patch(path, json={'version': 3, 'due_date': '2026-12-03'}).json()['overdue'] is False


def test_milestone_links_tasks_runs_and_only_latest_result_revisions(client):
    pid = project(client)['id']
    row = milestone(client, pid)
    completed = task(client, pid, row['id'])
    queued = task(client, pid, row['id'], status='queued')
    execution = run(client, pid, task_id=completed['id'])
    first = posted(client, f'/api/runs/{execution["id"]}/results', {
        'key': 'measurement', 'title': 'Synthetic measurement', 'kind': 'metrics',
        'payload': {'values': {'score': 0}}, 'expected_revision': 0,
    })
    posted(client, f'/api/runs/{execution["id"]}/results', {
        'key': 'measurement', 'title': 'Synthetic measurement', 'kind': 'metrics',
        'payload': {'values': {'score': 0.5}}, 'expected_revision': first['revision'],
    })
    assert client.patch('/api/runs/' + execution['id'], json={'status': 'completed', 'cost_usd': 2, 'cost_cny': 10}).status_code == 200
    foreign = milestone(client, pid, title='Another phase')
    unrelated = task(client, pid, foreign['id'])
    run(client, pid, task_id=unrelated['id'])
    path = '/api/milestones/' + row['id']
    detail = client.get(path).json()
    assert detail['progress'] == {'total': 2, 'done': 1, 'running': 1, 'failed': 0, 'percent': 50}
    assert detail['status'] == 'running'
    assert {item['id'] for item in detail['tasks']} == {completed['id'], queued['id']}
    linked = next(item for item in detail['tasks'] if item['id'] == completed['id'])['runs']
    assert len(linked) == 1 and linked[0]['id'] == execution['id']
    assert linked[0]['cost_usd'] == 2 and linked[0]['cost_cny'] == 10 and linked[0]['cost_reported'] is True
    latest = client.get('/api/results/' + first['id']).json()
    outputs = linked[0]['results']
    assert len(outputs) == len({output['id'] for output in outputs}) == 2
    assert next(output for output in outputs if output['id'] == first['id'])['revision'] == latest['revision']
    assert client.delete('/api/tasks/' + queued['id'], params={"version": current_task_version(client, queued['id'])}).status_code == 204
    listed = next(m for m in client.get('/api/milestones', params={'project_id': pid}).json() if m['id'] == row['id'])
    assert listed['progress']['total'] == 1 and listed['status'] == 'done'
    assert [t['id'] for t in client.get(path).json()['tasks']] == [completed['id']]


def test_milestone_associations_respect_project_and_trash_boundaries(client):
    first, second = project(client)['id'], project(client, 'Second project')['id']
    row = milestone(client, first)
    item = task(client, first, row['id'])
    assert client.post('/api/tasks', json={'project_id': second, 'title': 'Cross project', 'milestone_id': row['id']}).status_code == 404
    assert client.patch('/api/tasks/' + item['id'], json={"version": current_task_version(client, item['id']), 'project_id': second}).status_code == 404
    moved = client.patch('/api/tasks/' + item['id'], json={"version": current_task_version(client, item['id']), 'project_id': second, 'milestone_id': None}).json()
    assert moved['project_id'] == second and moved['milestone_id'] is None
    assert client.delete('/api/milestones/' + row['id'], params={'version': row['version']}).status_code == 204
    assert client.post('/api/tasks', json={'project_id': first, 'title': 'Deleted milestone', 'milestone_id': row['id']}).status_code == 404
    assert client.patch('/api/tasks/' + item['id'], json={"version": current_task_version(client, item['id']), 'project_id': first, 'milestone_id': row['id']}).status_code == 404
    assert client.get('/api/tasks', params={'project_id': second}).json()[0]['id'] == item['id']


def test_milestone_trash_keeps_work_running_and_purge_detaches_tasks(client):
    pid = project(client)['id']
    row = milestone(client, pid)
    item = task(client, pid, row['id'])
    execution = run(client, pid, task_id=item['id'])
    path = '/api/milestones/' + row['id']
    assert client.delete(path, params={'version': 1}).status_code == 204
    assert client.get(path).status_code == 404
    assert client.get('/api/milestones', params={'project_id': pid}).json() == []
    assert client.patch('/api/tasks/' + item['id'], json={"version": current_task_version(client, item['id']), 'title': 'Continued work'}).status_code == 200
    assert client.patch('/api/runs/' + execution['id'], json={'status': 'completed'}).status_code == 200
    trash = client.get('/api/trash', params={'project_id': pid}).json()[0]
    assert trash['kind'] == 'milestone'
    assert client.post('/api/trash/milestone/' + row['id'] + '/restore', json={'deleted_at': trash['deleted_at']}).status_code == 204
    restored = client.get(path).json()
    assert restored['version'] == 3 and restored['status'] == 'done' and restored['tasks'][0]['id'] == item['id']
    assert client.delete(path, params={'version': 3}).status_code == 204
    assert client.delete('/api/tasks/' + item['id'], params={"version": current_task_version(client, item['id'])}).status_code == 204
    trash = next(r for r in client.get('/api/trash', params={'project_id': pid}).json() if r['kind'] == 'milestone')
    assert client.delete('/api/trash/milestone/' + row['id'], params={'deleted_at': trash['deleted_at']}).status_code == 204
    task_trash = client.get('/api/trash', params={'project_id': pid}).json()[0]
    assert client.post('/api/trash/task/' + item['id'] + '/restore', json={'deleted_at': task_trash['deleted_at']}).status_code == 204
    assert client.get('/api/tasks', params={'project_id': pid}).json()[0]['milestone_id'] is None
    assert client.get('/api/runs/' + execution['id']).json()['task_id'] == item['id']


def test_milestone_permissions_follow_membership_and_token_scope(client):
    shared = project(client)['id']
    with TestClient(client.app) as owner:
        posted(owner, '/api/auth/accept-invite', acceptance(invite(client, shared, 'viewer'), 'phase-owner'))
        private = project(owner, 'Private roadmap')['id']
        row = milestone(owner, private)
        path = '/api/milestones/' + row['id']
        assert client.get('/api/milestones', params={'project_id': private}).status_code == 404
        assert client.get(path).status_code == 404
        assert client.patch(path, json={'version': 1, 'title': 'Denied'}).status_code == 404
        assert client.delete(path, params={'version': 1}).status_code == 404
        posted(client, '/api/auth/accept-invite', {'invite_token': invite(owner, private, 'viewer')['invite_token']})
        assert client.get(path).status_code == 200
        assert client.post('/api/milestones', json={'project_id': private, 'title': 'Denied'}).status_code == 403
        assert client.patch(path, json={'version': 1, 'title': 'Denied'}).status_code == 403
        uid = client.get('/api/auth/me').json()['id']
        assert owner.patch(f'/api/projects/{private}/members/{uid}', json={'role': 'editor'}).status_code == 200
        assert client.patch(path, json={'version': 1, 'title': 'Collaborative phase'}).status_code == 200
        assert client.delete(path, params={'version': 2}).status_code == 204
        trash = client.get('/api/trash', params={'project_id': private}).json()[0]
        assert client.delete('/api/trash/milestone/' + row['id'], params={'deleted_at': trash['deleted_at']}).status_code == 403
        assert client.post('/api/trash/milestone/' + row['id'] + '/restore', json={'deleted_at': trash['deleted_at']}).status_code == 204
    token = posted(client, f'/api/projects/{shared}/tokens', {'name': 'Read-only planning', 'permissions': ['read']})
    headers = {'Authorization': 'Bearer ' + token['token']}
    assert client.get('/api/milestones', params={'project_id': shared}, headers=headers).status_code == 200
    assert client.get('/api/milestones', params={'project_id': private}, headers=headers).status_code == 404
    assert client.post('/api/milestones', json={'project_id': shared, 'title': 'Denied'}, headers=headers).status_code == 403
