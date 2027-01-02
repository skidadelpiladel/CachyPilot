"""Plain domain models. No Qt, no subprocess, no I/O."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

FLATPAK_SCOPES: frozenset[str] = frozenset({"system", "user"})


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


@dataclass(frozen=True, slots=True)
class Update:
    """An available update reported by a backend.

    ``package_id`` is the stable identifier used for deduplication and source
    attribution; display names are never used as unique keys.
    """

    package_id: str
    name: str
    installed_version: str
    available_version: str
    source: BackendKind
    repository: str = ""
    ignored: bool = False
    installation: str = ""

    @property
    def key(self) -> tuple[BackendKind, str, str]:
        """Identity of an update across checks and sources.

        Flatpak system and user installations are distinct scopes and therefore
        have distinct keys.
        """
        return (self.source, self.package_id, self.installation)

    def __str__(self) -> str:  # pragma: no cover - trivial formatting
        scope = f" [{self.installation}]" if self.installation else ""
        return (
            f"{self.name} {self.installed_version} -> {self.available_version} "
            f"({self.source.value}{scope})"
        )
