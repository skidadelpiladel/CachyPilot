"""Application identity and XDG-style paths."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "CachyPilot"
APP_SLUG = "cachypilot"
APP_TAGLINE = "System Maintenance Manager"

PACKAGE_ROOT = Path(__file__).resolve().parent
RESOURCE_ROOT = PACKAGE_ROOT / "ui" / "resources"


def _xdg_path(env_var: str, fallback: Path) -> Path:
    candidate = Path(os.environ.get(env_var, ""))
    return candidate if candidate.is_absolute() else fallback


def config_dir() -> Path:
    return _xdg_path("XDG_CONFIG_HOME", Path.home() / ".config") / APP_SLUG


def data_dir() -> Path:
    return _xdg_path("XDG_DATA_HOME", Path.home() / ".local" / "share") / APP_SLUG


def cache_dir() -> Path:
    return _xdg_path("XDG_CACHE_HOME", Path.home() / ".cache") / APP_SLUG


def database_path() -> Path:
    return data_dir() / "cachypilot.db"


def resource_path(*parts: str) -> Path:
    return RESOURCE_ROOT.joinpath(*parts)
