"""Unified read-only update detection across package backends."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..backends.base import PackageBackend
from ..core.errors import BackendError, UpdateCheckInProgressError
from ..core.models import BackendKind, Update


@dataclass(frozen=True, slots=True)
class BackendCheckStatus:
    """Outcome of checking one backend, including partial failures."""

    kind: BackendKind
    ok: bool
    update_count: int
    error: str | None = None
    duration_seconds: float = 0.0
    warnings: tuple[str, ...] = ()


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
                        if not isinstance(update, Update):
                            raise TypeError(
                                f"backend returned a non-Update item ({type(update).__name__})"
                            )
                        if update.key in collected or update.key in new_entries:
                            continue
                        new_entries[update.key] = update
                except BackendError as exc:
                    statuses.append(
                        BackendCheckStatus(
                            kind=backend.kind,
                            ok=False,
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
                            ok=False,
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
                        ok=True,
                        update_count=accepted,
                        duration_seconds=time.monotonic() - backend_started,
                        warnings=tuple(getattr(backend, "last_warnings", ())),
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
