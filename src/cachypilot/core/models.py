"""Plain domain models. No Qt, no subprocess, no I/O."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class BackendKind(StrEnum):
    """Package source CachyPilot can inspect."""

    PACMAN = "pacman"
    AUR = "aur"
    FLATPAK = "flatpak"


@dataclass(frozen=True, slots=True)
class Package:
    """An installed package as reported by a backend."""

    name: str
    version: str
    backend: BackendKind

    def __str__(self) -> str:  # pragma: no cover - trivial formatting
        return f"{self.name} {self.version} ({self.backend.value})"
