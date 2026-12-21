"""Package backends and their discovery."""

from __future__ import annotations

import shutil
from collections.abc import Callable

from ..system.shell import CommandRunner
from .aur import AurBackend
from .base import BackendStatus, Capability, PackageBackend
from .flatpak import FlatpakBackend
from .pacman import PacmanBackend

__all__ = [
    "AurBackend",
    "BackendStatus",
    "Capability",
    "FlatpakBackend",
    "PackageBackend",
    "PacmanBackend",
    "discover_backends",
]


def discover_backends(
    *,
    runner: CommandRunner | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> list[PackageBackend]:
    """Return one instance of every supported backend.

    Unavailable backends are included so the UI can report why they are missing.
    """
    return [
        PacmanBackend(runner=runner, which=which),
        AurBackend(runner=runner, which=which),
        FlatpakBackend(runner=runner, which=which),
    ]
