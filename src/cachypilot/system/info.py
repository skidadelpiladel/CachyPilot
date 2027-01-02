"""Read-only system inspection.

This module never modifies the host: it reads OS release metadata and ``uname``
and reports the result. Package operations live in :mod:`cachypilot.backends`.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

OS_RELEASE_PATH = Path("/etc/os-release")
VENDOR_OS_RELEASE_PATH = Path("/usr/lib/os-release")


@dataclass(frozen=True, slots=True)
class SystemInfo:
    """Snapshot of the running operating system."""

    kernel: str
    hostname: str
    architecture: str
    distro_name: str
    distro_version: str = ""
    distro_id: str = ""

    @property
    def distro_label(self) -> str:
        if self.distro_version:
            return f"{self.distro_name} {self.distro_version}"
        return self.distro_name


def parse_os_release(text: str) -> dict[str, str]:
    """Parse ``/etc/os-release`` formatted text into a mapping."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


def read_os_release(path: Path | str = OS_RELEASE_PATH) -> dict[str, str]:
    """Read os-release metadata, using the vendor file if the default is missing."""
    primary = Path(path)
    candidates = (primary, VENDOR_OS_RELEASE_PATH) if primary == OS_RELEASE_PATH else (primary,)
    for candidate in candidates:
        try:
            return parse_os_release(candidate.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except OSError, UnicodeDecodeError:
            break
    return {}


def detect_system_info(
    *,
    os_release_path: Path | str = OS_RELEASE_PATH,
    uname: os.uname_result | None = None,
) -> SystemInfo:
    """Detect kernel, hostname, architecture and distribution."""
    machine = uname or os.uname()
    release = read_os_release(os_release_path)
    return SystemInfo(
        kernel=machine.release,
        hostname=machine.nodename,
        architecture=machine.machine,
        distro_name=release.get("PRETTY_NAME") or release.get("NAME") or "Unknown",
        distro_version=release.get("VERSION_ID", ""),
        distro_id=release.get("ID", ""),
    )


def is_running_as_root(geteuid: Callable[[], int] | None = None) -> bool:
    """Return True when the process has an effective UID of 0."""
    if geteuid is None:
        geteuid = getattr(os, "geteuid", None)
    if geteuid is None:  # non-POSIX platform
        return False
    return geteuid() == 0
