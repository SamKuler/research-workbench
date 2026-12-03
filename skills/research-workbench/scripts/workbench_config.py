"""Load one complete connection profile without mixing credentials across hosts."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit


def load_environment():
    config_path = Path(__file__).resolve().parents[1] / 'workbench-config.json'
    if config_path.is_file():
        try:
            config = json.loads(config_path.read_text(encoding='utf-8'))
            values = [config[key] for key in ('url', 'token', 'project_id')]
            if not all(isinstance(value, str) and value.strip() for value in values):
                raise ValueError
            url = urlsplit(config['url'])
            if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password:
                raise ValueError
        except (ValueError, KeyError, TypeError, OSError):
            raise ValueError('项目连接配置无效，请重新下载接入包。') from None
        if os.name == 'posix':
            config_path.chmod(0o600)
        os.environ.update({
            'WORKBENCH_URL': config['url'],
            'WORKBENCH_TOKEN': config['token'],
            'WORKBENCH_PROJECT_ID': config['project_id'],
        })
    return os.environ.get('WORKBENCH_PROJECT_ID')
