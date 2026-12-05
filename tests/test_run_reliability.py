from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from workbench import db
from workbench.app import create_app
from test_general_results import publish
from test_workbench import HEADERS, acceptance, client, collaboration, invite, posted, project, run


def curve(client, run_id):
    return client.get('/api/results', params={
        'run_id': run_id, 'kind': 'chart', 'include_payload': True,
    }).json()[0]


def log(client, run_id, points):
    return posted(client, f'/api/runs/{run_id}/metrics', {'metrics': [
        {'name': 'loss', 'step': step, 'value': value} for step, value in points
    ]})


def test_metric_storage_grows_with_updates_and_keeps_every_revision(client, tmp_path):
    item = run(client, project(client)['id'])
    snapshots = []
    for step in range(60):
        log(client, item['id'], [(step, step / 10)])
        snapshots.append(curve(client, item['id']))
    result_id = snapshots[0]['id']
    log(client, item['id'], [(12, 90), (12, 99), (61, 4)])
    corrected = curve(client, item['id'])
    assert corrected['revision'] == 61
    expected = [{'x': step, 'y': 99 if step == 12 else step / 10} for step in range(60)]
    assert corrected['payload']['series'][0]['points'] == expected + [{'x': 61, 'y': 4}]
    log(client, item['id'], [(12, 99), (61, 4)])
    assert curve(client, item['id']) == corrected
    assert client.patch(f"/api/runs/{item['id']}", json={'status': 'completed'}).is_success
    final = curve(client, item['id'])
    assert final['revision'] == 62 and final['status'] == 'final'
    assert final['payload'] == corrected['payload']
    for snapshot in snapshots:
        url = f"/api/results/{result_id}?revision={snapshot['revision']}"
        assert client.get(url).json() == snapshot
    assert client.get(f'/api/results/{result_id}/export?revision=13').json() == snapshots[12]
    assert client.get(f'/api/results/{result_id}/chart.svg?revision=13').status_code == 200
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(db.metric_point_versions)) == 62
        assert conn.scalar(select(func.count()).select_from(db.metric_history)) == 61
        raw = db.fetch(conn, select(db.results).where(db.results.c.id == result_id))
        assert len(raw) == 62
        assert all(set(row['payload']) == {'_metric_points_revision'} for row in raw)
        assert len(str(raw[-1]['payload'])) <= len(str(raw[0]['payload'])) + 2
    engine.dispose()
    with TestClient(create_app(tmp_path, 'test-secret'), headers=HEADERS) as restarted:
        assert restarted.get(f'/api/results/{result_id}').json() == final
        assert restarted.get(f'/api/results/{result_id}?revision=13').json() == snapshots[12]


def test_legacy_full_snapshots_survive_upgrade_and_new_point_overwrites(tmp_path):
    with TestClient(create_app(tmp_path, 'test-secret'), headers=HEADERS) as initial:
        item = run(initial, project(initial)['id'])
        log(initial, item['id'], [(0, 1), (1, 2)])
        old = curve(initial, item['id'])
    engine = db.open_database(tmp_path)
    with engine.begin() as conn:
        conn.execute(db.metric_point_versions.delete())
        conn.execute(db.results.update().where(db.results.c.id == old['id']).values(payload=old['payload']))
        conn.exec_driver_sql('DROP TABLE metric_point_versions')
    engine.dispose()
    with TestClient(create_app(tmp_path, 'test-secret'), headers=HEADERS) as upgraded:
        assert upgraded.get(f"/api/results/{old['id']}").json() == old
        log(upgraded, item['id'], [(1, 20), (2, 3)])
        changed = curve(upgraded, item['id'])
        assert changed['revision'] == 2
        assert changed['payload']['series'][0]['points'] == [
            {'x': 0, 'y': 1}, {'x': 1, 'y': 20}, {'x': 2, 'y': 3},
        ]
        log(upgraded, item['id'], [(0, 10)])
        assert upgraded.get(f"/api/results/{old['id']}?revision=1").json() == old
        assert upgraded.get(f"/api/results/{old['id']}?revision=2").json() == changed
        assert upgraded.get(f"/api/results/{old['id']}/export?revision=1").json() == old
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(db.metric_point_versions)) == 4
    engine.dispose()


@pytest.mark.parametrize('communication', ['metrics', 'result', 'import', 'artifact'])
def test_successful_uploads_refresh_heartbeat_without_changing_progress(client, tmp_path, communication):
    item = run(client, project(client)['id'])
    url = f"/api/runs/{item['id']}"
    stale = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    engine = db.open_database(tmp_path)
    for attempt in range(2):
        with engine.begin() as conn:
            conn.execute(db.runs.update().where(db.runs.c.id == item['id']).values(heartbeat_at=stale))
        assert client.get(url).json()['is_stale'] is True
        if communication == 'metrics':
            log(client, item['id'], [(0, 1)])
        elif communication == 'result':
            publish(client, item)
        elif communication == 'import':
            response = client.post(url + '/results/import', data={'key': 'table', 'title': 'Table'},
                                   files={'file': ('table.csv', 'value\n1\n', 'text/csv')})
            assert response.status_code == 200
        else:
            response = client.post('/api/artifacts', data={'project_id': item['project_id'], 'run_id': item['id']},
                                   files={'file': ('log.txt', 'communication', 'text/plain')})
            assert response.status_code == 200
        current = client.get(url).json()
        assert current['is_stale'] is False and current['heartbeat_at'] > stale
        assert current['completed'] == 0 and current['status'] == 'running'
    engine.dispose()


def test_invalid_uploads_do_not_refresh_heartbeat(client, tmp_path):
    item = run(client, project(client)['id'])
    url = f"/api/runs/{item['id']}"
    stale = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    engine = db.open_database(tmp_path)
    with engine.begin() as conn:
        conn.execute(db.runs.update().where(db.runs.c.id == item['id']).values(heartbeat_at=stale))
    assert client.post(url + '/metrics', json={'metrics': [{'name': 'bad', 'step': -1, 'value': 1}]}).status_code == 422
    assert client.post(url + '/results', json={'key': 'x', 'title': 'x', 'kind': 'text', 'payload': {}}).status_code == 422
    assert client.post('/api/artifacts', data={'project_id': item['project_id'], 'run_id': item['id']},
                       files={'file': ('bad.png', b'broken', 'image/png')}).status_code == 422
    assert client.get(url).json()['heartbeat_at'] == stale
    engine.dispose()


def test_run_filters_pagination_and_project_scope(collaboration, tmp_path):
    admin, application = collaboration
    own, hidden = project(admin), project(admin)
    task = posted(admin, '/api/tasks', {'project_id': own['id'], 'title': 'Task'})
    first = run(admin, own['id'], name='Alpha 100%', task_id=task['id'])
    second = run(admin, own['id'], name='Alpha other', task_id=task['id'])
    third = run(admin, own['id'], name='Beta')
    run(admin, hidden['id'], name='Alpha hidden')
    assert admin.patch(f"/api/runs/{second['id']}", json={'status': 'completed'}).is_success
    engine = db.open_database(tmp_path)
    with engine.begin() as conn:
        conn.execute(db.runs.update().values(created_at='2026-01-01T00:00:00+00:00'))
    engine.dispose()
    params = {'project_id': own['id']}
    expected = sorted([first['id'], second['id'], third['id']], reverse=True)
    assert [row['id'] for row in admin.get('/api/runs', params=params).json()] == expected
    assert [admin.get('/api/runs', params={**params, 'limit': 1, 'offset': i}).json()[0]['id']
            for i in range(3)] == expected
    assert admin.get('/api/runs', params={**params, 'limit': 1, 'offset': 3}).json() == []
    assert [row['id'] for row in admin.get('/api/runs', params={**params, 'search': '%'}).json()] == [first['id']]
    assert [row['id'] for row in admin.get('/api/runs', params={**params, 'search': 'ALPHA', 'status': 'running'}).json()] == [first['id']]
    assert len(admin.get('/api/runs', params={**params, 'task_id': task['id']}).json()) == 2
    for query in ['limit=0', 'limit=1001', 'offset=-1', 'status=unknown']:
        assert admin.get('/api/runs?' + query).status_code == 422
    with TestClient(application) as viewer:
        posted(viewer, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], 'viewer'), 'filter-reader'))
        visible = viewer.get('/api/runs', params={'search': 'alpha', 'limit': 1}).json()
        assert len(visible) == 1 and visible[0]['project_id'] == own['id']
        assert viewer.get('/api/runs', params={'project_id': hidden['id'], 'limit': 1}).status_code == 404
        assert viewer.get('/api/runs', params={'task_id': '00000000-0000-0000-0000-000000000000'}).json() == []


def test_related_run_family_includes_off_page_ancestors_siblings_and_descendants(collaboration):
    admin, application = collaboration
    own, hidden = project(admin), project(admin)
    first = run(admin, own['id'], name='Root')
    child = run(admin, own['id'], parent_run_id=first['id'])
    sibling = run(admin, own['id'], parent_run_id=first['id'])
    descendant = run(admin, own['id'], parent_run_id=child['id'])
    run(admin, own['id'], name='Unrelated')
    secret = run(admin, hidden['id'])
    family = {first['id'], child['id'], sibling['id'], descendant['id']}
    url = f"/api/runs/{child['id']}/related"
    pages = [admin.get(url, params={'limit': 1, 'offset': i}).json() for i in range(5)]
    assert {page[0]['id'] for page in pages[:4]} == family
    assert pages[4] == []
    task = posted(admin, '/api/tasks', {'project_id': own['id'], 'title': 'Task'})
    assigned = run(admin, own['id'], task_id=task['id'])
    separate = run(admin, own['id'], task_id=task['id'])
    rerun = run(admin, own['id'], parent_run_id=assigned['id'])
    assert {row['id'] for row in admin.get(f"/api/runs/{assigned['id']}/related").json()} == {
        assigned['id'], separate['id'], rerun['id'],
    }
    with TestClient(application) as viewer:
        posted(viewer, '/api/auth/accept-invite', acceptance(invite(admin, own['id'], 'viewer'), 'family-reader'))
        assert {row['id'] for row in viewer.get(url).json()} == family
        assert viewer.get(f"/api/runs/{secret['id']}/related").status_code == 404
    assert admin.get(url + '?limit=1001').status_code == 422
    assert admin.get(url + '?offset=-1').status_code == 422


def test_metric_point_revision_and_heartbeat_roll_back_together(client, tmp_path, monkeypatch):
    from workbench import runs
    item = run(client, project(client)['id'])
    log(client, item['id'], [(0, 1)])
    before = curve(client, item['id'])
    old_run = client.get(f"/api/runs/{item['id']}").json()
    def interrupted(*args):
        raise RuntimeError('Interrupted after point insertion')
    monkeypatch.setattr(runs, 'run_changed', interrupted)
    with pytest.raises(RuntimeError, match='Interrupted after point insertion'):
        log(client, item['id'], [(0, 9), (1, 2)])
    assert curve(client, item['id']) == before
    assert client.get(f"/api/runs/{item['id']}").json() == old_run
    assert client.get(f"/api/runs/{item['id']}/metrics").json() == [{'name': 'loss', 'step': 0, 'value': 1}]
    engine = db.open_database(tmp_path)
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(db.metric_point_versions)) == 1
    engine.dispose()
