"""Immutable data structures for the execution layer.

The execution layer is deliberately independent from the Qt GUI, update
detection commands and concrete package-manager implementations. It accepts
validated :class:`~cachypilot.transactions.TransactionPlan` objects only.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from ..backends.base import PackageBackend
from ..core.models import BackendKind, Update
from ..transactions import DEFAULT_MAX_RESULT_AGE, TransactionPlan
from ..updates.manager import UpdateCheckResult


class ExecutionStatus(StrEnum):
    """Lifecycle state of an execution request."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExecutionPhase(StrEnum):
    """Coarse phases reported as structured progress events."""

    VALIDATING = "validating"
    CONFLICT_CHECK = "conflict_check"
    DOWNLOADING = "downloading"
    PREPARING = "preparing"
    APPLYING = "applying"
    VERIFYING = "verifying"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class ExecutionError:
    """Structured error attached to a progress event or execution result."""

    code: str
    message: str
    source: BackendKind | None = None
    package_id: str | None = None
    detail: str = ""


class InspectionOutcome(StrEnum):
    """Explicit outcome of a read-only process conflict inspection."""

    CLEAR = "clear"
    CONFLICTS = "conflicts"
    INCOMPLETE = "incomplete"


@dataclass(frozen=True, slots=True)
class ProcessInspection:
    """Result of inspecting the host for conflicting package-manager activity."""

    conflicts: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()

    @property
    def outcome(self) -> InspectionOutcome:
        if self.problems:
            return InspectionOutcome.INCOMPLETE
        if self.conflicts:
            return InspectionOutcome.CONFLICTS
        return InspectionOutcome.CLEAR

    @property
    def complete(self) -> bool:
        return not self.problems

    @property
    def has_conflicts(self) -> bool:
        return bool(self.conflicts)


@dataclass(frozen=True, slots=True)
class ExecutionProgress:
    """One structured progress event emitted during execution."""

    status: ExecutionStatus
    phase: ExecutionPhase
    completed: int
    total: int
    message: str
    current_package: str = ""
    source: BackendKind | None = None
    percent: float = 0.0
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    simulated: bool = False
    error: ExecutionError | None = None


@dataclass(frozen=True, slots=True)
class ExecutionRequest:
    """Request to execute one immutable plan against a matching fresh result.

    ``confirmed`` must be explicitly ``True``. It is intentionally not inferred
    from the earlier plan confirmation so future execution has its own
    confirmation boundary.
    """

    plan: TransactionPlan
    result: UpdateCheckResult
    backends: tuple[PackageBackend, ...]
    confirmed: bool = False
    now: datetime | None = None
    max_age: timedelta = DEFAULT_MAX_RESULT_AGE

    @classmethod
    def create(
        cls,
        plan: TransactionPlan,
        result: UpdateCheckResult,
        backends: Sequence[PackageBackend],
        *,
        confirmed: bool = False,
        now: datetime | None = None,
        max_age: timedelta = DEFAULT_MAX_RESULT_AGE,
    ) -> ExecutionRequest:
        return cls(
            plan=plan,
            result=result,
            backends=tuple(backends),
            confirmed=confirmed,
            now=now,
            max_age=max_age,
        )


@dataclass(frozen=True, slots=True)
class ValidatedExecution:
    """A request that passed all pre-execution safety validation."""

    request: ExecutionRequest
    plan: TransactionPlan
    entries: tuple[Update, ...]
    validated_at: datetime
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExecutionEntryResult:
    """Outcome for one selected update."""

    package_id: str
    name: str
    source: BackendKind
    installation: str
    status: ExecutionStatus
    message: str = ""
    error: ExecutionError | None = None


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Final structured outcome of an execution backend."""

    status: ExecutionStatus
    entries: tuple[ExecutionEntryResult, ...]
    started_at: datetime
    finished_at: datetime
    simulated: bool
    total: int
    completed: int
    error: ExecutionError | None = None
    messages: tuple[str, ...] = ()
    log: tuple[str, ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.status is ExecutionStatus.SUCCEEDED

    @property
    def cancelled(self) -> bool:
        return self.status is ExecutionStatus.CANCELLED

    @property
    def duration_seconds(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()


class ExecutionBackend(Protocol):
    """Narrow interface implemented by execution backends.

    Backends only receive an already validated :class:`ValidatedExecution`.
    They must honour ``cancel_event``, report structured progress, and never
    accept arbitrary command-line arguments from the GUI.
    """

    name: str
    is_simulated: bool

    def execute(
        self,
        execution: ValidatedExecution,
        *,
        progress: Callable[[ExecutionProgress], None],
        cancel_event: threading.Event,
        log: Callable[[str], None],
    ) -> ExecutionResult:
        """Run the validated plan and return a structured result."""


class ProcessInspector(Protocol):
    """Detects conflicting package-manager activity without mutating anything."""

    def inspect(self) -> ProcessInspection:
        """Return an explicit inspection outcome with conflicts and problems."""
