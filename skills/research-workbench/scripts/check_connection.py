"""Check project-token connectivity without changing server data."""

import argparse
import json
from pathlib import Path
import sys

import httpx
from research_workbench import Client, WorkbenchError
from workbench_config import load_environment


def _local_manifest():
    path = Path(__file__).resolve().parents[1] / 'skill-manifest.json'
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-id')
    args = parser.parse_args()
    try:
        configured_project = load_environment()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    project_id = args.project_id or configured_project
    try:
        with Client.from_env() as client:
            projects = client.projects()
            output = {'projects': [{'id': p['id'], 'name': p['name']} for p in projects]}
            if project_id:
                if not any(p['id'] == project_id for p in projects):
                    print('指定项目不在当前 Token 的可见范围内。', file=sys.stderr)
                    return 1
                tasks = client.tasks(project_id)
                output['tasks'] = [
                    {key: task[key] for key in ('id', 'title', 'status', 'budget_usd', 'due_at')}
                    for task in tasks
                ]
            try:
                if hasattr(client, 'skill_version'):
                    remote = client.skill_version()
                    local = _local_manifest()
                    if isinstance(remote, dict) and remote.get('content_sha256') != local.get('content_sha256'):
                        output['skill_update'] = {
                            'available': True,
                            'local_version': local.get('sdk_version'),
                            'remote_version': remote.get('sdk_version'),
                            'hint': '运行 scripts/update_skill.py 即可在保留 workbench-config.json 的前提下更新 Skill 与 SDK。',
                        }
            except (WorkbenchError, httpx.HTTPError, AttributeError):
                pass
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0
    except ValueError:
        print('请在运行环境配置 WORKBENCH_URL 和 WORKBENCH_TOKEN。', file=sys.stderr)
    except WorkbenchError as exc:
        print(f'工作台返回 HTTP {exc.status_code}；请检查项目 Token 的有效期和权限。', file=sys.stderr)
    except httpx.HTTPError:
        print('连接失败；请检查网站地址、网络和证书信任。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
