import json

import httpx
import pytest

from research_workbench import Client, WorkbenchError


def test_experiment_crud_versions_and_nullable_fields():
    calls = []

    def respond(request):
        calls.append((request.method, request.url.path, dict(request.url.params),
                      json.loads(request.content) if request.content else None))
        return httpx.Response(204) if request.method == 'DELETE' else httpx.Response(
            200, json={'id': 'child', 'version': 3})

    with Client('http://test', 'secret', transport=httpx.MockTransport(respond)) as client:
        client.create_experiment('project', 'A', parent_id='root', target_runs=3,
                                 config={'seed': 1}, task_id='task', budget_cny=12)
        client.list_experiments('project')
        client.update_experiment('child', version=2, budget_cny=None, description='Revised')
        client.update_experiment('child', title='B')
        client.delete_experiment('child', version=3)
    assert calls[0] == ('POST', '/api/experiments', {}, {
        'project_id': 'project', 'title': 'A', 'parent_id': 'root',
        'description': '', 'config': {'seed': 1}, 'task_id': 'task', 'milestone_id': None,
        'budget_usd': None, 'budget_cny': 12, 'target_runs': 3, 'due_at': None,
    })
    assert calls[1] == ('GET', '/api/experiments', {'project_id': 'project'}, None)
    assert calls[2] == ('PATCH', '/api/experiments/child', {},
                        {'version': 2, 'budget_cny': None, 'description': 'Revised'})
    assert calls[3:5] == [('GET', '/api/experiments/child', {}, None),
                         ('PATCH', '/api/experiments/child', {}, {'version': 3, 'title': 'B'})]
    assert calls[5] == ('DELETE', '/api/experiments/child', {'version': '3'}, None)


def test_run_experiment_omission_inheritance_and_explicit_clear():
    creations = []

    def respond(request):
        if request.method == 'POST':
            creations.append(json.loads(request.content))
        return httpx.Response(200, json={'id': 'run'})

    with Client('http://test', 'secret', transport=httpx.MockTransport(respond)) as client:
        with client.run('project', 'Legacy', 1, {'seed': 0}, 'task'):
            pass
        with client.run('project', 'Child', experiment_id='child'):
            pass
        with client.run('project', 'Retry', parent_run_id='parent'):
            pass
        with client.run('project', 'Clear', parent_run_id='parent', experiment_id=None):
            pass
        with client.run('project', 'Explicit task', task_id='other', experiment_id='child'):
            pass
    assert creations[0] == {'project_id': 'project', 'name': 'Legacy', 'total': 1,
                             'config': {'seed': 0}, 'task_id': 'task'}
    assert creations[1]['experiment_id'] == 'child' and 'task_id' not in creations[1]
    assert creations[2]['parent_run_id'] == 'parent' and 'experiment_id' not in creations[2]
    assert creations[3]['experiment_id'] is None
    assert creations[4]['task_id'] == 'other'


def test_experiment_filters_and_assignment():
    calls = []

    def respond(request):
        calls.append((request.method, request.url.path, dict(request.url.params),
                      json.loads(request.content) if request.content else None))
        return httpx.Response(200, json=[] if request.method == 'GET' else {'id': 'run'})

    with Client('http://test', 'secret', transport=httpx.MockTransport(respond)) as client:
        client.runs('project', experiment_id='root', limit=50, offset=50)
        client.runs('project', unassigned=True)
        client.list_results('project', experiment_id='child', kind='table', offset=20)
        client.assign_run_experiment('run', 'child')
        client.assign_run_experiment('run', None)
    assert calls[0][2] == {'project_id': 'project', 'experiment_id': 'root', 'limit': '50', 'offset': '50'}
    assert calls[1][2] == {'project_id': 'project', 'unassigned': 'true'}
    assert calls[2][2] == {'project_id': 'project', 'experiment_id': 'child', 'kind': 'table',
                            'limit': '200', 'offset': '20', 'include_payload': 'false'}
    assert calls[3:] == [('PUT', '/api/runs/run/experiment', {}, {'experiment_id': 'child'}),
                        ('PUT', '/api/runs/run/experiment', {}, {'experiment_id': None})]


@pytest.mark.parametrize('status', [403, 409, 422])
def test_experiment_updates_surface_server_rejections_without_retry(status):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status, json={'detail': 'Rejected'})

    with Client('http://test', 'secret', transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(WorkbenchError) as caught:
            client.update_experiment('child', version=1, title='A')
    assert caught.value.status_code == status
    assert len(calls) == 1
