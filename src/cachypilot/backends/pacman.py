"""Read-only pacman backend for repository packages."""

from __future__ import annotations

import re

from ..core.models import BackendKind, Package
from .base import PackageBackend, parse_name_version_lines

# ``pacman --version`` prints an ASCII logo before the version line, e.g.
# "Pacman v7.1.0 - libalpm v16.0.1". Extract only the pacman version.
_PACMAN_VERSION_RE = re.compile(r"\bPacman v([0-9][^\s]*)")


class PacmanBackend(PackageBackend):
    """Queries the local pacman database for native (repository) packages.

    ``-Qn`` lists packages installed from sync repositories; foreign packages
    (AUR, manually built) are left to :class:`AurBackend` and ``-Qm``.
    Never syncs, installs or upgrades.
    """

    kind = BackendKind.PACMAN
    _default_executable = "pacman"

    def parse_version(self, output: str) -> str | None:
        match = _PACMAN_VERSION_RE.search(output)
        if match is None:
            return None
        return f"Pacman v{match.group(1)}"

    def list_installed(self) -> list[Package]:
        result = self.run_query(["-Qn"])
        return parse_name_version_lines(result.stdout, self.kind)
