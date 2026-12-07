"""Check and apply verified updates for this Research Workbench skill directory."""

from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

PREFIX = 'research-workbench/'
MANIFEST_NAME = 'skill-manifest.json'
PROTECTED_TOP_LEVEL = frozenset({'workbench-config.json', '.venv', '.gitignore'})


def _redact(text: str, token: str) -> str:
    return text.replace(token, '[redacted]') if token else text


def _safe_relative_path(raw_name: str) -> PurePosixPath:
    if (
        not isinstance(raw_name, str)
        or '\\' in raw_name
        or ':' in raw_name
        or any(ord(ch) < 32 for ch in raw_name)
        or not raw_name.startswith(PREFIX)
    ):
        raise ValueError(f'Unsafe archive member path: {raw_name}')
    rel_text = raw_name[len(PREFIX):]
    if not rel_text or rel_text.startswith('/'):
        raise ValueError(f'Unsafe archive member path: {raw_name}')
    rel = PurePosixPath(rel_text)
    if rel.is_absolute() or any(part in ('', '.', '..') for part in rel.parts):
        raise ValueError(f'Unsafe archive member path: {raw_name}')
    if rel.parts[0].lower() in PROTECTED_TOP_LEVEL:
        raise ValueError(f'Archive member targets forbidden protected path: {rel.as_posix()}')
    return rel


def _compute_content_sha256(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(rel.encode('utf-8'))
        digest.update(b'\0')
        digest.update(files[rel])
        digest.update(b'\0')
    return digest.hexdigest()


def read_local_manifest(skill_dir: Path) -> dict | None:
    path = skill_dir / MANIFEST_NAME
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _atomic_write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        temp_path = Path(handle.name)
        handle.write(data)
    try:
        temp_path.chmod(0o644)
        temp_path.replace(target)
    finally:
        temp_path.unlink(missing_ok=True)


def _validate_target_path(skill_dir: Path, resolved_root: Path, rel: PurePosixPath, *, allow_missing_parent: bool) -> Path:
    current = skill_dir
    for idx, part in enumerate(rel.parts):
        current = current / part
        if current.is_symlink():
            raise ValueError(f'Refusing to traverse or overwrite symlink: {rel.as_posix()}')
        if idx < len(rel.parts) - 1:
            if current.exists() and not current.is_dir():
                raise ValueError(f'Path parent is not a directory: {rel.as_posix()}')
        elif current.exists() and current.is_dir():
            raise ValueError(f'Target path is an existing directory: {rel.as_posix()}')

    if current.parent.exists() or not allow_missing_parent:
        parent_resolved = current.parent.resolve()
    else:
        parent_resolved = (resolved_root / rel.parent.as_posix()).resolve()
    destination = parent_resolved / current.name
    if resolved_root not in destination.parents:
        raise ValueError(f'Unsafe target path outside skill directory: {rel.as_posix()}')
    if destination.relative_to(resolved_root).parts[0].lower() in PROTECTED_TOP_LEVEL:
        raise ValueError(f'Target path resolves into protected area: {rel.as_posix()}')
    return current


def _validate_manifest_target(skill_dir: Path, resolved_root: Path) -> Path:
    target = skill_dir / MANIFEST_NAME
    if target.is_symlink() or target.is_dir():
        raise ValueError(f'Unsafe local manifest path: {MANIFEST_NAME}')
    resolved = target.parent.resolve() / target.name
    if resolved.parent != resolved_root:
        raise ValueError(f'Unsafe local manifest path: {MANIFEST_NAME}')
    return target


def _apply_package_internal(
    skill_dir: Path,
    archive_bytes: bytes,
    *,
    expected_archive_sha256: str,
    expected_content_sha256: str,
    write_manifest: bool = True,
) -> tuple[dict, bytes]:
    actual_archive_sha = hashlib.sha256(archive_bytes).hexdigest()
    if actual_archive_sha != expected_archive_sha256:
        raise ValueError('Downloaded skill archive SHA-256 mismatch; aborting update.')

    try:
        with ZipFile(BytesIO(archive_bytes)) as archive:
            manifest_raw: bytes | None = None
            extracted: dict[str, bytes] = {}
            seen_lower: set[str] = set()
            for info in archive.infolist():
                if info.is_dir():
                    continue
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError(f'Unsafe symlink in archive: {info.filename}')
                rel = _safe_relative_path(info.filename)
                key = rel.as_posix()
                lower_key = key.lower()
                if lower_key in seen_lower:
                    raise ValueError(f'Duplicate archive member path: {key}')
                seen_lower.add(lower_key)
                data = archive.read(info)
                if lower_key == MANIFEST_NAME:
                    manifest_raw = data
                else:
                    extracted[key] = data
    except BadZipFile as exc:
        raise ValueError('Downloaded skill archive is not a valid ZIP file.') from exc

    if manifest_raw is None:
        raise ValueError('Downloaded skill archive is missing skill-manifest.json.')
    try:
        new_manifest = json.loads(manifest_raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError('Downloaded skill-manifest.json is invalid JSON.') from exc
    if not isinstance(new_manifest, dict):
        raise ValueError('Downloaded skill-manifest.json must be a JSON object.')

    manifest_files = new_manifest.get('files')
    expected_files = sorted(extracted)
    if not isinstance(manifest_files, list) or not all(isinstance(item, str) for item in manifest_files):
        raise ValueError('Downloaded skill-manifest.json has an invalid files list.')
    if sorted(manifest_files) != expected_files or len(manifest_files) != len(expected_files):
        raise ValueError('Downloaded skill-manifest.json files list does not match archive contents.')

    computed_sha = _compute_content_sha256(extracted)
    if new_manifest.get('content_sha256') != computed_sha or computed_sha != expected_content_sha256:
        raise ValueError('Skill content SHA-256 mismatch; aborting update.')

    resolved_root = skill_dir.resolve()
    manifest_target = _validate_manifest_target(skill_dir, resolved_root)

    # Pre-validate every destination before modifying any file on disk.
    write_plan: list[tuple[Path, bytes]] = []
    for rel_str, data in sorted(extracted.items()):
        rel = PurePosixPath(rel_str)
        target = _validate_target_path(skill_dir, resolved_root, rel, allow_missing_parent=True)
        write_plan.append((target, data))

    old_manifest = read_local_manifest(skill_dir) or {}
    raw_old_files = old_manifest.get('files')
    old_files = {item for item in raw_old_files if isinstance(item, str)} if isinstance(raw_old_files, list) else set()
    new_files_lower = {item.lower() for item in extracted}

    remove_plan: list[Path] = []
    for obsolete in sorted(old_files):
        if obsolete.lower() in new_files_lower:
            continue
        try:
            rel = _safe_relative_path(PREFIX + obsolete)
            target = _validate_target_path(skill_dir, resolved_root, rel, allow_missing_parent=False)
        except ValueError:
            continue
        if target.is_file() and not target.is_symlink():
            remove_plan.append(target)

    # Capture original file contents so partial write/delete errors roll back cleanly.
    backups: dict[Path, bytes | None] = {}
    for target, _ in write_plan:
        backups[target] = target.read_bytes() if target.is_file() else None
    for target in remove_plan:
        if target not in backups:
            backups[target] = target.read_bytes()
    if write_manifest:
        backups[manifest_target] = manifest_target.read_bytes() if manifest_target.is_file() else None

    try:
        for target, data in write_plan:
            _atomic_write(target, data)
        for target in remove_plan:
            target.unlink(missing_ok=True)
        if write_manifest:
            _atomic_write(manifest_target, manifest_raw)
    except Exception:
        for target, original in backups.items():
            try:
                if original is None:
                    target.unlink(missing_ok=True)
                else:
                    _atomic_write(target, original)
            except OSError:
                pass
        raise

    summary = {
        'sdk_version': str(new_manifest.get('sdk_version', '0.0.0')),
        'content_sha256': computed_sha,
        'updated_files': len(extracted),
        'removed_files': len(remove_plan),
    }
    return summary, manifest_raw


def apply_package(
    skill_dir: Path,
    archive_bytes: bytes,
    *,
    expected_archive_sha256: str,
    expected_content_sha256: str,
) -> dict:
    summary, _ = _apply_package_internal(
        skill_dir,
        archive_bytes,
        expected_archive_sha256=expected_archive_sha256,
        expected_content_sha256=expected_content_sha256,
        write_manifest=True,
    )
    return summary


def _api_base(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('WORKBENCH_URL 必须是有效的 http:// 或 https:// 地址。')
    url = raw_url.rstrip('/')
    return url if url.endswith('/api') else f'{url}/api'


def _fetch_bytes(url: str, token: str, timeout: float = 60.0) -> bytes:
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('请求地址必须使用 http:// 或 https:// 协议。')
    request = Request(url, headers={'Authorization': f'Bearer {token}'}, method='GET')
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def _resolve_pip_python(skill_dir: Path) -> Path:
    if sys.prefix != sys.base_prefix:
        return Path(sys.executable)
    for candidate in (
        skill_dir / '.venv' / 'bin' / 'python',
        skill_dir / '.venv' / 'Scripts' / 'python.exe',
    ):
        if candidate.is_file():
            return candidate
    return Path(sys.executable)


def _reinstall_sdk(skill_dir: Path, sdk_path: Path, *, upgrade_deps: bool) -> subprocess.CompletedProcess[str]:
    python_bin = str(_resolve_pip_python(skill_dir))
    if upgrade_deps:
        return subprocess.run(
            [python_bin, '-m', 'pip', 'install', str(sdk_path)],
            capture_output=True,
            text=True,
        )
    # Prefer offline-friendly --no-build-isolation when build backend is already available;
    # fall back to isolated build if hatchling is absent in the target environment.
    offline_cmd = [
        python_bin, '-m', 'pip', 'install', '--no-deps', '--no-build-isolation', '--force-reinstall', str(sdk_path),
    ]
    proc = subprocess.run(offline_cmd, capture_output=True, text=True)
    if proc.returncode == 0:
        return proc
    output = f'{proc.stderr}\n{proc.stdout}'
    if 'hatchling' in output or 'Cannot import' in output or 'No module named' in output:
        return subprocess.run(
            [python_bin, '-m', 'pip', 'install', '--no-deps', '--force-reinstall', str(sdk_path)],
            capture_output=True,
            text=True,
        )
    return proc


def main() -> int:
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from workbench_config import load_environment

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Only check whether a newer skill version is available.')
    parser.add_argument('--force', action='store_true', help='Reinstall even when local and server hashes match.')
    parser.add_argument('--skip-pip', action='store_true', help='Skip reinstalling assets/python-sdk into the active Python environment.')
    parser.add_argument('--upgrade-deps', action='store_true', help='Allow pip to resolve dependencies instead of --no-deps.')
    args = parser.parse_args()

    try:
        load_environment()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1

    base_url = os.environ.get('WORKBENCH_URL', '').strip()
    token = os.environ.get('WORKBENCH_TOKEN', '').strip()
    if not base_url or not token:
        print('请在运行环境配置 WORKBENCH_URL 和 WORKBENCH_TOKEN，或使用项目专属包中的 workbench-config.json。', file=sys.stderr)
        return 1

    skill_dir = Path(__file__).resolve().parents[1]
    local_manifest = read_local_manifest(skill_dir) or {}
    local_sha = local_manifest.get('content_sha256')
    local_version = local_manifest.get('sdk_version')

    try:
        api_base = _api_base(base_url)
        remote = json.loads(_fetch_bytes(f'{api_base}/skill/version', token).decode('utf-8'))
        if not isinstance(remote, dict):
            raise ValueError('服务端返回的 Skill 版本信息格式无效。')
        remote_sha = remote.get('content_sha256')
        update_available = local_sha != remote_sha
        if args.check:
            print(json.dumps({
                'update_available': update_available,
                'local_version': local_version,
                'remote_version': remote.get('sdk_version'),
                'local_sha256': local_sha,
                'remote_sha256': remote_sha,
            }, ensure_ascii=False, indent=2))
            return 0
        if not update_available and not args.force:
            print(json.dumps({
                'status': 'up_to_date',
                'sdk_version': remote.get('sdk_version'),
                'content_sha256': local_sha,
            }, ensure_ascii=False, indent=2))
            return 0

        package_bytes = _fetch_bytes(f'{api_base}/skill/package', token)
        sdk_path = skill_dir / 'assets/python-sdk'
        defer_manifest = not args.skip_pip
        applied, manifest_raw = _apply_package_internal(
            skill_dir,
            package_bytes,
            expected_archive_sha256=str(remote['archive_sha256']),
            expected_content_sha256=str(remote['content_sha256']),
            write_manifest=not defer_manifest,
        )
    except HTTPError as exc:
        print(f'服务端返回 HTTP {exc.code}，请检查凭据或服务端是否已构建 Skill 包。', file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError, KeyError, TypeError) as exc:
        print(_redact(f'更新 Skill 失败：{exc}', token), file=sys.stderr)
        return 1

    pip_reinstalled = False
    if not args.skip_pip and sdk_path.is_dir():
        proc = _reinstall_sdk(skill_dir, sdk_path, upgrade_deps=args.upgrade_deps)
        if proc.returncode != 0:
            detail = _redact((proc.stderr or proc.stdout).strip(), token)
            print(f'Skill 文件已更新，但重装本地 Python SDK 失败（未更新 skill-manifest.json，修复环境后重新运行即可重试）：{detail}', file=sys.stderr)
            return 1
        pip_reinstalled = True

    if defer_manifest:
        try:
            manifest_target = _validate_manifest_target(skill_dir, skill_dir.resolve())
            _atomic_write(manifest_target, manifest_raw)
        except (OSError, ValueError) as exc:
            print(_redact(f'写入 skill-manifest.json 失败：{exc}', token), file=sys.stderr)
            return 1

    print(json.dumps({
        'status': 'updated',
        **applied,
        'pip_reinstalled': pip_reinstalled,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
