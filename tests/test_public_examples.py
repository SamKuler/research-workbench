"""Verify the synthetic seed against the application API."""

import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from workbench.app import create_app


def test_demo_seed_reuses_project_and_preserves_existing_material(tmp_path):
    path = Path(__file__).resolve().parents[1] / 'examples/seed_demo.py'
    spec = importlib.util.spec_from_file_location('seed_demo', path)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    application = create_app(tmp_path, 'synthetic-seed-token')
    with TestClient(application, base_url='http://testserver/api/',
                    headers={'Authorization': 'Bearer synthetic-seed-token'}) as client:
        first = demo.seed_demo(client, 'Synthetic demo')
        documents = client.get('documents', params={'project_id': first['id']}).json()
        assert len(documents) == 1
        document = client.get(f"documents/{documents[0]['id']}").json()
        modified = {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [
            {'type': 'text', 'text': 'Edited demonstration notes'},
        ]}]}
        response = client.put(f"documents/{document['id']}", json={
            'version': document['version'], 'content': modified,
        })
        assert response.status_code == 200, response.text
        second = demo.seed_demo(client, 'Synthetic demo')
        assert first['id'] == second['id']
        assert len(client.get('projects').json()) == 1
        tasks = client.get('tasks', params={'project_id': first['id']}).json()
        assert len(tasks) == 3
        assert all(task['status'] == 'todo' for task in tasks)
        documents = client.get('documents', params={'project_id': first['id']}).json()
        assert len(documents) == 1
        assert client.get(f"documents/{document['id']}").json()['content'] == modified
