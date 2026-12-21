"""Read-only AUR backend built on a user's AUR helper."""

from __future__ import annotations

import shutil
from collections.abc import Callable

from ..core.models import BackendKind, Package
from ..system.shell import CommandRunner
from .base import PackageBackend, parse_name_version_lines

AUR_HELPERS: tuple[str, ...] = ("paru", "yay")


class AurBackend(PackageBackend):
    """Inspects foreign (AUR) packages through ``paru`` or ``yay``.

    Only local database queries are used (``-Qm``). The helper is never asked
    to build, install or remove anything.
    """

    kind = BackendKind.AUR

    def __init__(
        self,
        helper: str | None = None,
        *,
        runner: CommandRunner | None = None,
        which: Callable[[str], str | None] = shutil.which,
    ) -> None:
        super().__init__(runner=runner, which=which)
        self._helper = helper or self._find_helper()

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
