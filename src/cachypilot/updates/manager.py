"""Unified read-only update detection across package backends."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from ..backends.base import PackageBackend
from ..core.errors import (
    BackendError,
    BackendUnavailableError,
    UpdateCheckInProgressError,
    UpdateToolUnavailableError,
)
from ..core.models import FLATPAK_SCOPES, BackendKind, Update


@dataclass(frozen=True, slots=True)
class BackendCheckStatus:
    """Outcome of checking one backend, including partial failures."""

    kind: BackendKind
    status: SourceStatus
    update_count: int
    error: str | None = None
    reason: str | None = None
    duration_seconds: float = 0.0
    warnings: tuple[str, ...] = ()
    partial: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.kind, BackendKind) or not isinstance(self.status, SourceStatus):
            raise TypeError("kind and status must be typed values")
        if (
            isinstance(self.update_count, bool)
            or not isinstance(self.update_count, int)
            or self.update_count < 0
        ):
            raise ValueError("update_count must be a non-negative integer")
        if self.status is SourceStatus.SUCCESS and (self.error or self.reason):
            raise ValueError("successful source cannot have an error or reason")
        if self.status is SourceStatus.FAILED and (
            not self.error or self.reason or self.update_count
        ):
            raise ValueError("failed source requires an error and zero updates")
        if self.status is SourceStatus.UNAVAILABLE and (
            not self.reason or self.error or self.update_count
        ):
            raise ValueError("unavailable source requires a reason and zero updates")
        if self.status is SourceStatus.SKIPPED and (self.error or self.reason or self.update_count):
            raise ValueError("skipped source cannot have updates, error or reason")

    @property
    def ok(self) -> bool:
        return self.status is SourceStatus.SUCCESS


class SourceStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class UpdateCheckResult:
    """Aggregated result of one update check across all backends."""

    updates: tuple[Update, ...]
    statuses: tuple[BackendCheckStatus, ...]
    started_at: datetime
    finished_at: datetime

    @property
    def duration_seconds(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()

    @property
    def total(self) -> int:
        return len(self.updates)

    def count_for(self, kind: BackendKind) -> int:
        return sum(1 for update in self.updates if update.source is kind)

    def status_for(self, kind: BackendKind) -> BackendCheckStatus | None:
        for status in self.statuses:
            if status.kind is kind:
                return status
        return None

    def age(self, *, now: datetime | None = None) -> timedelta:
        """Time elapsed since the check finished (never negative)."""
        reference = now if now is not None else datetime.now(UTC)
        return max(reference - self.finished_at, timedelta(0))

    def is_stale(
        self,
        *,
        now: datetime | None = None,
        max_age: timedelta = timedelta(minutes=15),
    ) -> bool:
        """Whether this result is too old to base a transaction plan on."""
        return self.age(now=now) > max_age


def _validate_update(backend_kind: BackendKind, update: object) -> Update:
    """Validate one update returned by a backend before aggregating it."""
    if not isinstance(update, Update):
        raise TypeError(f"backend returned a non-Update item ({type(update).__name__})")
    for field_name in (
        "package_id",
        "name",
        "installed_version",
        "available_version",
        "repository",
        "installation",
    ):
        value = getattr(update, field_name)
        if not isinstance(value, str):
            raise TypeError(f"Update.{field_name} must be a string, got {type(value).__name__}")
    if not isinstance(update.ignored, bool):
        raise TypeError(f"Update.ignored must be a bool, got {type(update.ignored).__name__}")
    if not isinstance(update.source, BackendKind):
        raise TypeError(f"Update.source is not a BackendKind ({type(update.source).__name__})")
    if update.source is not backend_kind:
        raise TypeError(
            f"Update source {update.source.value!r} does not match backend kind "
            f"{backend_kind.value!r}"
        )
    if not update.package_id.strip():
        raise TypeError("Update.package_id must not be blank")
    if not update.name.strip():
        raise TypeError("Update.name must not be blank")
    if backend_kind is BackendKind.FLATPAK:
        if update.installation not in FLATPAK_SCOPES:
            raise TypeError("Flatpak update requires a system or user installation scope")
    elif update.installation:
        raise TypeError("Only Flatpak updates may specify an installation scope")
    return update


class UpdateManager:
    """Runs a read-only update check against every backend.

    * One check at a time: a concurrent call raises
      :class:`UpdateCheckInProgressError`.
    * Partial failures are isolated per backend.
    * Duplicate updates are removed using ``(source, package_id, installation)``.
    * Never installs, upgrades or removes packages.
    """

    def __init__(self, backends: Sequence[PackageBackend]) -> None:
        self._backends = list(backends)
        if len({backend.kind for backend in self._backends}) != len(self._backends):
            raise ValueError("UpdateManager accepts only one backend per source")
        self._lock = threading.Lock()
        self._last_result: UpdateCheckResult | None = None

    @property
    def backends(self) -> tuple[PackageBackend, ...]:
        return tuple(self._backends)

    @property
    def is_checking(self) -> bool:
        return self._lock.locked()

    @property
    def last_result(self) -> UpdateCheckResult | None:
        return self._last_result

    def check_updates(self) -> UpdateCheckResult:
        """Check all backends once and return a unified result."""
        if not self._lock.acquire(blocking=False):
            raise UpdateCheckInProgressError("an update check is already running")

        try:
            started_at = datetime.now(UTC)
            started_monotonic = time.monotonic()
            statuses: list[BackendCheckStatus] = []
            collected: dict[tuple[BackendKind, str, str], Update] = {}

            for backend in self._backends:
                backend_started = time.monotonic()
                new_entries: dict[tuple[BackendKind, str, str], Update] = {}
                try:
                    found = backend.list_updates()
                    if not isinstance(found, list):
                        raise TypeError(
                            f"backend returned {type(found).__name__}, expected a list of Updates"
                        )
                    for update in found:
                        validated_update = _validate_update(backend.kind, update)
                        if validated_update.key in collected or validated_update.key in new_entries:
                            continue
                        new_entries[validated_update.key] = validated_update
                    raw_warnings = getattr(backend, "last_warnings", ())
                    if not isinstance(raw_warnings, (tuple, list)) or not all(
                        isinstance(warning, str) for warning in raw_warnings
                    ):
                        raise TypeError("backend warnings must be a sequence of strings")
                    warnings = tuple(raw_warnings)
                    partial = getattr(backend, "last_check_partial", False)
                    if not isinstance(partial, bool):
                        raise TypeError("backend partial-check flag must be boolean")
                except (BackendUnavailableError, UpdateToolUnavailableError) as exc:
                    statuses.append(
                        BackendCheckStatus(
                            kind=backend.kind,
                            status=SourceStatus.UNAVAILABLE,
                            update_count=0,
                            reason=str(exc),
                            duration_seconds=time.monotonic() - backend_started,
                        )
                    )
                    continue
                except BackendError as exc:
                    statuses.append(
                        BackendCheckStatus(
                            kind=backend.kind,
                            status=SourceStatus.FAILED,
                            update_count=0,
                            error=str(exc),
                            duration_seconds=time.monotonic() - backend_started,
                        )
                    )
                    continue
                except Exception as exc:  # keep other backends usable
                    statuses.append(
                        BackendCheckStatus(
                            kind=backend.kind,
                            status=SourceStatus.FAILED,
                            update_count=0,
                            error=f"unexpected error: {exc}",
                            duration_seconds=time.monotonic() - backend_started,
                        )
                    )
                    continue

                collected.update(new_entries)
                accepted = len(new_entries)
                statuses.append(
                    BackendCheckStatus(
                        kind=backend.kind,
                        status=SourceStatus.SUCCESS,
                        update_count=accepted,
                        duration_seconds=time.monotonic() - backend_started,
                        warnings=warnings,
                        partial=partial,
                    )
                )

            duration = time.monotonic() - started_monotonic
            updates = tuple(
                sorted(
                    collected.values(),
                    key=lambda item: (
                        item.source.value,
                        item.name.lower(),
                        item.package_id,
                        item.installation,
                    ),
                )
            )
            result = UpdateCheckResult(
                updates=updates,
                statuses=tuple(statuses),
                started_at=started_at,
                finished_at=started_at + timedelta(seconds=duration),
            )
            self._last_result = result
            return result
        finally:
            self._lock.release()
