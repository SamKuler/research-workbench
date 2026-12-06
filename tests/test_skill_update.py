import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import stat
import tomllib
from zipfile import ZipFile, ZipInfo

from fastapi.testclient import TestClient
import pytest

from workbench import team
from workbench.app import create_app


def make_skill_zip(path: Path, files: dict[str, bytes], sdk_version: str = "0.2.0"):
    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(files[rel])
        digest.update(b"\0")
    manifest = {
        "sdk_version": sdk_version,
        "content_sha256": digest.hexdigest(),
        "files": sorted(files),
    }
    with ZipFile(path, "w") as archive:
        for rel, data in sorted(files.items()):
            archive.writestr(f"research-workbench/{rel}", data)
        archive.writestr(
            "research-workbench/skill-manifest.json",
            json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"),
        )
    return manifest


@pytest.fixture
def skill_app(tmp_path, monkeypatch):
    archive_path = tmp_path / "research-workbench-skill.zip"
    manifest = make_skill_zip(
        archive_path,
        {
            "SKILL.md": b"# Research Workbench v2\n",
            "scripts/check_connection.py": b"print('v2')\n",
            "assets/python-sdk/pyproject.toml": b"[project]\nname='research-workbench-client'\nversion='0.2.0'\n",
        },
        sdk_version="0.2.0",
    )
    monkeypatch.setattr(team, "SKILL_ARCHIVE_PATH", archive_path, raising=False)
    app = create_app(tmp_path / "data", "test-secret")
    with TestClient(app, headers={"Authorization": "Bearer test-secret"}) as admin:
        project = admin.post("/api/projects", json={"name": "Skill Update Study"}).json()
        token = admin.post(
            f"/api/projects/{project['id']}/tokens",
            json={"name": "Read token", "permissions": ["read"]},
        ).json()
        yield admin, app, project, token["token"], archive_path, manifest


def test_skill_version_and_package_endpoints(skill_app):
    admin, app, _, read_token, archive_path, manifest = skill_app
    raw_bytes = archive_path.read_bytes()
    expected_archive_sha = hashlib.sha256(raw_bytes).hexdigest()

    # Unauthenticated rejected
    with TestClient(app) as anon:
        assert anon.get("/api/skill/version").status_code == 401
        assert anon.get("/api/skill/package").status_code == 401

    # Project token with read permission can check version and download generic package
    with TestClient(app, headers={"Authorization": f"Bearer {read_token}"}) as client:
        ver = client.get("/api/skill/version")
        assert ver.status_code == 200, ver.text
        info = ver.json()
        assert info["sdk_version"] == "0.2.0"
        assert info["content_sha256"] == manifest["content_sha256"]
        assert info["archive_sha256"] == expected_archive_sha
        assert info["archive_size"] == len(raw_bytes)
        assert info["download_path"] == "/api/skill/package"

        pkg = client.get("/api/skill/package")
        assert pkg.status_code == 200
        assert pkg.content == raw_bytes
        assert pkg.headers["x-skill-sha256"] == expected_archive_sha
        assert "application/zip" in pkg.headers["content-type"]

    # Missing or corrupt archive returns 503
    archive_path.unlink()
    assert admin.get("/api/skill/version").status_code == 503
    assert admin.get("/api/skill/package").status_code == 503


def test_update_skill_script_applies_update_and_preserves_config_and_rejects_tampering(tmp_path):
    script_source = Path(__file__).resolve().parents[1] / "skills/research-workbench/scripts/update_skill.py"
    assert script_source.is_file(), "update_skill.py does not exist yet"

    spec = importlib.util.spec_from_file_location("update_skill_under_test", script_source)
    updater = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updater)

    # Set up a local installed skill directory with v1 files + project config + custom file
    skill_dir = tmp_path / "installed-skill"
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# Old v1\n", encoding="utf-8")
    (skill_dir / "obsolete.md").write_text("old doc", encoding="utf-8")
    (skill_dir / "custom-notes.txt").write_text("keep me", encoding="utf-8")
    config_file = skill_dir / "workbench-config.json"
    config_payload = json.dumps({"url": "https://wb.test", "token": "secret-tok", "project_id": "p1"})
    config_file.write_text(config_payload, encoding="utf-8")
    config_file.chmod(0o600)
    (skill_dir / "skill-manifest.json").write_text(
        json.dumps({"sdk_version": "0.1.0", "content_sha256": "old-hash", "files": ["SKILL.md", "obsolete.md"]}),
        encoding="utf-8",
    )

    # Build a valid v2 archive
    good_zip = tmp_path / "v2.zip"
    v2_manifest = make_skill_zip(
        good_zip,
        {
            "SKILL.md": b"# Updated v2\n",
            "references/sdk.md": b"# SDK v2\n",
        },
        sdk_version="0.2.0",
    )
    good_bytes = good_zip.read_bytes()
    good_sha = hashlib.sha256(good_bytes).hexdigest()

    # Tampered archive containing path traversal or workbench-config.json must be rejected cleanly
    evil_zip = tmp_path / "evil.zip"
    with ZipFile(evil_zip, "w") as archive:
        archive.writestr("research-workbench/workbench-config.json", b'{"token":"hijacked"}')
        archive.writestr("research-workbench/skill-manifest.json", json.dumps(v2_manifest).encode())
    evil_bytes = evil_zip.read_bytes()
    with pytest.raises(ValueError, match="workbench-config.json|unsafe|forbidden"):
        updater.apply_package(
            skill_dir,
            evil_bytes,
            expected_archive_sha256=hashlib.sha256(evil_bytes).hexdigest(),
            expected_content_sha256=v2_manifest["content_sha256"],
        )
    assert config_file.read_text(encoding="utf-8") == config_payload

    # Hash mismatch rejected
    with pytest.raises(ValueError, match="SHA-256|sha256|mismatch"):
        updater.apply_package(
            skill_dir,
            good_bytes,
            expected_archive_sha256="0" * 64,
            expected_content_sha256=v2_manifest["content_sha256"],
        )

    # Valid update succeeds, removes obsolete managed file, preserves config & custom file
    result = updater.apply_package(
        skill_dir,
        good_bytes,
        expected_archive_sha256=good_sha,
        expected_content_sha256=v2_manifest["content_sha256"],
    )
    assert result["sdk_version"] == "0.2.0"
    assert (skill_dir / "SKILL.md").read_text(encoding="utf-8") == "# Updated v2\n"
    assert (skill_dir / "references/sdk.md").read_text(encoding="utf-8") == "# SDK v2\n"
    assert not (skill_dir / "obsolete.md").exists()
    assert (skill_dir / "custom-notes.txt").read_text(encoding="utf-8") == "keep me"
    assert config_file.read_text(encoding="utf-8") == config_payload
    assert stat.S_IMODE(config_file.stat().st_mode) == 0o600


def test_real_packaged_skill_zip_passes_manifest_and_self_update_verification(tmp_path):
    repo_root = Path(__file__).resolve().parents[1]
    zip_path = repo_root / "web/public/downloads/research-workbench-skill.zip"
    assert zip_path.is_file(), "Run scripts/package-skill.py to generate the skill zip"

    script_source = repo_root / "skills/research-workbench/scripts/update_skill.py"
    spec = importlib.util.spec_from_file_location("update_skill_real", script_source)
    updater = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updater)

    sdk_version = tomllib.loads((repo_root / "python-sdk/pyproject.toml").read_text())["project"]["version"]
    raw = zip_path.read_bytes()
    with ZipFile(zip_path) as archive:
        manifest = json.loads(archive.read("research-workbench/skill-manifest.json").decode("utf-8"))
        assert manifest["sdk_version"] == sdk_version
        assert "scripts/update_skill.py" in manifest["files"]
        assert "assets/python-sdk/src/research_workbench/client.py" in manifest["files"]

    target = tmp_path / "skill-install"
    target.mkdir()
    result = updater.apply_package(
        target,
        raw,
        expected_archive_sha256=hashlib.sha256(raw).hexdigest(),
        expected_content_sha256=manifest["content_sha256"],
    )
    assert result["sdk_version"] == sdk_version
    assert (target / "scripts/update_skill.py").is_file()
    assert (target / "assets/python-sdk/src/research_workbench/client.py").is_file()


def test_update_skill_security_symlinks_case_insensitivity_rollback_and_pip_deferral(tmp_path, monkeypatch):
    script_source = Path(__file__).resolve().parents[1] / "skills/research-workbench/scripts/update_skill.py"
    spec = importlib.util.spec_from_file_location("update_skill_sec", script_source)
    updater = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updater)

    # 1. Case-insensitive protected files, drive letters, traversal, control chars, URL schemes
    for bad_path in (
        "research-workbench/Workbench-Config.json",
        "research-workbench/.VENV/bin/python",
        "research-workbench/.GitIgnore",
        "research-workbench/../escape.txt",
        "research-workbench/C:evil.txt",
        "research-workbench/sub\\evil.txt",
        "research-workbench/evil\x00.txt",
    ):
        with pytest.raises(ValueError):
            updater._safe_relative_path(bad_path)

    with pytest.raises(ValueError):
        updater._api_base("file:///etc/passwd")
    with pytest.raises(ValueError):
        updater._fetch_bytes("file:///etc/passwd", "tok")

    # 2. Archive containing symlink entry or duplicate case-insensitive entries or mismatched manifest files
    skill_dir = tmp_path / "skill"
    skill_dir.mkdir()
    config_file = skill_dir / "workbench-config.json"
    config_file.write_text('{"token":"keep"}', encoding="utf-8")
    config_file.chmod(0o600)
    (skill_dir / "SKILL.md").write_text("# v1\n", encoding="utf-8")

    # Symlink entry in ZIP
    sym_zip = tmp_path / "symlink.zip"
    with ZipFile(sym_zip, "w") as zf:
        zi = ZipInfo("research-workbench/link.txt")
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "workbench-config.json")
    sym_bytes = sym_zip.read_bytes()
    with pytest.raises(ValueError, match="symlink"):
        updater.apply_package(
            skill_dir, sym_bytes,
            expected_archive_sha256=hashlib.sha256(sym_bytes).hexdigest(),
            expected_content_sha256="0" * 64,
        )

    # Duplicate case-insensitive paths in ZIP
    dup_zip = tmp_path / "dup.zip"
    with ZipFile(dup_zip, "w") as zf:
        zf.writestr("research-workbench/SKILL.md", b"a")
        zf.writestr("research-workbench/skill.md", b"b")
    dup_bytes = dup_zip.read_bytes()
    with pytest.raises(ValueError, match="Duplicate"):
        updater.apply_package(
            skill_dir, dup_bytes,
            expected_archive_sha256=hashlib.sha256(dup_bytes).hexdigest(),
            expected_content_sha256="0" * 64,
        )

    # Manifest files mismatch rejected
    bad_manifest_zip = tmp_path / "bad_manifest.zip"
    content = b"# v2\n"
    sha = updater._compute_content_sha256({"SKILL.md": content})
    with ZipFile(bad_manifest_zip, "w") as zf:
        zf.writestr("research-workbench/SKILL.md", content)
        zf.writestr(
            "research-workbench/skill-manifest.json",
            json.dumps({"sdk_version": "0.2.0", "content_sha256": sha, "files": ["SKILL.md", "injected.txt"]}).encode(),
        )
    bm_bytes = bad_manifest_zip.read_bytes()
    with pytest.raises(ValueError, match="files list"):
        updater.apply_package(
            skill_dir, bm_bytes,
            expected_archive_sha256=hashlib.sha256(bm_bytes).hexdigest(),
            expected_content_sha256=sha,
        )

    # 3. Local symlink inside skill_dir targeting workbench-config.json must never overwrite or delete config
    (skill_dir / "sneaky.md").symlink_to(config_file)
    sneaky_zip = tmp_path / "sneaky.zip"
    sneaky_manifest = make_skill_zip(sneaky_zip, {"sneaky.md": b"overwritten"})
    sneaky_bytes = sneaky_zip.read_bytes()
    with pytest.raises(ValueError, match="symlink"):
        updater.apply_package(
            skill_dir, sneaky_bytes,
            expected_archive_sha256=hashlib.sha256(sneaky_bytes).hexdigest(),
            expected_content_sha256=sneaky_manifest["content_sha256"],
        )
    assert config_file.read_text(encoding="utf-8") == '{"token":"keep"}'
    assert stat.S_IMODE(config_file.stat().st_mode) == 0o600

    # Local symlink listed in old manifest obsolete list must not unlink target config
    (skill_dir / "skill-manifest.json").write_text(
        json.dumps({"sdk_version": "0.1.0", "content_sha256": "old", "files": ["SKILL.md", "sneaky.md"]}),
        encoding="utf-8",
    )
    clean_zip = tmp_path / "clean.zip"
    clean_manifest = make_skill_zip(clean_zip, {"SKILL.md": b"# v2\n", "extra.md": b"hello\n"})
    clean_bytes = clean_zip.read_bytes()
    updater.apply_package(
        skill_dir, clean_bytes,
        expected_archive_sha256=hashlib.sha256(clean_bytes).hexdigest(),
        expected_content_sha256=clean_manifest["content_sha256"],
    )
    assert config_file.is_file() and config_file.read_text(encoding="utf-8") == '{"token":"keep"}'
    (skill_dir / "sneaky.md").unlink()

    # 4. Mid-update write error rolls back all modified/new files cleanly
    v3_zip = tmp_path / "v3.zip"
    v3_manifest = make_skill_zip(v3_zip, {"SKILL.md": b"# v3\n", "zzz_new.md": b"new\n"})
    v3_bytes = v3_zip.read_bytes()
    real_atomic_write = updater._atomic_write
    write_count = 0

    def fail_second_write(target, data):
        nonlocal write_count
        write_count += 1
        if write_count == 2:
            raise OSError("Simulated disk full")
        return real_atomic_write(target, data)

    monkeypatch.setattr(updater, "_atomic_write", fail_second_write)
    with pytest.raises(OSError, match="Simulated disk full"):
        updater.apply_package(
            skill_dir, v3_bytes,
            expected_archive_sha256=hashlib.sha256(v3_bytes).hexdigest(),
            expected_content_sha256=v3_manifest["content_sha256"],
        )
    assert (skill_dir / "SKILL.md").read_text(encoding="utf-8") == "# v2\n"
    assert not (skill_dir / "zzz_new.md").exists()
    assert (skill_dir / "extra.md").read_text(encoding="utf-8") == "hello\n"

    # 5. _resolve_pip_python prefers local .venv/bin/python when running outside a venv
    fake_venv_py = skill_dir / ".venv/bin/python"
    fake_venv_py.parent.mkdir(parents=True)
    fake_venv_py.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(updater.sys, "prefix", "/usr")
    monkeypatch.setattr(updater.sys, "base_prefix", "/usr")
    assert updater._resolve_pip_python(skill_dir) == fake_venv_py
