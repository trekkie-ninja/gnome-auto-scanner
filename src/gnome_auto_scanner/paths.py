"""XDG base directories used by gnome-auto-scanner."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "gnome-auto-scanner"


def _xdg(env_name: str, default: Path) -> Path:
    raw = os.environ.get(env_name)
    if raw:
        return Path(raw).expanduser()
    return default


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", Path.home() / ".config") / APP_NAME


def config_file() -> Path:
    return config_dir() / "config.toml"


def state_dir() -> Path:
    return _xdg("XDG_STATE_HOME", Path.home() / ".local" / "state") / APP_NAME


def log_file() -> Path:
    return state_dir() / "scanner.log"


def cache_dir() -> Path:
    return _xdg("XDG_CACHE_HOME", Path.home() / ".cache") / APP_NAME


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", Path.home() / ".local" / "share") / APP_NAME


def default_output_dir() -> Path:
    return Path.home() / "Nextcloud" / "scans"
