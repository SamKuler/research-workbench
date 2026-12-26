import csv
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO, StringIO
from math import sqrt
import sqlite3

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from scipy.stats import t
from sqlalchemy import select

from workbench import db
from test_workbench import acceptance, client, collaboration, invite, posted, project, run


def publish(client, item, key='scores', kind='metrics', payload=None, **fields):
    return posted(client, f"/api/runs/{item['id']}/results", {
        'key': key, 'title': key, 'kind': kind,
        'payload': payload if payload is not None else {'values': {'score': .75, 'missing': None}}, **fields,
    })


def table(client, item, rows=None, **fields):
    return publish(client, item, key='table', kind='table', payload={
        'columns': [{'key': 'group', 'type': 'string'}, {'key': 'value', 'type': 'number'},
                    {'key': 'pass', 'type': 'boolean'}],
        'rows': rows if rows is not None else [
            {'group': 'a', 'value': 1, 'pass': True}, {'group': 'a', 'value': 3, 'pass': False},
            {'group': 'a', 'value': None}, {'group': 'b', 'value': 2, 'pass': True},
            {'group': 'c'},
        ],
    }, **fields)


def test_versions_noop_optimistic_lock_and_terminal_publication(client):
    item = run(client, project(client)['id'])
    first = publish(client, item, expected_revision=0)
    assert first['metrics'] == {'score': .75, 'missing': None}
    assert first['kind'] == 'metrics' and first['status'] == 'provisional'
    assert publish(client, item) == first
    url = f"/api/results/{first['id']}"
    frozen = client.get(url + '/chart.svg?revision=1').content
    changed = publish(client, item, payload={'values': {'score': .9}}, expected_revision=1)
    assert changed['id'] == first['id'] and changed['revision'] == 2
    assert client.get(url + '?revision=1').json() == first
    assert client.get(url + '/chart.svg?revision=1').content == frozen
    for expected in (0, 1):
        response = client.post(f"/api/runs/{item['id']}/results", json={
            'key': 'scores', 'title': 'scores', 'kind': 'metrics',
            'payload': {'values': {'score': .9}}, 'expected_revision': expected,
        })
        assert response.status_code == 409
    assert client.patch(f"/api/runs/{item['id']}", json={'status': 'completed'}).is_success
    final = client.get(url).json()
    assert final['revision'] == 3 and final['status'] == 'final'
    assert final['payload'] == changed['payload']
    assert final["source_config"]["run_status"] == "completed"
    assert publish(client, item, key='notes', kind='text', payload={'text': 'After review'})['status'] == 'final'
    history = client.get(url + '/versions?limit=1&offset=1').json()
    assert [row['revision'] for row in history] == [2]
    assert 'payload' not in history[0]


def test_concurrent_create_retry_and_compare_swap(client):
    item = run(client, project(client)['id'])
    with ThreadPoolExecutor(max_workers=2) as pool:
        same = list(pool.map(lambda _: publish(client, item), range(2)))
    assert same[0] == same[1]
    def update(value):
        return client.post(f"/api/runs/{item['id']}/results", json={
            'key': 'scores', 'title': 'scores', 'kind': 'metrics',
            'payload': {'values': {'score': value}}, 'expected_revision': 1,
        })
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(update, [.8, .9]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert [row['revision'] for row in client.get(f"/api/results/{same[0]['id']}/versions").json()] == [2, 1]


def test_edit_result_notes_keeps_data_and_unrelated_metadata(client):
    item = run(client, project(client)['id'])
    metadata = {'description': 'Before', 'sources': ['Study A'], 'custom': {'sample_id': 2**54 + 1}}
    first = table(client, item, metadata=metadata)
    first_heartbeat = client.get(f"/api/runs/{item['id']}").json()['heartbeat_at']
    path = f"/api/results/{first['id']}"
    update = {'title': 'Review', 'metadata': {'description': 'After', 'limitations': ['Small sample']}}
    edited = client.patch(path, json={**update, 'expected_revision': 1}).json()
    assert edited['revision'] == 2 and edited['title'] == 'Review'
    assert edited['source_config']['metadata'] == {**metadata, **update['metadata']}
    assert edited['payload'] == first['payload']
    assert client.get(path + '?revision=1').json() == first
    assert client.patch(path, json={**update, 'expected_revision': 1}).status_code == 409
    assert client.patch(path, json={**update, 'expected_revision': 2}).json() == edited
    assert client.get(f"/api/runs/{item['id']}").json()['heartbeat_at'] == first_heartbeat


def test_edit_summary_and_metric_results_is_reserved(client):
    item = run(client, project(client)['id'])
    posted(client, f"/api/runs/{item['id']}/metrics", {'metrics': [{'name': 'loss', 'step': 1, 'value': .1}]})
    results = client.get('/api/results', params={'run_id': item['id']}).json()
    assert {row['key'] for row in results} == {'summary', 'metric:loss'}
    for row in results:
        response = client.patch(f"/api/results/{row['id']}", json={'expected_revision': row['revision'], 'title': 'New'})
        assert response.status_code == 422


def test_edit_and_recalculate_preserve_recipe_until_manual_data_change(client):
    item = run(client, project(client)['id'])
    source = table(client, item)
    recipe = {'revision': 1, 'key': 'stats', 'title': 'Statistics',
              'aggregations': [{'column': 'value', 'op': 'mean', 'as': 'mean'}]}
    url = f"/api/results/{source['id']}/aggregate"
    first = posted(client, url, recipe)
    path = f"/api/results/{first['id']}"
    metadata = {'case_notes': ['Reviewed'], 'sources': [{'title': 'Report', 'slides': [5, 6]}]}
    edited = client.patch(path, json={'expected_revision': 1, 'metadata': metadata, 'title': 'Review'}).json()
    assert edited['source_config']['lineage'] == first['source_config']['lineage']
    table(client, item, rows=[{'value': 10}])
    updated = posted(client, url, {**recipe, 'revision': 2, 'title': 'Review', 'expected_revision': 2})
    assert updated['source_config']['metadata'] == metadata
    assert updated['source_config']['lineage']['revision'] == 2
    assert updated['payload']['rows'] == [{'mean': 10}]
    same = publish(client, item, 'stats', 'table', updated['payload'], title='Summary', expected_revision=3)
    assert same['source_config'] == updated['source_config']
    manual = publish(client, item, 'stats', 'table', {**same['payload'], 'rows': [{'mean': 11}]}, expected_revision=4)
    assert 'lineage' not in manual['source_config']
    assert client.get(path + '?revision=4').json() == same


def test_table_import_accepts_notes_and_preserves_omitted_metadata(client):
    item = run(client, project(client)['id'])
    url = f"/api/runs/{item['id']}/results/import"
    metadata = {'description': 'Import', 'sources': ['Report']}
    data = {'key': 'scores', 'title': 'Scores'}
    files = {'file': ('scores.csv', 'score\n1\n', 'text/csv')}
    first = client.post(url, data={**data, 'metadata': json.dumps(metadata)}, files=files).json()
    assert first['source_config']['metadata'] == metadata
    revised = client.post(url, data={**data, 'expected_revision': '1'},
                          files={'file': ('scores.csv', 'score\n2\n', 'text/csv')}).json()
    assert revised['source_config']['metadata'] == metadata
    assert revised['payload']['rows'] == [{'score': 2}]
    for bad in ('{', '[]', '{"x":NaN}'):
        assert client.post(url, data={**data, 'metadata': bad}, files=files).status_code == 422
    assert client.get(f"/api/results/{first['id']}").json() == revised


def test_latest_filter_pagination_and_payload_policy(client):
    p = project(client)
    item = run(client, p['id'])
    first = publish(client, item, title='Old name')
    other = publish(client, item, key='other', title='Matching name')
    changed = publish(client, item, title='New name')
    assert client.get('/api/results', params={'search': 'Old name'}).json() == []
    params = {'project_id': p['id'], 'run_id': item['id'], 'kind': 'metrics', 'limit': 1}
    page = client.get('/api/results', params=params).json()
    assert len(page) == 1 and page[0]['id'] == first['id'] and page[0]['revision'] == changed['revision']
    assert page[0]['payload'] == {}
    next_page = client.get('/api/results', params={**params, 'offset': 1, 'include_payload': True}).json()
    assert next_page == [other]
    assert client.get('/api/results', params={**params, 'offset': 2}).json() == []
    assert client.get('/api/results?limit=1001').status_code == 422


@pytest.mark.parametrize('kind,payload', [
    ('metrics', {'values': {'value': True}}),
    ('metrics', {'values': {'value': '3'}}),
    ('metrics', {'values': {'value': 3}, 'units': {'unknown': 's'}}),
    ('table', {'columns': [{'key': 'a', 'type': 'number'}], 'rows': [{'a': True}]}),
    ('table', {'columns': [{'key': 'a', 'type': 'number'}], 'rows': [{'b': 1}]}),
    ('table', {'columns': [{'key': 'a', 'type': 'number'}] * 2, 'rows': []}),
    ('chart', {'chart_type': 'line', 'series': [{'name': 'a', 'points': [{'x': 1, 'y': '2'}]}]}),
    ('chart', {'chart_type': 'line', 'series': [{'name': 'a', 'points': [{'x': True, 'y': 2}]}]}),
    ('text', {'text': 'ok', 'format': 'html'}),
])
def test_strict_payload_types(client, kind, payload):
    item = run(client, project(client)['id'])
    response = client.post(f"/api/runs/{item['id']}/results", json={
        'key': 'bad', 'title': 'Bad', 'kind': kind, 'payload': payload,
    })
    assert response.status_code == 422
    assert len(client.get('/api/results').json()) == 1


def test_reserved_keys_kind_stability_and_nan(client):
    item = run(client, project(client)['id'])
    for key in ['summary', 'metric:test']:
        assert client.post(f"/api/runs/{item['id']}/results", json={
            'key': key, 'title': 'Reserved', 'kind': 'text', 'payload': {'text': 'x'},
        }).status_code == 422
    first = publish(client, item)
    assert client.post(f"/api/runs/{item['id']}/results", json={
        'key': 'scores', 'title': 'Changed kind', 'kind': 'text', 'payload': {'text': 'x'},
    }).status_code == 409
    assert client.post(f"/api/runs/{item['id']}/results", content='{"key":"nan","title":"NaN","kind":"metrics","payload":{"values":{"n":NaN}}}',
                       headers={'Content-Type': 'application/json'}).status_code == 422
    assert client.get(f"/api/results/{first['id']}").json() == first


def test_missing_values_grouped_statistics_and_lineage(client):
    item = run(client, project(client)['id'])
    source = table(client, item)
    assert source['payload']['rows'][2]['pass'] is None
    operations = ['count', 'mean', 'std', 'min', 'max', 'sum', 'median', 'ci95_low', 'ci95_high']
    recipe = {'revision': source['revision'], 'key': 'stats', 'title': 'Statistics', 'group_by': ['group'],
              'aggregations': [{'column': 'value', 'op': op, 'as': op} for op in operations] + [
                  {'column': 'pass', 'op': 'rate', 'as': 'rate'}, {'column': 'pass', 'op': 'count', 'as': 'n_pass'},
              ]}
    result = posted(client, f"/api/results/{source['id']}/aggregate", recipe)
    a, b, c = result['payload']['rows']
    assert a == {'group': 'a', 'count': 2, 'mean': 2, 'std': sqrt(2), 'min': 1, 'max': 3,
                 'sum': 4, 'median': 2, 'ci95_low': pytest.approx(2 - t.ppf(.975, 1)),
                 'ci95_high': pytest.approx(2 + t.ppf(.975, 1)), 'rate': .5, 'n_pass': 2}
    assert b['count'] == 1 and b['std'] is None and b['ci95_low'] is None
    assert c['count'] == 0 and c['sum'] is None and c['mean'] is None and c['rate'] is None
    assert result['source_config']['lineage'] == {
        'result_id': source['id'], 'revision': 1,
        'recipe': {key: recipe[key] for key in ('group_by', 'aggregations')},
    }
    assert posted(client, f"/api/results/{source['id']}/aggregate", recipe) == result
    table(client, item, rows=[{'group': 'z', 'value': 99}], expected_revision=1)
    assert posted(client, f"/api/results/{source['id']}/aggregate", recipe) == result
    assert client.post(f"/api/results/{source['id']}/aggregate", json={**recipe, 'revision': 999}).status_code == 404
    for operation in [{'column': 'group', 'op': 'mean', 'as': 'mean'},
                      {'column': 'value', 'op': 'rate', 'as': 'rate'},
                      {'column': 'value', 'op': 'mean', 'as': 'group'}]:
        assert client.post(f"/api/results/{source['id']}/aggregate", json={
            **recipe, 'aggregations': [operation],
        }).status_code == 422


def test_csv_json_import_export_and_formula_safety(client):
    item = run(client, project(client)['id'])
    url = f"/api/runs/{item['id']}/results/import"
    response = client.post(url, data={'key': 'csv', 'title': 'CSV'}, files={
        'file': ('data.csv', '\ufeffname,score,pass\n"case, one",1,true\n"=SUM(1)",,false\n', 'text/csv'),
    })
    assert response.is_success, response.text
    result = response.json()
    assert result['payload']['rows'] == [
        {'name': 'case, one', 'score': 1, 'pass': True}, {'name': '=SUM(1)', 'score': None, 'pass': False},
    ]
    output = client.get(f"/api/results/{result['id']}/export?format=csv")
    assert list(csv.reader(StringIO(output.text)))[2] == ["'=SUM(1)", '', 'False']
    assert client.get(f"/api/results/{result['id']}/export?format=json").json() == result
    imported = client.post(url, data={'key': 'json', 'title': 'JSON'}, files={
        'file': ('data.json', json.dumps([{'a': 1}, {'b': 'example', 'a': None}]), 'application/json'),
    })
    assert imported.json()['payload']['rows'] == [{'a': 1, 'b': None}, {'a': None, 'b': 'example'}]
    for filename, content in [('bad.csv', 'a,a\n1,2'), ('bad.csv', 'a,b\n1'), ('bad.json', '[{"a":1},{"a":"s"}]'),
                              ('bad.json', '[1,2]'), ('bad.json', '[{"a":NaN}]'), ('bad.json', '{}')]:
        assert client.post(url, data={'key': 'invalid', 'title': 'Invalid'}, files={
            'file': (filename, content),
        }).status_code == 422


def test_automatic_metric_result_versions_and_atomic_rollback(client, monkeypatch):
    from workbench import result_render, results
    item = run(client, project(client)['id'])
    url = f"/api/runs/{item['id']}"
    payload = {'metrics': [{'name': 'loss', 'step': 2, 'value': .2}, {'name': 'loss', 'step': 1, 'value': .5}]}
    posted(client, url + '/metrics', payload)
    chart = client.get('/api/results', params={'run_id': item['id'], 'kind': 'chart', 'include_payload': True}).json()[0]
    assert chart['key'] == 'metric:loss' and chart['revision'] == 1
    assert chart['payload']['series'][0]['points'] == [{'x': 1, 'y': .5}, {'x': 2, 'y': .2}]
    posted(client, url + '/metrics', payload)
    assert client.get(f"/api/results/{chart['id']}").json() == chart
    def forbid_render(*args, **kwargs):
        raise AssertionError('Metric writes must not render charts')
    renderer = result_render.render_result
    monkeypatch.setattr(result_render, 'render_result', forbid_render)
    posted(client, url + '/metrics', payload)
    original = results.store_result
    def interrupted(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('Interrupted snapshot')
    monkeypatch.setattr(results, 'store_result', interrupted)
    with pytest.raises(RuntimeError, match='Interrupted snapshot'):
        posted(client, url + '/metrics', {'metrics': [{'name': 'loss', 'step': 3, 'value': .1}]})
    assert len(client.get(url + '/metrics').json()) == 2
    assert client.get(f"/api/results/{chart['id']}").json() == chart
    monkeypatch.setattr(results, 'store_result', original)
    assert client.patch(url, json={'status': 'completed'}).is_success
    final = client.get(f"/api/results/{chart['id']}").json()
    assert final['status'] == 'final' and final['revision'] == 2
    assert final['source_config']['run_status'] == 'completed'
    monkeypatch.setattr(result_render, 'render_result', renderer)
    svg = client.get(f"/api/results/{chart['id']}/chart.svg?revision=1")
    assert svg.is_success
    assert client.get(f"/api/results/{chart['id']}/chart.svg?revision=1").content == svg.content
    assert client.get(f"/api/results/{chart['id']}?revision=1").json() == chart


def test_result_publication_permissions_and_artifact_scope(collaboration):
    admin, application = collaboration
    own, hidden = project(admin), project(admin)
    item = run(admin, own['id'])
    managed = publish(admin, item, key='managed')
    hidden_run = run(admin, hidden['id'])
    secret = publish(admin, hidden_run)
    with TestClient(application) as viewer:
        posted(viewer, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], 'viewer'), 'reader'))
        assert viewer.post(f"/api/runs/{item['id']}/results", json={
            'key': 'x', 'title': 'x', 'kind': 'text', 'payload': {'text': 'x'},
        }).status_code == 403
        for suffix in ['', '/versions', '/export', '/chart.svg']:
            assert viewer.get(f"/api/results/{secret['id']}" + suffix).status_code == 404
    token = posted(admin, f"/api/projects/{own['id']}/tokens", {'name': 'Writer', 'permissions': ['read', 'runs:write']})
    with TestClient(application, headers={'Authorization': f"Bearer {token['token']}"}) as agent:
        assert agent.patch(f"/api/results/{managed['id']}", json={'expected_revision': 1, 'title': 'New'}).status_code == 403
        assert agent.post(f"/api/runs/{item['id']}/results", json={
            'key': 'x', 'title': 'x', 'kind': 'text', 'payload': {'text': 'x'},
        }).status_code == 403
        agent_run = run(agent, own['id'])
        assert publish(agent, agent_run)['run_id'] == agent_run['id']
    image = BytesIO()
    Image.new('RGB', (2, 2), 'red').save(image, format='PNG')
    def upload(project_id, run_id=None):
        data = {'project_id': project_id}
        if run_id:
            data['run_id'] = run_id
        response = admin.post('/api/artifacts', data=data, files={'file': ('example.png', image.getvalue(), 'image/png')})
        assert response.is_success
        return response.json()
    for artifact in [upload(hidden['id']), upload(own['id'], agent_run['id'])]:
        assert admin.post(f"/api/runs/{item['id']}/results", json={
            'key': 'image', 'title': 'Image', 'kind': 'image', 'payload': {'artifact_id': artifact['id']},
        }).status_code == 422
    artifact = upload(own['id'])
    result = publish(admin, item, key='image', kind='image', payload={'artifact_id': artifact['id']})
    assert result['payload']['artifact']['id'] == artifact['id']
    assert admin.get(result['payload']['artifact']['url']).content == image.getvalue()
    assert admin.get(f"/api/results/{result['id']}").json() == result


def test_legacy_result_schema_migration_preserves_id_and_revision(client, tmp_path):
    item = run(client, project(client)['id'])
    original = client.get(f"/api/results/{item['result_id']}").json()
    with sqlite3.connect(tmp_path / 'workbench.sqlite3') as conn:
        conn.execute('DROP INDEX ix_results_run_key_revision')
        for name in ['kind', 'key', 'payload']:
            conn.execute(f'ALTER TABLE results DROP COLUMN "{name}"')
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        row = db.fetch(conn, select(db.results))[0]
    engine.dispose()
    assert row['id'] == original['id'] and row['revision'] == original['revision']
    assert row['kind'] == 'classification' and row['key'] == 'summary' and row['payload'] == {}
    assert row['metrics'] == original['metrics']


def test_csv_identifier_precision_and_roundtrip(client):
    item = run(client, project(client)['id'])
    response = client.post(f"/api/runs/{item['id']}/results/import", data={'key': 'ids', 'title': 'Identifiers'}, files={
        'file': ('ids.csv', 'sample_id,long_id,count,score\n00123,12345678901234567890,123,1.25\n00456,12345678901234567891,456,2e-3\n'),
    })
    assert response.is_success, response.text
    result = response.json()
    assert [column['type'] for column in result['payload']['columns']] == ['string', 'string', 'number', 'number']
    assert result['payload']['rows'][0] == {'sample_id': '00123', 'long_id': '12345678901234567890', 'count': 123, 'score': 1.25}
    assert type(result['payload']['rows'][0]['count']) is int
    content = client.get(f"/api/results/{result['id']}/export?format=csv").content
    imported = client.post(f"/api/runs/{item['id']}/results/import", data={'key': 'ids-copy', 'title': 'Copy'}, files={
        'file': ('ids.csv', content),
    })
    assert imported.json()['payload'] == result['payload']


def test_payload_limits_and_finite_numbers(client):
    item = run(client, project(client)['id'])
    columns = [{'key': f'c{i}', 'type': 'number'} for i in range(100)]
    payloads = [
        ('table', {'columns': columns, 'rows': [{}] * 2501}),
        ('table', {'columns': columns + [{'key': 'overflow', 'type': 'number'}], 'rows': []}),
        ('table', {'columns': columns[:1], 'rows': [{}] * 10001}),
        ('chart', {'chart_type': 'line', 'series': [{'name': 'a', 'points': [{'x': 1, 'y': None}] * 10001}] * 2}),
        ('chart', {'chart_type': 'line', 'series': [{'name': 'a', 'points': []}] * 21}),
    ]
    for kind, payload in payloads:
        response = client.post(f"/api/runs/{item['id']}/results", json={
            'key': 'oversized', 'title': 'Oversized', 'kind': kind, 'payload': payload,
        })
        assert response.status_code == 422
    for kind, payload in [('chart', '{"chart_type":"line","series":[{"name":"a","points":[{"x":1,"y":Infinity}]}]}'),
                          ('table', '{"columns":[{"key":"a","type":"number"}],"rows":[{"a":NaN}]}')]:
        response = client.post(f"/api/runs/{item['id']}/results", content=(
            '{"key":"nonfinite","title":"Invalid","kind":"' + kind + '","payload":' + payload + '}'
        ), headers={'Content-Type': 'application/json'})
        assert response.status_code == 422


def test_native_only_summary_snapshot_uses_recorded_scores(client, monkeypatch):
    from workbench import result_render
    item = run(client, project(client)['id'])
    posted(client, f"/api/runs/{item['id']}/records", {'records': [
        {'sample_id': 'a', 'native_score': 4, 'weight': .5},
        {'sample_id': 'b', 'native_score': 6, 'weight': .5},
    ]})
    received = []
    original = result_render.render_result
    def inspect_result(result, directory):
        received.append(result)
        return original(result, directory)
    monkeypatch.setattr(result_render, 'render_result', inspect_result)
    url = f"/api/results/{item['result_id']}"
    result = client.get(url).json()
    assert result['kind'] == 'classification'
    response = client.get(url + '/chart.svg')
    assert response.is_success
    assert received[0]['kind'] == 'metrics'
    assert received[0]['payload']['values'] == {'mean_score': 5, 'weighted_fitness': 2.5}
    assert received[0]['revision'] == result['revision']


def test_terminal_result_versions_and_run_update_roll_back_together(client, monkeypatch):
    from workbench import runs
    item = run(client, project(client)['id'])
    result = publish(client, item)
    original = runs.finalize_results
    def interrupted(*args):
        original(*args)
        raise RuntimeError('Interrupted finalization')
    monkeypatch.setattr(runs, 'finalize_results', interrupted)
    with pytest.raises(RuntimeError, match='Interrupted finalization'):
        client.patch(f"/api/runs/{item['id']}", json={'status': 'completed'})
    assert client.get(f"/api/runs/{item['id']}").json()['status'] == 'running'
    assert client.get(f"/api/results/{result['id']}").json() == result
    assert len(client.get(f"/api/results/{result['id']}/versions").json()) == 1


def test_metric_names_preserve_distinct_keys(client):
    item = run(client, project(client)['id'])
    values = {'score': 1, ' score ': 2}
    result = publish(client, item, payload={'values': values, 'units': {' score ': 's'}})
    assert result['metrics'] == values
    assert result['payload']['units'] == {' score ': 's'}
    assert client.get(f"/api/results/{result['id']}").json()['payload']['values'] == values


def test_numeric_domain_and_sqlite_integer_boundaries(client):
    item = run(client, project(client)['id'])
    result = publish(client, item)
    for kind, payload in [
        ('chart', {'chart_type': 'line', 'series': [{'name': 'huge', 'points': [{'x': 0, 'y': 10**400}]}]}),
        ('metrics', {'values': {'huge': 10**400}}),
        ('table', {'columns': [{'key': 'n', 'type': 'number'}], 'rows': [{'n': 10**400}]}),
    ]:
        assert client.post(f"/api/runs/{item['id']}/results", json={
            'key': 'huge', 'title': 'Huge', 'kind': kind, 'payload': payload,
        }).status_code == 422
    for suffix in [f'?revision={2**100}', f'/chart.svg?revision={2**100}',
                   f'/versions?offset={2**100}', f'/export?revision={2**100}']:
        assert client.get(f"/api/results/{result['id']}" + suffix).status_code == 422
    assert client.get(f'/api/results?offset={2**100}').status_code == 422
    assert client.post(f"/api/runs/{item['id']}/results", json={
        'key': 'x', 'title': 'x', 'kind': 'text', 'payload': {'text': 'x'}, 'expected_revision': 2**100,
    }).status_code == 422
    assert client.post(f"/api/results/{result['id']}/aggregate", json={
        'revision': 2**100, 'key': 'x', 'title': 'x', 'aggregations': [{'column': 'x', 'op': 'count', 'as': 'n'}],
    }).status_code == 422


def test_json_import_rejects_duplicate_fields(client):
    item = run(client, project(client)['id'])
    for content in ['[{"a":1,"a":2}]', '{"columns":[],"columns":[],"rows":[]}']:
        response = client.post(f"/api/runs/{item['id']}/results/import", data={'key': 'duplicate', 'title': 'Duplicate'}, files={
            'file': ('duplicate.json', content),
        })
        assert response.status_code == 422
    assert len(client.get('/api/results').json()) == 1
