"""Terminal reporting, preserving the original CachyPilot banner."""

from __future__ import annotations

import sys
from typing import TextIO

from . import __version__
from .config import APP_NAME, APP_TAGLINE
from .system.info import SystemInfo, detect_system_info

BANNER_WIDTH = 24


def format_banner(info: SystemInfo | None = None, *, width: int = BANNER_WIDTH) -> str:
    """Render the startup banner as plain text."""
    system = info or detect_system_info()
    rule = "=" * width
    lines = [
        rule,
        APP_NAME.center(width),
        rule,
        APP_TAGLINE,
        f"Version: {__version__}",
        rule,
        f"Kernel: {system.kernel}",
        f"Hostname: {system.hostname}",
        f"Architecture: {system.architecture}",
        f"Distribution: {system.distro_label}",
    ]
    return "\n".join(lines)


def print_banner(info: SystemInfo | None = None, *, stream: TextIO | None = None) -> None:
    print(format_banner(info), file=stream or sys.stdout)
