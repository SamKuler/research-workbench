"""Bundle the Workbench skill with the current Python SDK source and manifest."""

import hashlib
import json
from pathlib import Path
import re
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/research-workbench'
OUTPUT = ROOT / 'web/public/downloads/research-workbench-skill.zip'


def read_sdk_version() -> str:
    pyproject = (ROOT / 'python-sdk/pyproject.toml').read_text(encoding='utf-8')
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
    return match.group(1) if match else '0.0.0'


def entries():
    for path in SKILL.rglob('*'):
        if path.is_file() and not path.is_symlink() and path.suffix in {'.md', '.yaml', '.py'}:
            if not any(part.startswith(('.', '__')) for part in path.relative_to(SKILL).parts):
                yield path, path.relative_to(SKILL)
    sdk = ROOT / 'python-sdk'
    for relative in ('pyproject.toml', 'README.md', 'uv.lock'):
        yield sdk / relative, Path('assets/python-sdk') / relative
    for path in (sdk / 'src').rglob('*.py'):
        yield path, Path('assets/python-sdk') / path.relative_to(sdk)
    yield ROOT / 'LICENSE', Path('LICENSE')
    yield ROOT / 'LICENSE', Path('assets/python-sdk/LICENSE')


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    packaged = [(source, relative.as_posix(), source.read_bytes())
                for source, relative in sorted(entries(), key=lambda item: item[1].as_posix())]
    digest = hashlib.sha256()
    for _, rel, data in packaged:
        digest.update(rel.encode('utf-8'))
        digest.update(b'\0')
        digest.update(data)
        digest.update(b'\0')
    manifest = {
        'sdk_version': read_sdk_version(),
        'content_sha256': digest.hexdigest(),
        'files': [rel for _, rel, _ in packaged],
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode('utf-8')

    with tempfile.NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for _, rel, data in packaged:
                info = zipfile.ZipInfo(f'research-workbench/{rel}', (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
            manifest_info = zipfile.ZipInfo('research-workbench/skill-manifest.json', (2026, 1, 1, 0, 0, 0))
            manifest_info.compress_type = zipfile.ZIP_DEFLATED
            manifest_info.external_attr = 0o100644 << 16
            archive.writestr(manifest_info, manifest_bytes)
        temporary.chmod(0o644)
        temporary.replace(OUTPUT)
    finally:
        temporary.unlink(missing_ok=True)
    print(OUTPUT.relative_to(ROOT))


if __name__ == '__main__':
    main()
