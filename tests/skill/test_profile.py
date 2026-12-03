"""Exercise portable skill configuration without contacting a server."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

SOURCE = Path(__file__).resolve().parents[2] / 'skills/research-workbench/scripts'


def prepare(tmp_path, monkeypatch):
    scripts = tmp_path / 'scripts'
    shutil.copytree(SOURCE, scripts)
    spec = importlib.util.spec_from_file_location('profile_under_test', scripts / 'workbench_config.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for key in ('WORKBENCH_URL', 'WORKBENCH_TOKEN', 'WORKBENCH_PROJECT_ID'):
        monkeypatch.delenv(key, raising=False)
    return module


def test_bundle_profile_is_atomic_and_private(tmp_path, monkeypatch):
    module = prepare(tmp_path, monkeypatch)
    monkeypatch.setenv('WORKBENCH_URL', 'https://another.invalid')
    monkeypatch.setenv('WORKBENCH_TOKEN', 'different-token')
    profile = tmp_path / 'workbench-config.json'
    profile.write_text(json.dumps({'url':'https://workbench.example','token':'private-test','project_id':'project-a'}))
    profile.chmod(0o644)
    assert module.load_environment() == 'project-a'
    assert os.environ['WORKBENCH_URL'] == 'https://workbench.example'
    assert os.environ['WORKBENCH_TOKEN'] == 'private-test'
    if os.name == 'posix':
        assert profile.stat().st_mode & 0o777 == 0o600


def test_generic_bundle_preserves_environment(tmp_path, monkeypatch):
    module = prepare(tmp_path, monkeypatch)
    monkeypatch.setenv('WORKBENCH_TOKEN', 'existing')
    monkeypatch.setenv('WORKBENCH_PROJECT_ID', 'chosen-project')
    assert module.load_environment() == 'chosen-project'
    assert os.environ['WORKBENCH_TOKEN'] == 'existing'


def test_invalid_profile_stops_without_partial_credentials(tmp_path, monkeypatch):
    module = prepare(tmp_path, monkeypatch)
    (tmp_path / 'workbench-config.json').write_text(json.dumps({'url':'javascript:alert(1)','token':'private-test','project_id':'project-a'}))
    with pytest.raises(ValueError) as error:
        module.load_environment()
    assert 'private-test' not in str(error.value)
    assert 'WORKBENCH_TOKEN' not in os.environ


def test_runner_loads_config_and_forwards_script_arguments(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    (tmp_path / 'workbench-config.json').write_text(json.dumps({'url':'http://127.0.0.1:9999','token':'private-test','project_id':'project-a'}))
    output = tmp_path / 'output.json'
    script = tmp_path / 'experiment.py'
    script.write_text("import json,os,sys\nfrom pathlib import Path\nassert os.environ['WORKBENCH_TOKEN']=='private-test'\nPath(sys.argv[1]).write_text(json.dumps({'project':os.environ['WORKBENCH_PROJECT_ID'],'args':sys.argv[2:]}))\n")
    result = subprocess.run([sys.executable,str(tmp_path/'scripts/run_with_config.py'),str(script),str(output),'--rounds','5'],capture_output=True,text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text()) == {'project':'project-a','args':['--rounds','5']}
    assert 'private-test' not in result.stdout + result.stderr
