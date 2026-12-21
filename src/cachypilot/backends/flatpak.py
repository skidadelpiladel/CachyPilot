"""Read-only Flatpak backend."""

from __future__ import annotations

from ..core.models import BackendKind, Package
from .base import PackageBackend, parse_name_version_lines


class FlatpakBackend(PackageBackend):
    """Lists installed Flatpak applications. No install or update commands."""

    kind = BackendKind.FLATPAK
    _default_executable = "flatpak"

    def list_installed(self) -> list[Package]:
        result = self.run_query(
            ["list", "--app", "--columns=application,version"],
            timeout=60,
        )
        return parse_name_version_lines(result.stdout, self.kind)
