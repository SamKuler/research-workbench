import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect

from workbench import db
from workbench.app import create_app
from test_workbench import client, collaboration, posted, project, run, invite, acceptance


def experiment(client, pid, **fields):
    return posted(client, '/api/experiments', {'project_id': pid, 'title': 'Synthetic experiment', **fields})


def hierarchy(client, pid):
    root = experiment(client, pid)
    return root, experiment(client, pid, title='Synthetic condition', parent_id=root['id'])


def test_experiment_hierarchy_versions_and_same_project_links(client):
    pid = project(client)['id']
    root, child = hierarchy(client, pid)
    assert root['summary']['percent'] is None
    assert child['summary']['target_runs'] == 1
    path = '/api/experiments/' + child['id']
    assert client.post('/api/experiments', json={'project_id': pid, 'title': 'Too deep', 'parent_id': child['id']}).status_code == 422
    foreign = project(client)['id']
    assert client.post('/api/experiments', json={'project_id': foreign, 'title': 'Wrong project', 'parent_id': root['id']}).status_code == 404
    task = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Synthetic work'})
    milestone = posted(client, '/api/milestones', {'project_id': pid, 'title': 'Synthetic phase'})
    saved = client.patch(path, json={'version': 1, 'title': 'Edited', 'task_id': task['id'], 'milestone_id': milestone['id'],
                                      'budget_usd': 10, 'budget_cny': 20, 'target_runs': 3, 'config': {'seed': 42},
                                      'due_at': '2026-12-12T12:00:00+08:00'}).json()
    assert saved['version'] == 2 and saved['target_runs'] == 3
    assert saved['due_at'] == '2026-12-12T04:00:00Z'
    assert client.patch(path, json={'version': 1, 'title': 'Stale'}).status_code == 409
    assert client.patch(path, json={'version': 2, 'parent_id': root['id']}).status_code == 422
    assert client.patch(path, json={'version': 2, 'target_runs': 0}).status_code == 422
    assert client.patch(path, json={'version': 2, 'title': None}).status_code == 422
    bad = posted(client, '/api/tasks', {'project_id': foreign, 'title': 'Foreign work'})
    assert client.patch(path, json={'version': 2, 'task_id': bad['id']}).status_code == 404
    listing = client.get('/api/experiments', params={'project_id': pid}).json()
    assert {row['id'] for row in listing} == {root['id'], child['id']}
    assert client.get('/api/experiments/' + root['id']).json()['children'][0]['id'] == child['id']


def test_run_binding_retries_filters_and_existing_result_references(client):
    pid = project(client)['id']
    root, child = hierarchy(client, pid)
    task = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Work'})
    client.patch('/api/experiments/' + child['id'], json={'version': 1, 'task_id': task['id']})
    linked = run(client, pid, experiment_id=child['id'])
    assert linked['task_id'] == task['id']
    assert linked['experiment_id'] == child['id']
    retry = run(client, pid, parent_run_id=linked['id'])
    assert retry['experiment_id'] == child['id'] and retry['parent_run_id'] == linked['id']
    legacy = run(client, pid)
    client.patch('/api/runs/' + legacy['id'], json={'status': 'completed', 'cost_usd': 1})
    before = client.get('/api/results/' + legacy['result_id']).json()
    assigned = client.put('/api/runs/' + legacy['id'] + '/experiment', json={'experiment_id': child['id']})
    assert assigned.status_code == 200
    assert assigned.json()['task_id'] is None
    assert client.get('/api/results/' + legacy['result_id']).json() == before
    for eid in (root['id'], child['id']):
        rows = client.get('/api/runs', params={'project_id': pid, 'experiment_id': eid}).json()
        assert {row['id'] for row in rows} == {linked['id'], retry['id'], legacy['id']}
        results = client.get('/api/results', params={'project_id': pid, 'experiment_id': eid}).json()
        assert {row['run_id'] for row in results} == {linked['id'], retry['id'], legacy['id']}
    assert client.get('/api/runs', params={'experiment_id': child['id'], 'unassigned': True}).status_code == 422
    assert client.post('/api/runs', json={'project_id': pid, 'name': 'Root run', 'experiment_id': root['id']}).status_code == 422
    foreign = project(client)['id']
    assert client.post('/api/runs', json={'project_id': foreign, 'name': 'Foreign run', 'experiment_id': child['id']}).status_code == 404
    assert client.get('/api/results', params={'project_id': foreign, 'experiment_id': child['id']}).status_code == 404
    client.put('/api/runs/' + legacy['id'] + '/experiment', json={'experiment_id': None})
    assert [row['id'] for row in client.get('/api/runs', params={'project_id': pid, 'unassigned': True}).json()] == [legacy['id']]
    assert client.get('/api/results/' + legacy['result_id']).json() == before


def test_experiment_progress_and_original_currency_costs(client):
    pid = project(client)['id']
    root, child = hierarchy(client, pid)
    other = experiment(client, pid, parent_id=root['id'], target_runs=2)
    for cost in (1, 2):
        item = run(client, pid, experiment_id=child['id'])
        client.patch('/api/runs/' + item['id'], json={'status': 'completed', 'cost_usd': cost})
    failed = run(client, pid, experiment_id=other['id'])
    client.patch('/api/runs/' + failed['id'], json={'status': 'failed', 'cost_usd': 3, 'cost_cny': 20})
    missing = run(client, pid, experiment_id=other['id'])
    summary = client.get('/api/experiments/' + root['id']).json()['summary']
    assert summary['runs_total'] == 4 and summary['completed'] == 2 and summary['failed'] == 1
    assert summary['running'] == 1 and summary['unreported_runs'] == 1
    assert summary['achieved_runs'] == 1 and summary['target_runs'] == 3 and summary['percent'] == 33.3
    assert summary['cost_usd'] == 6 and summary['cost_cny'] == 20
    assert summary['total_cost_usd'] is None and summary['unconverted_runs'] == 1
    client.patch('/api/runs/' + failed['id'], json={'cny_usd_rate': .14})
    summary = client.get('/api/experiments/' + root['id']).json()['summary']
    assert summary['total_cost_usd'] == pytest.approx(8.8)
    assert client.delete('/api/experiments/' + other['id'], params={'version': 1}).status_code == 204
    summary = client.get('/api/experiments/' + root['id']).json()['summary']
    assert summary['runs_total'] == 4 and summary['cost_usd'] == 6 and summary['target_runs'] == 1
    assert client.get('/api/runs/' + missing['id']).status_code == 200


def test_experiment_trash_restore_purge_preserves_runs(client):
    pid = project(client)['id']
    root, child = hierarchy(client, pid)
    item = run(client, pid, experiment_id=child['id'])
    root_path = '/api/experiments/' + root['id']
    child_path = '/api/experiments/' + child['id']
    def grouped(**filters):
        response = client.get('/api/results', params={
            'project_id': pid, 'group_by_experiment': True, 'run_id': item['id'], **filters,
        })
        assert response.status_code == 200
        return response.json()[0]

    assert client.delete(root_path, params={'version': 1}).status_code == 409
    assert client.delete(child_path, params={'version': 2}).status_code == 409
    assert client.delete(child_path, params={'version': 1}).status_code == 204
    trashed = grouped(experiment_id=root['id'])
    assert trashed['parent_id'] == root['id'] and trashed['parent_title'] == root['title']
    assert trashed['experiment_id'] == child['id'] and trashed['experiment_title'] is None
    assert client.post('/api/runs', json={'project_id': pid, 'name': 'Deleted condition', 'experiment_id': child['id']}).status_code == 404
    assert client.delete(root_path, params={'version': 1}).status_code == 204
    assert grouped()['parent_id'] == root['id'] and grouped()['parent_title'] is None
    entries = {row['id']: row for row in client.get('/api/trash', params={'project_id': pid}).json()}
    root_stamp, child_stamp = entries[root['id']]['deleted_at'], entries[child['id']]['deleted_at']
    root_trash = '/api/trash/experiment/' + root['id']
    child_trash = '/api/trash/experiment/' + child['id']
    assert client.post(child_trash + '/restore', json={'deleted_at': child_stamp}).status_code == 409
    assert client.delete(root_trash, params={'deleted_at': root_stamp}).status_code == 409
    assert client.post(root_trash + '/restore', json={'deleted_at': root_stamp}).status_code == 204
    assert client.post(child_trash + '/restore', json={'deleted_at': child_stamp}).status_code == 204
    restored = client.get(child_path).json()
    assert restored['version'] == 3
    assert grouped()['experiment_title'] == child['title']
    assert client.delete(child_path, params={'version': 3}).status_code == 204
    entry = next(row for row in client.get('/api/trash', params={'project_id': pid}).json() if row['id'] == child['id'])
    assert client.delete(child_trash, params={'deleted_at': entry['deleted_at']}).status_code == 204
    persisted = client.get('/api/runs/' + item['id']).json()
    assert persisted['experiment_id'] is None and persisted['result_id'] == item['result_id']
    purged = grouped()
    assert purged['experiment_id'] is None and purged['parent_id'] is None
    assert client.get('/api/results/' + item['result_id']).status_code == 200


def test_task_and_milestone_purge_clear_experiment_links(client):
    pid = project(client)['id']
    task = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Work'})
    milestone = posted(client, '/api/milestones', {'project_id': pid, 'title': 'Phase'})
    item = experiment(client, pid, task_id=task['id'], milestone_id=milestone['id'])
    for kind, resource, endpoint in [('task', task, 'tasks'), ('milestone', milestone, 'milestones')]:
        assert client.delete('/api/' + endpoint + '/' + resource['id'], params={'version': resource['version']}).status_code == 204
        entry = next(row for row in client.get('/api/trash', params={'project_id': pid}).json() if row['id'] == resource['id'])
        assert client.delete('/api/trash/' + kind + '/' + resource['id'], params={'deleted_at': entry['deleted_at']}).status_code == 204
    saved = client.get('/api/experiments/' + item['id']).json()
    assert saved['task_id'] is None and saved['milestone_id'] is None and saved['version'] == 3


def test_experiment_runner_and_token_permissions(collaboration):
    admin, application = collaboration
    pid = project(admin)['id']
    root, child = hierarchy(admin, pid)
    original = run(admin, pid)
    invitation = invite(admin, pid, 'runner')
    with TestClient(application) as runner:
        posted(runner, '/api/auth/accept-invite', acceptance(invitation, 'condition-runner'))
        assert runner.post('/api/experiments', json={'project_id': pid, 'title': 'Denied'}).status_code == 403
        own = run(runner, pid, experiment_id=child['id'])
        assert runner.put('/api/runs/' + own['id'] + '/experiment', json={'experiment_id': None}).status_code == 200
        assert runner.put('/api/runs/' + original['id'] + '/experiment', json={'experiment_id': child['id']}).status_code == 403
    token = posted(admin, f'/api/projects/{pid}/tokens', {'name': 'Synthetic agent', 'permissions': ['read', 'runs:write', 'tasks:write']})
    with TestClient(application, headers={'Authorization': 'Bearer ' + token['token']}) as agent:
        new = experiment(agent, pid, parent_id=root['id'])
        own = run(agent, pid, experiment_id=new['id'])
        assert agent.put('/api/runs/' + original['id'] + '/experiment', json={'experiment_id': new['id']}).status_code == 403
        assert agent.put('/api/runs/' + own['id'] + '/experiment', json={'experiment_id': child['id']}).status_code == 200
        foreign = project(admin)['id']
        assert agent.get('/api/experiments', params={'project_id': foreign}).status_code == 404
        assert agent.post('/api/experiments', json={'project_id': foreign, 'title': 'Denied'}).status_code == 404


def test_existing_database_migrates_experiment_membership(tmp_path):
    with TestClient(create_app(tmp_path, 'migration-key'), headers={'Authorization': 'Bearer migration-key'}) as client:
        pid = project(client)['id']
        legacy = run(client, pid)
    with sqlite3.connect(tmp_path / 'workbench.sqlite3') as conn:
        schema = conn.execute("SELECT sql FROM sqlite_master WHERE name='runs'").fetchone()[0]
        columns = [column[1] for column in conn.execute('PRAGMA table_info(runs)') if column[1] != 'experiment_id']
        schema = '\n'.join(line for line in schema.splitlines() if 'experiment_id' not in line)
        conn.execute(schema.replace('CREATE TABLE runs', 'CREATE TABLE legacy_runs'))
        names = ','.join('"' + name + '"' for name in columns)
        conn.execute(f'INSERT INTO legacy_runs ({names}) SELECT {names} FROM runs')
        conn.execute('DROP TABLE runs')
        conn.execute('ALTER TABLE legacy_runs RENAME TO runs')
        conn.execute('DROP TABLE experiments')
    with TestClient(create_app(tmp_path, 'migration-key'), headers={'Authorization': 'Bearer migration-key'}) as client:
        root, child = hierarchy(client, pid)
        saved = client.put('/api/runs/' + legacy['id'] + '/experiment', json={'experiment_id': child['id']})
        assert saved.status_code == 200 and saved.json()['experiment_id'] == child['id']
        assert saved.json()['result_id'] == legacy['result_id']
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        assert 'experiment_id' in {column['name'] for column in inspect(conn).get_columns('runs')}
        assert conn.exec_driver_sql('PRAGMA foreign_key_check').fetchall() == []
    engine.dispose()


def test_task_referenced_by_experiment_cannot_move_projects(client):
    pid, foreign = project(client)['id'], project(client)['id']
    task = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Work'})
    row = experiment(client, pid, task_id=task['id'])
    path = '/api/tasks/' + task['id']
    assert client.patch(path, json={'version': task['version'], 'project_id': foreign}).status_code == 409
    client.delete('/api/experiments/' + row['id'], params={'version': 1})
    assert client.patch(path, json={'version': task['version'], 'project_id': foreign}).status_code == 409


def test_experiment_estimates_follow_project_pricing_without_double_counting(client):
    pid = project(client)['id']
    root, child = hierarchy(client, pid)
    item = run(client, pid, experiment_id=child['id'])
    heartbeat = '/api/runs/' + item['id'] + '/heartbeat'
    assert client.post(heartbeat, json={'usage_breakdown': [
        {'component': 'training', 'resource': 'synthetic-gpu', 'metrics': {'gpu_hour': 2}},
    ]}).status_code == 200
    assert client.get('/api/experiments/' + root['id']).json()['summary']['unreported_runs'] == 1
    assert client.put(f'/api/projects/{pid}/pricing', json={'items': [
        {'resource': 'synthetic-gpu', 'rates': [{'metric': 'gpu_hour', 'unit_size': 1, 'usd_per_unit': 2}]},
    ]}).status_code == 200
    estimated = client.get('/api/experiments/' + root['id']).json()['summary']
    assert estimated['estimated_cost_usd'] == 4 and estimated['cost_usd'] == 0
    assert estimated['total_cost_usd'] == 4 and estimated['unreported_runs'] == 0
    assert client.post(heartbeat, json={'cost_usd': 3}).status_code == 200
    reported = client.get('/api/experiments/' + root['id']).json()['summary']
    assert reported['cost_usd'] == 3 and reported['estimated_cost_usd'] == 0 and reported['total_cost_usd'] == 3


def test_experiment_result_filter_preserves_latest_revisions_and_pagination(client):
    pid = project(client)['id']
    root, child = hierarchy(client, pid)
    item = run(client, pid, experiment_id=child['id'])
    unrelated = run(client, pid)
    payload = {'key': 'measurements', 'kind': 'metrics', 'title': 'Measurements', 'payload': {'values': {'score': .5}}, 'expected_revision': 0}
    result = posted(client, f'/api/runs/{item["id"]}/results', payload)
    payload.update(payload={'values': {'score': .75}}, expected_revision=result['revision'])
    updated = posted(client, f'/api/runs/{item["id"]}/results', payload)
    query = {'project_id': pid, 'experiment_id': root['id'], 'kind': 'metrics', 'include_payload': True, 'limit': 1}
    first = client.get('/api/results', params=query).json()
    assert len(first) == 1 and first[0]['revision'] == updated['revision'] and first[0]['payload']['values']['score'] == .75
    assert client.get('/api/results', params={**query, 'offset': 1}).json() == []
    assert client.get('/api/runs', params={'project_id': pid, 'experiment_id': root['id'], 'limit': 1, 'offset': 1}).json() == []
    assert client.get('/api/runs/' + unrelated['id']).json()['experiment_id'] is None


def test_grouped_results_keep_conditions_together_and_filter_before_pagination(client):
    pid = project(client)['id']
    root, first = hierarchy(client, pid)
    second = experiment(client, pid, title='Other', parent_id=root['id'])
    standalone = run(client, pid)
    archived = run(client, pid, config={'kind': 'meeting_archive'})

    def measurement(item, key):
        return posted(client, f"/api/runs/{item['id']}/results", {
            'key': key, 'title': key, 'kind': 'metrics', 'payload': {'values': {'score': 0}},
        })

    a = run(client, pid, experiment_id=first['id'])
    b = run(client, pid, experiment_id=second['id'])
    measurement(a, 'before')
    measurement(b, 'middle')
    measurement(a, 'after')
    measurement(archived, 'history')
    measurement(standalone, 'unassigned')
    posted(client, f"/api/runs/{b['id']}/records", {'records': [{'sample_id': 'zero', 'native_score': 0}]})
    query = {'project_id': pid, 'group_by_experiment': True, 'hide_empty_summaries': True}
    first_page = client.get('/api/results', params={**query, 'limit': 2}).json()
    assert [r['key'] for r in first_page] == ['after', 'before']
    assert all(r['parent_id'] == root['id'] and r['experiment_id'] == first['id'] for r in first_page)
    rest = client.get('/api/results', params={**query, 'offset': 2}).json()
    assert [r['key'] for r in rest] == ['summary', 'middle', 'unassigned', 'history']
    assert rest[0]['counts']['records'] == 1 and rest[0]['experiment_title'] == second['title']
    assert not rest[2]['is_archive'] and rest[3]['is_archive']
    original = client.get('/api/results', params={'project_id': pid}).json()
    assert len(original) == 9 and 'experiment_title' not in original[0]
    assert client.get('/api/results/' + archived['result_id']).status_code == 200
    assert client.put('/api/pins/result/' + rest[1]['id'], json={'pinned': True}).status_code == 200
    pinned = client.get('/api/results', params={**query, 'pinned_first': True, 'limit': 2}).json()
    assert [r['key'] for r in pinned] == ['middle', 'summary']
    for row in (rest[2], rest[3]):
        assert client.put('/api/pins/result/' + row['id'], json={'pinned': True}).status_code == 200
        ordered = client.get('/api/results', params={**query, 'pinned_first': True}).json()
        assert ordered[0]['id'] == row['id']
        assert [r['key'] for r in ordered if r['parent_id']] == ['middle', 'summary', 'after', 'before']
    assert [r['key'] for r in ordered[:2]] == ['history', 'unassigned']


def test_experiment_and_linked_instructions_save_together_and_check_both_versions(client):
    pid = project(client)['id']
    root = experiment(client, pid, task_edit={'title': 'Shared task', 'agent_instructions': 'Initial'})
    task = root['task']
    assert task['agent_instructions'] == 'Initial'
    child = experiment(client, pid, title='Child', parent_id=root['id'], task_id=task['id'])
    assert child['parent'] == {'id': root['id'], 'title': root['title']}
    url = '/api/experiments/' + child['id']
    task_url = '/api/tasks/' + task['id']
    current = client.get(task_url).json()
    change = {'version': child['version'], 'description': 'Changed', 'task_id': task['id'],
              'task_edit': {'version': current['version'], 'agent_instructions': 'Updated'}}
    saved = client.patch(url, json=change)
    assert saved.status_code == 200
    assert saved.json()['task']['agent_instructions'] == 'Updated'
    assert client.get('/api/experiments/' + root['id']).json()['task']['agent_instructions'] == 'Updated'
    task_after = client.get(task_url).json()
    assert task_after['version'] == current['version'] + 1
    stale = {**change, 'version': saved.json()['version'], 'description': 'Would overwrite'}
    assert client.patch(url, json=stale).status_code == 409
    assert client.get(url).json()['description'] == 'Changed'
    edit = {'version': task_after['version'], 'agent_instructions': ''}
    assert client.patch(url, json={**change, 'task_edit': edit}).status_code == 409
    assert client.get(task_url).json()['agent_instructions'] == 'Updated'
    assert client.patch(url, json={**stale, 'task_edit': edit}).json()['task']['agent_instructions'] == ''


def test_experiment_task_edits_stay_in_project_and_require_explicit_link(client):
    pid = project(client)['id']
    row = experiment(client, pid)
    foreign = posted(client, '/api/tasks', {'project_id': project(client)['id'], 'title': 'Foreign'})
    url = '/api/experiments/' + row['id']
    body = {'version': 1, 'task_edit': {'version': 1, 'agent_instructions': 'Private'}}
    assert client.patch(url, json=body).status_code == 422
    assert client.patch(url, json={**body, 'task_id': foreign['id']}).status_code == 404
    assert client.get('/api/tasks/' + foreign['id']).json()['agent_instructions'] == ''
    assert client.get(url).json()['task_id'] is None
    create = {'version': 1, 'task_edit': {'title': 'New linked task'}}
    result = client.patch(url, json=create)
    assert result.status_code == 200
    assert result.json()['task']['title'] == 'New linked task'
    assert client.patch(url, json=create).status_code == 409
    assert len(client.get('/api/tasks', params={'project_id': pid}).json()) == 1


def test_experiment_reads_live_task_instructions_only_from_its_own_project(client):
    pid = project(client)['id']
    task = posted(client, '/api/tasks', {'project_id': pid, 'title': 'Agent', 'agent_instructions': 'First'})
    row = experiment(client, pid, task_id=task['id'])
    path = '/api/experiments/' + row['id']
    assert client.get(path).json()['task']['agent_instructions'] == 'First'
    task_url = '/api/tasks/' + task['id']
    updated = client.patch(task_url, json={'version': task['version'], 'agent_instructions': 'New'}).json()
    assert client.get(path).json()['task']['agent_instructions'] == 'New'
    assert client.delete(task_url, params={'version': updated['version']}).status_code == 204
    assert client.get(path).json()['task'] is None
