import os
from pathlib import Path


def data_directory(override=None):
    location = override if override is not None else os.environ.get("DATA_DIR", "data")
    return Path(location).expanduser().resolve()


def secure_cookie():
    return os.environ.get("WORKBENCH_SECURE_COOKIE", "").strip().lower() in {
        "1", "true", "yes", "on",
    }
