"""Bundle the Workbench skill with the current Python SDK source."""

from pathlib import Path
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/research-workbench'
OUTPUT = ROOT / 'web/public/downloads/research-workbench-skill.zip'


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
    with tempfile.NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for source, relative in sorted(entries(), key=lambda item: str(item[1])):
                info = zipfile.ZipInfo(str(Path('research-workbench') / relative), (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, source.read_bytes())
        temporary.chmod(0o644)
        temporary.replace(OUTPUT)
    finally:
        temporary.unlink(missing_ok=True)
    print(OUTPUT.relative_to(ROOT))


if __name__ == '__main__':
    main()
