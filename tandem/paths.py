"""Where Tandem keeps things. Follows the XDG folders, so a test can move everything by changing the environment."""
from __future__ import annotations

import os
from pathlib import Path


def _base(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / fallback) / "tandem"


def config_dir() -> Path:
    return _base("XDG_CONFIG_HOME", ".config")


def state_dir() -> Path:
    return _base("XDG_STATE_HOME", ".local/state")


def cache_dir() -> Path:
    return _base("XDG_CACHE_HOME", ".cache")


def models_dir() -> Path:
    return Path(os.environ["TANDEM_MODELS"]) if os.environ.get("TANDEM_MODELS") else _base("XDG_DATA_HOME", ".local/share") / "models"


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/tandem-{os.getuid()}") / "tandem"


def socket_path() -> Path:
    return runtime_dir() / "control.sock"
