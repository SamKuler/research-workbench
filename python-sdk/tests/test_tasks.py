import json

import httpx
import pytest

from research_workbench import Client, WorkbenchError


def test_task_collaboration_preserves_versions_and_claim_compatibility():
    calls = []
    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        return httpx.Response(204) if request.method == 'DELETE' else httpx.Response(200, json={'id': 'task', 'version': 4})
    with Client('https://workbench.test', 'synthetic-token', transport=httpx.MockTransport(respond)) as client:
        client.get_task('task')
        client.claim_task('task')
        client.update_task('task', version=4, title='Updated', assignee_user_id=None)
        client.release_task('task', version=5)
        client.transfer_task('task', 'member', version=6)
        client.delete_task('task', version=7)
    assert calls == [
        ('GET', '/api/tasks/task', {}, None),
        ('POST', '/api/tasks/task/claim', {}, None),
        ('PATCH', '/api/tasks/task', {}, {'version': 4, 'title': 'Updated', 'assignee_user_id': None}),
        ('POST', '/api/tasks/task/release', {}, {'version': 5}),
        ('POST', '/api/tasks/task/transfer', {}, {'version': 6, 'assignee_user_id': 'member'}),
        ('DELETE', '/api/tasks/task', {'version': '7'}, None),
    ]


def test_task_conflicts_do_not_refetch_or_overwrite_new_version():
    calls = []
    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(409, json={'detail': 'Task version has changed'})
    with Client('https://workbench.test', 'synthetic-token', transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(WorkbenchError) as conflict:
            client.update_task('task', version=3, title='Draft')
    assert conflict.value.status_code == 409
    assert calls == [{'version': 3, 'title': 'Draft'}]


def test_stale_handoff_does_not_enter_the_experiment_or_refresh_the_version():
    attempts = []

    def respond(request):
        body = json.loads(request.content)
        attempts.append((request.url.path, body["task_id"], body["task_version"]))
        return httpx.Response(409, json={"detail": "Task updated"})

    with Client("https://workbench.test", "test-token", transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(WorkbenchError) as conflict:
            with client.run("project", "Evaluation", task_id="task", task_version=4):
                pytest.fail("A changed task must be reviewed before execution")
    assert conflict.value.status_code == 409
    assert attempts == [("/api/runs", "task", 4)]


def test_task_budget_breakdown_agent_instructions_optional_version_and_pricing():
    calls = []

    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        if request.method == 'DELETE':
            return httpx.Response(204)
        if request.method == 'GET' and request.url.path.endswith('/pricing'):
            return httpx.Response(200, json=[{'resource': 'a100-gpu', 'rates': [{'metric': 'gpu_hour', 'unit_size': 1, 'usd_per_unit': 2.4}]}])
        if request.method == 'PUT' and request.url.path.endswith('/pricing'):
            return httpx.Response(200, json=body['items'])
        return httpx.Response(200, json={'id': 'task', 'version': 9})

    breakdown = [{'component': 'train', 'resource': 'a100-gpu', 'limits': {'gpu_hour': 8.0}, 'budget_usd': 19.2}]
    pricing = [{'resource': 'a100-gpu', 'rates': [{'metric': 'gpu_hour', 'unit_size': 1, 'usd_per_unit': 2.4}]}]
    with Client('https://workbench.test', 'synthetic-token', transport=httpx.MockTransport(respond)) as client:
        client.create_task(
            'project', 'Multi-stage',
            budget_breakdown=breakdown,
            agent_instructions='## Steps\nRun eval and log metrics.',
        )
        client.update_task(
            'task',
            budget_usd=80.0,
            budget_breakdown=breakdown,
            due_at='2027-01-15T00:00:00Z',
            agent_instructions='Updated instructions',
        )
        client.delete_task('task')
        assert client.get_pricing('project') == pricing
        assert client.set_pricing('project', pricing) == pricing

    assert calls == [
        ('POST', '/api/tasks', {}, {
            'project_id': 'project', 'title': 'Multi-stage', 'description': '',
            'status': 'todo', 'priority': 'p1', 'due_at': None, 'budget_usd': None,
            'budget_breakdown': breakdown,
            'agent_instructions': '## Steps\nRun eval and log metrics.',
        }),
        ('GET', '/api/tasks/task', {}, None),
        ('PATCH', '/api/tasks/task', {}, {
            'version': 9,
            'due_at': '2027-01-15T00:00:00Z',
            'budget_usd': 80.0,
            'budget_breakdown': breakdown,
            'agent_instructions': 'Updated instructions',
        }),
        ('GET', '/api/tasks/task', {}, None),
        ('DELETE', '/api/tasks/task', {'version': '9'}, None),
        ('GET', '/api/projects/project/pricing', {}, None),
        ('PUT', '/api/projects/project/pricing', {}, {'items': pricing}),
    ]
