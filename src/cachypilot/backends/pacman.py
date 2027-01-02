"""Read-only pacman backend for repository packages."""

from __future__ import annotations

import re

from ..core.errors import (
    CommandError,
    UpdateCheckError,
    UpdateParseError,
    UpdateToolUnavailableError,
)
from ..core.models import BackendKind, Package, Update
from .base import PackageBackend, parse_name_version_lines, strip_ansi

# ``pacman --version`` prints an ASCII logo before the version line, e.g.
# "Pacman v7.1.0 - libalpm v16.0.1". Extract only the pacman version.
_PACMAN_VERSION_RE = re.compile(r"\bPacman v([0-9][^\s]*)")

# checkupdates prints one line per package: "name installed -> available".
_CHECKUPDATES_LINE_RE = re.compile(
    r"^(?P<name>\S+)\s+(?P<installed>\S+)\s+->\s+(?P<available>\S+)$"
)

CHECKUPDATES_TIMEOUT = 120.0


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

    def list_updates(self) -> list[Update]:
        """List pending repository updates using ``checkupdates``.

        ``checkupdates`` (pacman-contrib) downloads the sync databases into a
        temporary directory and queries them; it never touches the system
        package database or upgrades anything.

        Exit codes: 0 = updates listed, 2 = no updates available, 1 = failure.
        """
        self._set_last_warnings(())
        checkupdates = self._which("checkupdates")
        if checkupdates is None:
            raise UpdateToolUnavailableError(
                "checkupdates not found; install pacman-contrib to check for repository updates"
            )

        try:
            result = self._runner.run([checkupdates], timeout=CHECKUPDATES_TIMEOUT)
        except CommandError as exc:
            raise UpdateCheckError(f"checkupdates failed: {exc}") from exc

        if result.returncode == 2:
            return []
        if result.returncode != 0:
            message = result.stderr.strip() or result.stdout.strip() or "unknown error"
            raise UpdateCheckError(
                f"checkupdates failed with exit code {result.returncode}: {message}"
            )
        return parse_checkupdates_output(result.stdout)


def parse_checkupdates_output(output: str) -> list[Update]:
    """Parse ``checkupdates`` output into repository updates."""
    updates: dict[str, Update] = {}
    for raw_line in strip_ansi(output).splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _CHECKUPDATES_LINE_RE.match(line)
        if match is None:
            raise UpdateParseError(f"unexpected checkupdates output: {line!r}")
        name = match.group("name")
        update = Update(
            package_id=name,
            name=name,
            installed_version=match.group("installed"),
            available_version=match.group("available"),
            source=BackendKind.PACMAN,
        )
        if updates.setdefault(name, update) != update:
            raise UpdateParseError(f"conflicting checkupdates rows for {name!r}")
    return list(updates.values())
