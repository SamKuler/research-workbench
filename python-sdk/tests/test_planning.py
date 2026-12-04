import json

import httpx
import pytest

from research_workbench import Client, WorkbenchError


def test_planning_reads_then_creates_associated_task_and_patches_only_supplied_fields():
    calls = []
    stage = {'id': 'stage', 'project_id': 'project', 'title': 'Validation', 'version': 3,
             'progress': {'total': 0, 'done': 0, 'percent': None}}
    detail = {**stage, 'tasks': [{'id': 'task', 'runs': [{'id': 'run', 'results': [{'id': 'result', 'revision': 2}]}]}]}

    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        if request.method == 'GET':
            return httpx.Response(200, json=[stage] if request.url.path.endswith('/milestones') else detail)
        return httpx.Response(200, json={**stage, **(body or {})})

    with Client('https://workbench.test', 'synthetic-token', transport=httpx.MockTransport(respond)) as client:
        assert client.milestones('project') == [stage]
        assert client.get_milestone('stage') == detail
        created = client.create_milestone('project', 'Validation', deliverable='Result table', due_date='2027-01-20')
        client.create_task('project', 'Run evaluation', milestone_id=created['id'])
        client.update_milestone('stage', version=3, due_date=None)
    assert calls == [
        ('GET', '/api/milestones', {'project_id': 'project'}, None),
        ('GET', '/api/milestones/stage', {}, None),
        ('POST', '/api/milestones', {}, {'project_id': 'project', 'title': 'Validation', 'description': '',
                                       'deliverable': 'Result table', 'start_date': None, 'due_date': '2027-01-20'}),
        ('POST', '/api/tasks', {}, {'project_id': 'project', 'title': 'Run evaluation', 'description': '',
                                  'status': 'todo', 'priority': 'p1', 'due_at': None, 'budget_usd': None, 'milestone_id': 'stage'}),
        ('PATCH', '/api/milestones/stage', {}, {'version': 3, 'due_date': None}),
    ]


def test_milestone_conflict_is_returned_once_without_replacing_the_version():
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(409, json={'detail': 'Milestone version has changed'})

    with Client('https://workbench.test', 'synthetic-token', transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(WorkbenchError) as conflict:
            client.update_milestone('stage', version=3, title='Revised title')
    assert conflict.value.status_code == 409
    assert calls == [{'version': 3, 'title': 'Revised title'}]
