"""Read-only Flatpak backend."""

from __future__ import annotations

from ..core.errors import (
    CommandError,
    UpdateCheckError,
    UpdateParseError,
    UpdateToolUnavailableError,
)
from ..core.models import BackendKind, Package, Update
from .base import PackageBackend, parse_name_version_lines

INSTALLED_COLUMNS = "ref,version"
UPDATE_COLUMNS = "ref,application,name,version,origin"
FLATPAK_TIMEOUT = 60.0
_INSTALLATION_FLAGS: tuple[str, ...] = ("--system", "--user")


def normalize_flatpak_ref(ref: str) -> str:
    """Strip the optional ``app/`` or ``runtime/`` prefix from a Flatpak ref."""
    for prefix in ("app/", "runtime/"):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def _validate_ref(ref: str, line: str) -> None:
    if (
        not ref
        or len(ref.split("/")) != 3
        or any(not part or any(char.isspace() for char in part) for part in ref.split("/"))
    ):
        raise UpdateParseError(f"unexpected flatpak output: {line!r}")


def parse_flatpak_installed(output: str) -> dict[str, str]:
    """Map normalised Flatpak ref to installed version (blank if unknown)."""
    installed: dict[str, str] = {}
    for raw_line in output.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split("\t")
        if len(parts) > 2:
            raise UpdateParseError(f"unexpected flatpak list output: {raw_line!r}")
        ref = normalize_flatpak_ref(parts[0].strip())
        _validate_ref(ref, raw_line)
        version = parts[1].strip() if len(parts) == 2 else ""
        installed[ref] = version
    return installed


def parse_flatpak_updates(
    output: str,
    *,
    installed_versions: dict[str, str],
    installation: str = "",
) -> list[Update]:
    """Parse ``flatpak remote-ls --updates`` rows for one installation."""
    updates: list[Update] = []
    versions_by_ref: dict[tuple[bool, str, str], str] = {}
    for raw_line in output.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split("\t")
        if len(parts) != 5:
            raise UpdateParseError(f"unexpected flatpak update output: {raw_line!r}")
        raw_ref, application, name, version, origin = (part.strip() for part in parts[:5])
        normalized_ref = normalize_flatpak_ref(raw_ref)
        _validate_ref(normalized_ref, raw_line)
        if not version or not origin:
            raise UpdateParseError(f"unexpected flatpak update output: {raw_line!r}")

        is_runtime = raw_ref.startswith("runtime/")
        if not is_runtime and application and application != normalized_ref.split("/", 1)[0]:
            raise UpdateParseError(f"unexpected flatpak application ID for ref: {raw_line!r}")
        package_id = normalized_ref if is_runtime else (application or normalized_ref)
        display_name = name or application or package_id
        ref_key = (is_runtime, normalized_ref, origin)
        if versions_by_ref.setdefault(ref_key, version) != version:
            raise UpdateParseError(
                f"conflicting Flatpak update versions for {raw_ref!r} from {origin!r}"
            )
        updates.append(
            Update(
                package_id=package_id,
                name=display_name,
                installed_version=installed_versions.get(normalized_ref, ""),
                available_version=version,
                source=BackendKind.FLATPAK,
                repository=origin,
                installation=installation,
            )
        )
    return updates


def merge_flatpak_updates(updates: list[Update]) -> list[Update]:
    """Deduplicate Flatpak updates by ``(source, package_id, installation)``.

    System and user installations are distinct scopes and are kept as separate
    entries even for the same application ID or runtime ref. Duplicate rows
    within one installation are collapsed; if the first row has no matched
    installed version, a version from a duplicate row is filled in.
    """
    merged: dict[tuple[BackendKind, str, str], Update] = {}
    for update in updates:
        existing = merged.get(update.key)
        if existing is None:
            merged[update.key] = update
            continue
        if not existing.installed_version and update.installed_version:
            merged[update.key] = Update(
                package_id=existing.package_id,
                name=existing.name,
                installed_version=update.installed_version,
                available_version=existing.available_version,
                source=existing.source,
                repository=existing.repository or update.repository,
                ignored=existing.ignored,
                installation=existing.installation,
            )
    return list(merged.values())


class FlatpakBackend(PackageBackend):
    """Lists installed Flatpaks and available updates. Never installs or updates."""

    kind = BackendKind.FLATPAK
    _default_executable = "flatpak"

    def list_installed(self) -> list[Package]:
        result = self.run_query(
            ["list", "--app", "--columns=application,version"],
            timeout=FLATPAK_TIMEOUT,
        )
        return parse_name_version_lines(result.stdout, self.kind)

    def _run_update_command(
        self, executable: str, argv: list[str]
    ) -> tuple[str | None, str | None]:
        """Run a read-only Flatpak command. Returns (stdout, error_message)."""
        try:
            result = self._runner.run([executable, *argv], timeout=FLATPAK_TIMEOUT)
        except CommandError as exc:
            return None, str(exc)
        if result.returncode != 0:
            message = result.stderr.strip() or result.stdout.strip() or "unknown error"
            return None, f"exit code {result.returncode}: {message}"
        return result.stdout, None

    def list_updates(self) -> list[Update]:
        """List available Flatpak app and runtime updates.

        Queries the system and user installations separately using
        ``flatpak remote-ls --updates`` (read-only) and matches installed
        versions from ``flatpak list``. A missing user installation or a
        failing installation is reported only if no updates could be read.
        """
        executable = self.executable
        if executable is None:
            self._set_last_warnings(())
            raise UpdateToolUnavailableError("flatpak is not installed")

        updates: list[Update] = []
        errors: list[str] = []

        for installation, flag in (("system", "--system"), ("user", "--user")):
            installed_output, error = self._run_update_command(
                executable,
                ["list", flag, "--columns=" + INSTALLED_COLUMNS],
            )
            if error is not None:
                errors.append(f"flatpak list {flag} failed: {error}")
                continue
            try:
                installed = parse_flatpak_installed(installed_output or "")
            except UpdateParseError as exc:
                errors.append(f"flatpak list {flag} failed: {exc}")
                continue

            updates_output, error = self._run_update_command(
                executable,
                [
                    "remote-ls",
                    flag,
                    "--updates",
                    "--columns=" + UPDATE_COLUMNS,
                ],
            )
            if error is not None:
                errors.append(f"flatpak remote-ls {flag} failed: {error}")
                continue
            try:
                updates.extend(
                    parse_flatpak_updates(
                        updates_output or "",
                        installed_versions=installed,
                        installation=installation,
                    )
                )
            except UpdateParseError as exc:
                errors.append(f"flatpak remote-ls {flag} failed: {exc}")

        if errors and not updates:
            self._set_last_warnings(errors)
            raise UpdateCheckError("; ".join(errors))
        # Partial installation failures are not fatal, but they must stay
        # visible as warnings instead of being silently suppressed.
        self._set_last_warnings(errors, partial=bool(errors))
        return merge_flatpak_updates(updates)
