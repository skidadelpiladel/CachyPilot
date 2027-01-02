"""Read-only AUR backend built on a user's AUR helper."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable

from ..core.errors import (
    CommandError,
    UpdateCheckError,
    UpdateParseError,
    UpdateToolUnavailableError,
)
from ..core.models import BackendKind, Package, Update
from ..system.shell import CommandRunner
from .base import PackageBackend, parse_name_version_lines, strip_ansi

AUR_HELPERS: tuple[str, ...] = ("paru", "yay")
AUR_UPDATE_TIMEOUT = 60.0

# Both helpers print "<name> <installed> -> <available>" followed by optional
# bracketed markers. Marker grammar is restricted so malformed lines are still
# reported rather than silently accepted:
#
# * ``[ignored]``: paru marks packages matched by IgnorePkg/IgnoreGroup.
# * ``[2d]`` / ``[3h38m]`` / ``[45m]``: yay v13 appends an age badge derived
#   from the AUR package's LastModified timestamp.
_AUR_MARKER = r"\[(?:ignored|[0-9]+[dhms](?:[0-9]+[dhms])?)\]"
_AUR_SUFFIX = rf"(?P<suffix>(?: {_AUR_MARKER})*)"

# ``yay -Qua`` prints "<name> <installed> -> <available>" and may append age
# badges (and, on older versions, an ignored marker).
_YAY_UPGRADE_RE = re.compile(
    rf"^(?P<name>\S+)\s+(?P<installed>\S+)\s+->\s+(?P<available>\S+){_AUR_SUFFIX}$"
)

# ``paru -Qua`` prints the same base line but annotates ignored packages with
# " [ignored]" and reports "latest-commit" for development packages.
_PARU_UPGRADE_RE = re.compile(
    rf"^(?P<name>\S+)\s+(?P<installed>\S+)\s+->\s+(?P<available>\S+){_AUR_SUFFIX}$"
)


def _parse_aur_upgrades(output: str, pattern: re.Pattern[str], helper: str) -> list[Update]:
    updates: dict[str, Update] = {}
    for raw_line in strip_ansi(output).splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = pattern.match(line)
        if match is None:
            raise UpdateParseError(f"unexpected {helper} output: {line!r}")
        name = match.group("name")
        suffix = match.group("suffix") or ""
        update = Update(
            package_id=name,
            name=name,
            installed_version=match.group("installed"),
            available_version=match.group("available"),
            source=BackendKind.AUR,
            repository="AUR",
            ignored="[ignored]" in suffix,
        )
        if updates.setdefault(name, update) != update:
            raise UpdateParseError(f"conflicting {helper} rows for {name!r}")
    return list(updates.values())


def parse_yay_upgrades(output: str) -> list[Update]:
    """Parse ``yay -Qua`` output (versions, optional age badge, ignored marker)."""
    return _parse_aur_upgrades(output, _YAY_UPGRADE_RE, "yay")


def parse_paru_upgrades(output: str) -> list[Update]:
    """Parse ``paru -Qua`` output (versions, ``latest-commit``, ``[ignored]``)."""
    return _parse_aur_upgrades(output, _PARU_UPGRADE_RE, "paru")


class AurBackend(PackageBackend):
    """Inspects foreign (AUR) packages through ``paru`` or ``yay``.

    Only local database queries are used (``-Qm``, ``-Qua``). The helper is
    never asked to build, install, sync or remove anything.
    """

    kind = BackendKind.AUR

    def __init__(
        self,
        helper: str | None = None,
        *,
        runner: CommandRunner | None = None,
        which: Callable[[str], str | None] = shutil.which,
    ) -> None:
        if helper is not None and helper not in AUR_HELPERS:
            raise ValueError("AUR helper must be paru or yay")
        super().__init__(runner=runner, which=which)
        self._helper = self._find_helper() if helper is None else helper

    def _find_helper(self) -> str | None:
        for name in AUR_HELPERS:
            if self._which(name):
                return name
        return None

    @property
    def executable_name(self) -> str:
        return self._helper or AUR_HELPERS[0]

    def availability_detail(self) -> str:
        if self._helper is None:
            return "no AUR helper found (looked for paru, yay)"
        return f"using {self._helper}"

    def list_installed(self) -> list[Package]:
        result = self.run_query(["-Qm"])
        return parse_name_version_lines(result.stdout, self.kind)

    def list_updates(self) -> list[Update]:
        """List AUR updates via the installed helper's non-mutating query.

        ``yay -Qua`` and ``paru -Qua`` query the AUR RPC endpoint without
        syncing the pacman databases or building anything. Exit code 1 with no
        output means there is nothing to update.
        """
        self._set_last_warnings(())
        helper = self._helper
        if helper is None:
            raise UpdateToolUnavailableError(
                "no AUR helper found (looked for paru, yay); AUR updates cannot be checked"
            )
        executable = self.require_available()

        try:
            result = self._runner.run([executable, "-Qua"], timeout=AUR_UPDATE_TIMEOUT)
        except CommandError as exc:
            raise UpdateCheckError(f"{helper} -Qua failed: {exc}") from exc

        if result.returncode not in (0, 1):
            message = result.stderr.strip() or result.stdout.strip() or "unknown error"
            raise UpdateCheckError(
                f"{helper} -Qua failed with exit code {result.returncode}: {message}"
            )

        if result.returncode == 1 and result.stderr.strip():
            raise UpdateCheckError(f"{helper} -Qua failed: {result.stderr.strip()}")

        if result.stdout.strip():
            parser = parse_paru_upgrades if helper == "paru" else parse_yay_upgrades
            return parser(result.stdout)

        return []
