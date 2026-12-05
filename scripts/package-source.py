"""Generate the corresponding-source download served by the web frontend."""

import gzip
import os
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "web/public/source"
OUTPUT = PUBLIC / "workbench-source.tar.gz"
FILES = (
    ".dockerignore", ".env.example", ".gitignore", "Dockerfile", "compose.yaml",
    "LICENSE", "README.md", "THIRD_PARTY_NOTICES.md", "pyproject.toml", "uv.lock",
    "web/index.html", "web/package.json", "web/package-lock.json",
    "web/tsconfig.json", "web/vite.config.ts",
    "slide-editor/.eslintrc.cjs", "slide-editor/.gitignore", "slide-editor/LICENSE",
    "slide-editor/README.md", "slide-editor/README_zh.md", "slide-editor/UPSTREAM.md",
    "slide-editor/components.d.ts", "slide-editor/env.d.ts", "slide-editor/index.html",
    "slide-editor/package.json", "slide-editor/package-lock.json",
    "slide-editor/tsconfig.app.json", "slide-editor/tsconfig.json",
    "slide-editor/tsconfig.node.json", "slide-editor/vite.config.ts",
    "python-sdk/README.md", "python-sdk/pyproject.toml", "python-sdk/uv.lock",
    "examples/demo_experiment.py", "examples/general_results.py", "examples/seed_demo.py",
    "scripts/package-skill.py", "scripts/package-source.py",
)
TREES = (
    "src", "tests", "web/src", "web/tests", "web/public", "slide-editor/doc",
    "slide-editor/public", "slide-editor/src", "slide-editor/patches", "slide-editor/tests", "python-sdk/src",
    "python-sdk/tests", "skills/research-workbench",
)
SOURCE_SUFFIXES = {
    ".py", ".sh", ".md", ".txt", ".toml", ".json", ".yaml", ".yml", ".html",
    ".ts", ".js", ".cjs", ".mjs", ".vue", ".css", ".scss", ".ico", ".png",
    ".patch", ".svg", ".webp", ".jpg", ".jpeg", ".woff", ".woff2", ".ttf",
}
EXCLUDED_DIRS = {
    "data", "dist", "node_modules", "cache", "test-results", "playwright-report",
}
EXCLUDED_NAMES = {
    "admin-password", "access-token", "session-secret", "workbench-config.json",
    "credentials.json", "secrets.json",
}


def source_files():
    for relative in FILES:
        path = ROOT / relative
        if not path.is_file() or path.is_symlink():
            raise FileNotFoundError(path)
        yield path
    for relative in TREES:
        for directory, children, files in os.walk(ROOT / relative):
            folder = Path(directory)
            children[:] = [
                name for name in children
                if not name.startswith((".", "__")) and name not in EXCLUDED_DIRS
                and not (folder / name).is_symlink()
            ]
            for name in files:
                path = folder / name
                if (not name.startswith(".") and name not in EXCLUDED_NAMES
                        and path.suffix in SOURCE_SUFFIXES and not path.is_symlink()):
                    yield path


def normalize(info):
    info.uid = info.gid = info.mtime = 0
    info.uname = info.gname = ""
    info.mode = 0o755 if info.mode & 0o111 else 0o644
    return info


def main():
    PUBLIC.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PUBLIC, delete=False) as temporary:
        path = Path(temporary.name)
        try:
            with gzip.GzipFile(filename="", fileobj=temporary, mode="wb", mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode="w") as archive:
                    for member in sorted(set(source_files())):
                        relative = member.relative_to(ROOT)
                        archive.add(member, arcname=Path("research-workbench") / relative,
                                    recursive=False, filter=normalize)
            temporary.flush()
            path.chmod(0o644)
            path.replace(OUTPUT)
        finally:
            path.unlink(missing_ok=True)
    print(OUTPUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
