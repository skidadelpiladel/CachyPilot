"""Backend contract for package sources.

Design rules:

* Backends are read-only today. Mutating methods exist only to fail loudly.
* Nothing here runs privileged commands, removes packages or bypasses signatures.
* All executable access goes through :mod:`cachypilot.system.shell`.
"""

from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import ClassVar

from ..core.errors import (
    BackendMutationNotSupported,
    BackendQueryError,
    BackendUnavailableError,
)
from ..core.models import BackendKind, Package
from ..system.shell import CommandResult, CommandRunner, SubprocessCommandRunner


class Capability(Enum):
    """What a backend is allowed to do."""

    QUERY = "query"
    INSTALL = "install"
    UPGRADE = "upgrade"
    REMOVE = "remove"


@dataclass(frozen=True, slots=True)
class BackendStatus:
    """Availability snapshot shown in the UI."""

    kind: BackendKind
    available: bool
    executable: str | None
    version: str | None = None
    detail: str = ""


def parse_name_version_lines(text: str, kind: BackendKind) -> list[Package]:
    """Parse ``name version`` lines into packages, skipping blanks and malformed rows."""
    packages: list[Package] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            continue
        name, version = parts[0], parts[1].strip()
        if not version:
            continue
        packages.append(Package(name=name, version=version, backend=kind))
    return packages


class PackageBackend(ABC):
    """Common behaviour for pacman, AUR helpers and Flatpak."""

    kind: ClassVar[BackendKind]
    _default_executable: ClassVar[str]

    def __init__(
        self,
        *,
        runner: CommandRunner | None = None,
        which: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._runner = runner or SubprocessCommandRunner()
        self._which = which

    @property
    def executable_name(self) -> str:
        """Name of the executable this backend drives."""
        return self._default_executable

    @property
    def executable(self) -> str | None:
        return self._which(self.executable_name)

    def is_available(self) -> bool:
        return self.executable is not None

    def require_available(self) -> str:
        executable = self.executable
        if executable is None:
            raise BackendUnavailableError(
                f"{self.kind.value} backend is unavailable: {self.executable_name!r} not found"
            )
        return executable

    def capabilities(self) -> frozenset[Capability]:
        """Mutating capabilities are intentionally absent in this foundation."""
        return frozenset({Capability.QUERY})

    def supports(self, capability: Capability) -> bool:
        return capability in self.capabilities()

    def availability_detail(self) -> str:
        return ""

    def parse_version(self, output: str) -> str | None:
        """Extract a display version from ``--version`` output.

        The default takes the first non-empty line. Backends whose output
        carries banners or logos should override this.
        """
        lines = output.strip().splitlines()
        return lines[0].strip() if lines else None

    def version(self) -> str | None:
        """Read the backend executable's version, if it is available."""
        try:
            executable = self.require_available()
            result = self._runner.run([executable, "--version"], timeout=10)
        except Exception:  # version detection is best effort
            return None
        if result.returncode != 0:
            return None
        return self.parse_version(result.stdout)

    def status(self) -> BackendStatus:
        executable = self.executable
        return BackendStatus(
            kind=self.kind,
            available=executable is not None,
            executable=executable,
            version=self.version() if executable else None,
            detail=self.availability_detail(),
        )

    @abstractmethod
    def list_installed(self) -> list[Package]:
        """Return installed packages. Must stay read-only."""

    def run_query(self, argv: Sequence[str], *, timeout: float | None = 30) -> CommandResult:
        """Run a read-only backend command and raise on failure."""
        executable = self.require_available()
        result = self._runner.run([executable, *argv], timeout=timeout)
        if result.returncode != 0:
            message = result.stderr.strip() or result.stdout.strip() or "unknown error"
            raise BackendQueryError(f"{self.kind.value} query failed: {message}")
        return result

    # Mutating operations are deliberately not implemented.

    def install(self, *packages: str) -> None:
        raise BackendMutationNotSupported(
            f"{self.kind.value}: package installation is not implemented"
        )

    def upgrade(self, *packages: str) -> None:
        raise BackendMutationNotSupported(
            f"{self.kind.value}: package upgrades are not implemented"
        )

    def remove(self, *packages: str) -> None:
        raise BackendMutationNotSupported(f"{self.kind.value}: package removal is not supported")
