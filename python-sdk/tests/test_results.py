import json

import httpx
import pytest

from research_workbench import Client, WorkbenchError


def test_publish_retry_preserves_body_and_conflict_is_not_retried(monkeypatch):
    monkeypatch.setattr('research_workbench.client.time.sleep', lambda _: None)
    published = []
    def respond(request):
        if request.url.path.endswith('/results'):
            body = json.loads(request.content)
            published.append(body)
            if len(published) == 1:
                raise httpx.ReadTimeout('response lost', request=request)
            if body.get('expected_revision') == 7:
                return httpx.Response(409, json={'detail': 'revision conflict'})
            return httpx.Response(200, json={'id': 'result', 'revision': 1, **body})
        return httpx.Response(200, json={'id': 'run'})
    with Client('http://workbench.test', 'token', transport=httpx.MockTransport(respond)) as client:
        with client.run('project', 'Results') as run:
            result = run.publish_result('score', 'Score', 'metrics', {'values': {'score': .5}},
                                        metadata={'source': 'synthetic'})
            assert result['revision'] == 1
            with pytest.raises(WorkbenchError) as conflict:
                run.publish_result('score', 'Score', 'metrics', {'values': {'score': .7}}, expected_revision=7)
            assert conflict.value.status_code == 409
    assert len(published) == 3
    assert published[0] == published[1]
    assert published[0]['metadata'] == {'source': 'synthetic'}


def test_helpers_and_fixed_revision_reads_after_completion():
    calls = []
    def respond(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, dict(request.url.params), body))
        return httpx.Response(200, json={'id': 'run', 'revision': 1})
    with Client('http://workbench.test', 'token', transport=httpx.MockTransport(respond)) as client:
        with client.run('project', 'Results') as run:
            run.log_result_metrics('score', 'Score', {'accuracy': .5, 'missing': None},
                                   units={'accuracy': '%'}, directions={'accuracy': 'maximize'})
            run.log_table('table', 'Table', [{'group': 'A', 'score': None}], columns=[
                {'key': 'group', 'type': 'string'}, {'key': 'score', 'type': 'number'}])
            run.log_chart('curve', 'Curve', [{'name': 'A', 'points': [{'x': 0, 'y': None}]}],
                          x_label='Round', y_label='Score')
        run.log_text('notes', 'Notes', '**Done**', format='markdown', expected_revision=0)
        run.aggregate_result('source', revision=2, key='grouped', title='Grouped',
                             group_by=['group'], aggregations=[{'column': 'score', 'op': 'mean', 'as': 'mean'}])
        client.list_results('project', run_id='run', kind='table', search='score',
                            limit=10, offset=20, include_payload=True)
        client.revisions('result', limit=5, offset=10)
        client.get_result('result', revision=2)
        with pytest.raises(RuntimeError, match='finalized'):
            run.log_metrics({'score': 1}, 1)
    assert calls[1][3]['payload'] == {'values': {'accuracy': .5, 'missing': None},
                                     'units': {'accuracy': '%'}, 'directions': {'accuracy': 'maximize'}}
    assert calls[2][3]['payload']['rows'] == [{'group': 'A', 'score': None}]
    assert calls[3][3]['payload'] == {'chart_type': 'line', 'series': [{'name': 'A', 'points': [{'x': 0, 'y': None}]}],
                                     'x_label': 'Round', 'y_label': 'Score'}
    assert calls[5][3]['payload'] == {'text': '**Done**', 'format': 'markdown'}
    assert calls[6][3]['revision'] == 2
    assert calls[-3][2] == {'project_id': 'project', 'run_id': 'run', 'kind': 'table',
                            'search': 'score', 'limit': '10', 'offset': '20', 'include_payload': 'true'}
    assert calls[-2][2] == {'limit': '5', 'offset': '10'}
    assert calls[-1][2] == {'revision': '2'}


@pytest.mark.parametrize('value', [float('nan'), float('inf'), float('-inf')])
def test_nonfinite_payload_rejected_before_request(value):
    calls = []
    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={'id': 'run'})
    with Client('http://workbench.test', 'token', transport=httpx.MockTransport(respond)) as client:
        with client.run('project', 'Results') as run:
            with pytest.raises(ValueError):
                run.log_result_metrics('score', 'Score', {'score': value})
    assert calls == ['/api/runs', '/api/runs/run']


def test_upload_import_and_aggregate_are_not_retried(tmp_path, monkeypatch):
    monkeypatch.setattr('research_workbench.client.time.sleep', lambda _: None)
    image = tmp_path / 'plot.png'
    image.write_bytes(b'image data')
    table = tmp_path / 'data.csv'
    table.write_text('group,score\nA,1\n')
    calls = []
    fail_upload = False
    def respond(request):
        calls.append(request)
        if request.url.path == '/api/artifacts':
            if fail_upload:
                return httpx.Response(503, json={'detail': 'unavailable'})
            assert b'name="run_id"' in request.content
            return httpx.Response(200, json={'id': 'artifact'})
        if request.url.path.endswith('/import'):
            assert b'filename="data.csv"' in request.content
            assert b'name="expected_revision"' in request.content
            return httpx.Response(503, json={'detail': 'unavailable'})
        if request.url.path.endswith('/aggregate'):
            return httpx.Response(503, json={'detail': 'unavailable'})
        return httpx.Response(200, json={'id': 'run', 'revision': 1})
    with Client('http://workbench.test', 'token', transport=httpx.MockTransport(respond)) as client:
        with client.run('project', 'Results') as run:
            run.log_image('plot', 'Plot', image, caption='Synthetic', expected_revision=0)
            run.log_file('raw', 'Raw CSV', table)
            with pytest.raises(WorkbenchError):
                run.import_table('table', 'Table', table, expected_revision=0)
            with pytest.raises(WorkbenchError):
                run.aggregate_result('source', revision=1, key='agg', title='Aggregate',
                                     group_by=[], aggregations=[])
            fail_upload = True
            with pytest.raises(WorkbenchError):
                run.log_file('failed', 'Failed', table)
    publishes = [json.loads(r.content) for r in calls if r.url.path.endswith('/results')]
    assert publishes[0]['payload'] == {'artifact_id': 'artifact', 'caption': 'Synthetic'}
    assert publishes[0]['kind'] == 'image'
    assert publishes[1]['kind'] == 'file'
    assert sum(r.url.path == '/api/artifacts' for r in calls) == 3
    assert sum(r.url.path.endswith('/import') for r in calls) == 1
    assert sum(r.url.path.endswith('/aggregate') for r in calls) == 1
    assert len(publishes) == 2


def test_lost_cas_response_surfaces_conflict_for_readback(monkeypatch):
    monkeypatch.setattr('research_workbench.client.time.sleep', lambda _: None)
    publishes = []
    def respond(request):
        if request.url.path.endswith('/results'):
            publishes.append(json.loads(request.content))
            if len(publishes) == 1:
                raise httpx.ReadTimeout('committed response lost', request=request)
            return httpx.Response(409, json={'detail': 'expected revision is stale'})
        return httpx.Response(200, json={'id': 'run'})
    with Client('http://workbench.test', 'token', transport=httpx.MockTransport(respond)) as client:
        with client.run('project', 'CAS') as run:
            with pytest.raises(WorkbenchError) as conflict:
                run.log_text('notes', 'Notes', 'Revised', expected_revision=1)
            assert conflict.value.status_code == 409
    assert len(publishes) == 2
    assert publishes[0] == publishes[1]
