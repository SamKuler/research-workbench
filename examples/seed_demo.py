"""Create a synthetic demonstration project through the public API."""

import argparse
import os


TASKS = (
    ('准备样例', '检查合成输入及字段定义。'),
    ('上报样例', '使用 SDK 发布固定的合成记录、指标和图表。'),
    ('整理材料', '将合成结果插入文档和演示稿。'),
)


def seed_demo(client, name: str) -> dict:
    """Reuse a named demo project and add missing demonstration materials."""
    def request(method, path, **kwargs):
        response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()

    projects = request('GET', 'projects')
    project = next((item for item in projects if item['name'] == name), None)
    if project is None:
        project = request('POST', 'projects', json={
            'name': name,
            'description': '固定合成数据演示，用于体验任务、结果、文档与演示稿。',
        })
    project_id = project['id']
    tasks = request('GET', 'tasks', params={'project_id': project_id})
    titles = {task['title'] for task in tasks}
    for title, description in TASKS:
        if title not in titles:
            request('POST', 'tasks', json={
                'project_id': project_id, 'title': title, 'description': description,
                'status': 'todo', 'priority': 'p1',
            })
    documents = request('GET', 'documents', params={'project_id': project_id, 'kind': 'doc'})
    title = '合成演示说明'
    if not any(document['title'] == title for document in documents):
        request('POST', 'documents', json={
            'project_id': project_id, 'kind': 'doc', 'title': title,
            'content': {'type': 'doc', 'content': [
                {'type': 'heading', 'attrs': {'level': 1},
                 'content': [{'type': 'text', 'text': title}]},
                {'type': 'paragraph', 'content': [{'type': 'text', 'text':
                    '本项目使用固定的合成数据。通过任务列表安排操作，使用 SDK 上报结果，'
                    '再将指定版本的表格、图表和文字插入研究材料。'}]},
            ]},
        })
    return project


def main():
    import httpx

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', default='合成演示项目')
    args = parser.parse_args()
    url = os.environ['WORKBENCH_URL'].rstrip('/')
    if url.endswith('/api'):
        url = url[:-4]
    token = os.environ['WORKBENCH_TOKEN']
    with httpx.Client(base_url=url + '/api/',
                      headers={'Authorization': f'Bearer {token}'}, timeout=60) as client:
        project = seed_demo(client, args.name)
    print(f"Project ID: {project['id']}")
    print(f"{url}/projects/{project['id']}/overview")


if __name__ == '__main__':
    main()
