"""Exercise source packaging against local runtime data and private integrations."""

import importlib.util
from pathlib import Path
import tarfile


def load_packager():
    path = Path(__file__).resolve().parents[1] / 'scripts/package-source.py'
    spec = importlib.util.spec_from_file_location('source_packager', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_source_archive_contains_build_inputs_and_excludes_private_files(tmp_path, monkeypatch):
    package = load_packager()
    monkeypatch.setattr(package, 'ROOT', tmp_path)
    public = tmp_path / 'web/public/source'
    monkeypatch.setattr(package, 'PUBLIC', public)
    output = public / 'workbench-source.tar.gz'
    monkeypatch.setattr(package, 'OUTPUT', output)
    for name in package.FILES:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('public source')
    private_files = [
        '.local/private-integrations/import_private.py',
        'examples/private_study.py', 'scripts/local_deployment.py',
        'src/data/run.json', 'config/production.json', 'env/account.json',
        '.local/research-fixtures/results.json', 'data/observations.json',
        'web/public/credentials.json',
        'skills/research-workbench/workbench-config.json',
        'skills/private-project/SKILL.md',
    ]
    for name in private_files:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('private material')
    (tmp_path / 'src/app.py').write_text('public application')
    (tmp_path / 'src/config').mkdir()
    (tmp_path / 'src/config/defaults.py').write_text('public application defaults')
    (tmp_path / 'src/linked.json').symlink_to(tmp_path / 'src/data/run.json')
    (tmp_path / 'src/linked').symlink_to(tmp_path / 'src/data', target_is_directory=True)
    package.main()
    with tarfile.open(output) as archive:
        members = {str(Path(name).relative_to('research-workbench')) for name in archive.getnames()}
        assert members == set(package.FILES) | {'src/app.py', 'src/config/defaults.py'}
        assert all(member.isfile() for member in archive.getmembers())
    first = output.read_bytes()
    package.main()
    assert output.read_bytes() == first
