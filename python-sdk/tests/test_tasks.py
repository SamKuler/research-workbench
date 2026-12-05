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
