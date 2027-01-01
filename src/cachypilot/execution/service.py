"""Execution orchestration: safety validation, conflicts, cancellation, logging.

No concrete package-manager execution exists yet. Only explicitly approved
simulated backends can be run by this service.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from ..backends.base import PackageBackend
from ..core.errors import (
    ConcurrentPackageManagerError,
    ConfirmationRequiredError,
    InvalidExecutionRequestError,
    InvalidSelectionError,
    ProcessInspectionError,
    StaleTransactionError,
    StaleUpdateResultError,
    TransactionSourceUnavailableError,
)
from ..core.models import BackendKind, Update
from ..transactions import (
    CLOCK_SKEW_TOLERANCE,
    DEFAULT_MAX_RESULT_AGE,
    FLATPAK_SCOPES,
    TransactionPlan,
    validate_selection,
)
from ..updates.manager import UpdateCheckResult
from .models import (
    ExecutionEntryResult,
    ExecutionPhase,
    ExecutionProgress,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    ProcessInspection,
    ProcessInspector,
    ValidatedExecution,
)
from .models import ExecutionError as StructuredExecutionError
from .processes import ProcProcessInspector
from .simulated import SimulatedExecutionBackend

LOGGER = logging.getLogger("cachypilot.execution")

MAX_EXECUTION_RESULT_AGE = DEFAULT_MAX_RESULT_AGE
APPROVED_SIMULATED_BACKENDS: tuple[type[SimulatedExecutionBackend], ...] = (
    SimulatedExecutionBackend,
)

# Shared by every ExecutionService in this process. This intentionally does not
# coordinate separate CachyPilot processes or a future privileged helper.
_PROCESS_EXECUTION_LOCK = threading.Lock()


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _require_aware_datetime(label: str, value: object) -> datetime:
    """Validate a request/result timestamp before any arithmetic or comparison."""
    if not isinstance(value, datetime):
        raise InvalidExecutionRequestError(f"{label} must be a timezone-aware datetime.")
    try:
        offset = value.utcoffset()
    except Exception as exc:
        raise InvalidExecutionRequestError(f"{label} must be a timezone-aware datetime.") from exc
    if value.tzinfo is None or offset is None:
        raise InvalidExecutionRequestError(f"{label} must be a timezone-aware datetime.")
    return value


class ExecutionService:
    """Validates requests, enforces one execution at a time and runs a backend.

    Validation always re-checks the update result, plan entries, package
    versions, source availability, pacman full-system semantics, Flatpak
    installation scope and conflicting package-manager processes immediately
    before execution.
    """

    def __init__(
        self,
        backend,
        *,
        process_inspector: ProcessInspector | None = None,
        clock: Callable[[], datetime] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        if type(backend) not in APPROVED_SIMULATED_BACKENDS or (
            getattr(backend, "is_simulated", False) is not True
        ):
            # Real execution backends are intentionally not implemented yet.
            # Only the explicitly approved simulated backend class is accepted;
            # a mutable self-declared flag alone is not sufficient.
            raise InvalidExecutionRequestError(
                "real package execution is not implemented; only the approved "
                "SimulatedExecutionBackend type may be used"
            )
        self._backend = backend
        self._process_inspector = process_inspector or ProcProcessInspector()
        self._clock = clock or _utcnow
        self._logger = logger or LOGGER
        self._lock = _PROCESS_EXECUTION_LOCK
        self._state_lock = threading.Lock()
        self._cancel_event: threading.Event | None = None
        self._armed_cancel_event: threading.Event | None = None

    @property
    def backend(self):
        return self._backend

    @property
    def is_simulated(self) -> bool:
        return bool(getattr(self._backend, "is_simulated", False))

    @property
    def is_running(self) -> bool:
        """Whether any execution is active in this process."""
        return self._lock.locked()

    def arm_cancellation(self) -> threading.Event:
        """Prepare a cancellation token before an execution worker starts.

        This closes the window between requesting a background execution and
        the worker entering :meth:`execute`, where a Cancel click would
        otherwise be lost.
        """
        with self._state_lock:
            if self._cancel_event is not None:
                return self._cancel_event
            if self._armed_cancel_event is None:
                self._armed_cancel_event = threading.Event()
            return self._armed_cancel_event

    def cancel(self) -> bool:
        """Request cancellation of an armed or active execution.

        Returns ``True`` while a cancellation token exists (including repeated
        requests) and ``False`` once the execution has reached a terminal
        state or when nothing has been armed.
        """
        with self._state_lock:
            event = self._cancel_event or self._armed_cancel_event
            if event is None:
                return False
            event.set()
        self._logger.info("execution cancellation requested")
        return True

    def prepare(
        self,
        request: ExecutionRequest,
        *,
        now: datetime | None = None,
    ) -> ValidatedExecution:
        """Validate an execution request without running a backend."""
        if not isinstance(request, ExecutionRequest):
            raise InvalidExecutionRequestError("expected an ExecutionRequest")
        if request.confirmed is not True:
            raise ConfirmationRequiredError(
                "Explicit user confirmation is required before execution."
            )
        plan = request.plan
        result = request.result
        if not isinstance(plan, TransactionPlan):
            raise InvalidExecutionRequestError("request does not contain a TransactionPlan")
        if not isinstance(result, UpdateCheckResult):
            raise InvalidExecutionRequestError("request does not contain an UpdateCheckResult")
        if not isinstance(request.backends, tuple) or not all(
            isinstance(backend, PackageBackend) for backend in request.backends
        ):
            raise InvalidExecutionRequestError(
                "ExecutionRequest.backends must be a tuple of PackageBackend instances."
            )
        if not isinstance(plan.entries, tuple) or not all(
            isinstance(entry, Update) for entry in plan.entries
        ):
            raise InvalidExecutionRequestError(
                "Transaction plan entries must be a tuple of Update objects."
            )
        if not isinstance(plan.warnings, tuple) or not all(
            isinstance(warning, str) for warning in plan.warnings
        ):
            raise InvalidExecutionRequestError(
                "Transaction plan warnings must be a tuple of strings."
            )
        if not isinstance(plan.full_system_upgrade, bool):
            raise InvalidExecutionRequestError(
                "Transaction plan full_system_upgrade must be a bool."
            )

        if request.now is not None:
            _require_aware_datetime("ExecutionRequest.now", request.now)
        service_clock = _require_aware_datetime("service clock", self._clock())
        if now is not None:
            _require_aware_datetime("prepare clock override", now)
        reference = now if now is not None else service_clock
        result_started_at = _require_aware_datetime("Update result started_at", result.started_at)
        result_finished_at = _require_aware_datetime(
            "Update result finished_at", result.finished_at
        )
        plan_created_at = _require_aware_datetime("Transaction plan created_at", plan.created_at)
        plan_result_finished_at = _require_aware_datetime(
            "Transaction plan result_finished_at", plan.result_finished_at
        )
        if not plan.entries:
            raise InvalidSelectionError("Transaction plan contains no updates.")

        requested_max_age = request.max_age
        if not isinstance(requested_max_age, timedelta):
            raise InvalidExecutionRequestError("ExecutionRequest.max_age must be a timedelta.")
        if requested_max_age <= timedelta(0):
            raise InvalidExecutionRequestError("ExecutionRequest.max_age must be positive.")
        if requested_max_age > MAX_EXECUTION_RESULT_AGE:
            raise InvalidExecutionRequestError(
                "ExecutionRequest.max_age cannot exceed the service maximum of "
                f"{int(MAX_EXECUTION_RESULT_AGE.total_seconds())} seconds."
            )
        max_age = requested_max_age

        if request.now is not None and abs(request.now - reference) > CLOCK_SKEW_TOLERANCE:
            raise InvalidExecutionRequestError(
                "ExecutionRequest.now is inconsistent with the service clock."
            )
        if now is not None and abs(now - service_clock) > CLOCK_SKEW_TOLERANCE:
            raise InvalidExecutionRequestError(
                "Preparation clock override is inconsistent with the service clock."
            )

        if result_finished_at < result_started_at:
            raise InvalidExecutionRequestError(
                "Update result timestamps are inconsistent: finished_at precedes started_at."
            )
        if result_finished_at > reference + CLOCK_SKEW_TOLERANCE:
            raise StaleUpdateResultError(
                "Update result timestamp is in the future; run Check for Updates again."
            )
        if plan_result_finished_at != result_finished_at:
            raise StaleTransactionError(
                "Transaction plan was created from a different update-check result."
            )
        if plan_created_at > reference + CLOCK_SKEW_TOLERANCE:
            raise StaleTransactionError("Transaction plan timestamp is in the future.")
        if plan_created_at < result_finished_at - CLOCK_SKEW_TOLERANCE:
            raise StaleTransactionError(
                "Transaction plan predates its update-check result; create a new plan."
            )

        # Freshness: both the update result and the plan itself must be fresh.
        # The service owns the maximum age, so callers can only make it stricter.
        if result.is_stale(now=reference, max_age=max_age):
            raise StaleUpdateResultError(
                "Update results are stale; run Check for Updates again before execution."
            )
        plan_age = reference - plan.created_at
        if plan_age > max_age:
            raise StaleTransactionError(
                "Transaction plan is stale; create a new plan from a fresh update check."
            )

        result_by_key = {update.key: update for update in result.updates}
        for entry in plan.entries:
            if entry.key not in result_by_key:
                raise StaleTransactionError(
                    f"Selected update {entry.name} is no longer present in the update result."
                )

        # Revalidate selection keys, availability and source statuses.
        validation = validate_selection(
            result,
            [entry.key for entry in plan.entries],
            backends=request.backends,
            now=reference,
            max_age=max_age,
        )
        if validation.errors:
            stale_errors = [e for e in validation.errors if "stale" in e.lower()]
            if validation.stale or stale_errors:
                raise StaleUpdateResultError(" ".join(validation.errors))
            if validation.unavailable_sources:
                raise TransactionSourceUnavailableError(" ".join(validation.errors))
            raise InvalidSelectionError(" ".join(validation.errors))

        # Every plan entry must still exist in the result with identical
        # package identity, versions, source, repository and scope.
        validated_by_key = {update.key: update for update in validation.selected}
        if len(validated_by_key) != len(plan.entries):
            raise StaleTransactionError("Transaction plan contains duplicate updates.")
        if set(validated_by_key) != {entry.key for entry in plan.entries}:
            raise StaleTransactionError("Transaction plan contains an unknown update.")
        for entry in plan.entries:
            current = result_by_key.get(entry.key)
            if current is None:
                raise StaleTransactionError(
                    f"Selected update {entry.name} is no longer present in the update result."
                )
            if current != entry:
                raise StaleTransactionError(
                    f"Package {entry.name} changed since the plan was created "
                    f"({entry.installed_version} -> {entry.available_version} is now "
                    f"{current.installed_version} -> {current.available_version})."
                )

        selected_set = set(plan.entries)
        if selected_set != set(validation.selected):
            raise StaleTransactionError(
                "Transaction plan entries no longer match the current update selection."
            )

        # Pacman: enforce full-system upgrade semantics in both directions.
        pacman_entries = tuple(
            entry for entry in plan.entries if entry.source is BackendKind.PACMAN
        )
        all_pacman = tuple(
            update for update in result.updates if update.source is BackendKind.PACMAN
        )
        if pacman_entries:
            if not plan.full_system_upgrade:
                raise InvalidSelectionError(
                    "Pacman updates must be executed as a full-system upgrade; the plan is not "
                    "marked as a full-system upgrade."
                )
            if set(pacman_entries) != set(all_pacman):
                raise InvalidSelectionError(
                    "Pacman updates must include every available repository update; partial "
                    "pacman transactions are not supported."
                )
        elif plan.full_system_upgrade:
            raise InvalidSelectionError(
                "Plan is marked as a full-system upgrade but contains no pacman updates."
            )

        # Flatpak: each entry must carry an explicit system or user scope.
        for entry in plan.entries:
            if entry.source is BackendKind.FLATPAK:
                if entry.installation not in FLATPAK_SCOPES:
                    raise InvalidExecutionRequestError(
                        f"Flatpak update '{entry.name}' does not declare a valid installation "
                        "scope (system or user)."
                    )
            elif entry.installation:
                raise InvalidExecutionRequestError(
                    f"Update '{entry.name}' from {entry.source.value} must not declare a "
                    "Flatpak installation scope."
                )

        # Plan-level metadata must be internally consistent.
        expected_sources = tuple(
            kind for kind in BackendKind if any(entry.source is kind for entry in plan.entries)
        )
        if plan.sources != expected_sources:
            raise InvalidExecutionRequestError("Transaction plan source metadata is inconsistent.")

        return ValidatedExecution(
            request=request,
            plan=plan,
            entries=plan.entries,
            validated_at=reference,
            warnings=plan.warnings,
        )

    def check_conflicts(self) -> ProcessInspection:
        """Return an explicit package-manager conflict inspection result."""
        return self._process_inspector.inspect()

    def _validate_backend_result(
        self, backend_result: ExecutionResult, prepared: ValidatedExecution
    ) -> str | None:
        """Return a reason when a backend result is malformed, else ``None``."""
        if not isinstance(backend_result, ExecutionResult):
            return "backend did not return an ExecutionResult"
        if not isinstance(backend_result.simulated, bool):
            return "simulated flag must be a bool"
        if backend_result.simulated != self.is_simulated:
            return "simulated flag does not match the configured backend mode"
        if not isinstance(backend_result.status, ExecutionStatus):
            return f"invalid status {backend_result.status!r}"
        if backend_result.status not in {
            ExecutionStatus.SUCCEEDED,
            ExecutionStatus.FAILED,
            ExecutionStatus.CANCELLED,
        }:
            return f"non-terminal status {backend_result.status!r}"
        if not isinstance(backend_result.started_at, datetime) or not isinstance(
            backend_result.finished_at, datetime
        ):
            return "started_at and finished_at must be datetimes"
        if backend_result.started_at.tzinfo is None or backend_result.finished_at.tzinfo is None:
            return "started_at and finished_at must be timezone-aware datetimes"
        if (
            backend_result.started_at.utcoffset() is None
            or backend_result.finished_at.utcoffset() is None
        ):
            return "started_at and finished_at must be timezone-aware datetimes"
        if backend_result.finished_at < backend_result.started_at:
            return "finished_at precedes started_at"
        if isinstance(backend_result.total, bool) or not isinstance(backend_result.total, int):
            return "total must be an integer"
        if isinstance(backend_result.completed, bool) or not isinstance(
            backend_result.completed, int
        ):
            return "completed must be an integer"
        for field_name, value in (
            ("messages", backend_result.messages),
            ("log", backend_result.log),
        ):
            if not isinstance(value, tuple) or not all(isinstance(item, str) for item in value):
                return f"{field_name} must be a tuple of strings"
        expected_entries = len(prepared.entries)
        if backend_result.total != expected_entries:
            return f"total {backend_result.total} does not match {expected_entries} planned entries"
        if not 0 <= backend_result.completed <= backend_result.total:
            return "completed is outside 0..total"
        if not isinstance(backend_result.entries, tuple):
            return "entries must be a tuple"
        if len(backend_result.entries) != expected_entries:
            return "result entries do not match the validated plan size"

        plan_by_key = {
            (entry.source, entry.package_id, entry.installation): entry
            for entry in prepared.entries
        }
        seen: set[tuple[BackendKind, str, str]] = set()
        for result_entry in backend_result.entries:
            if not isinstance(result_entry, ExecutionEntryResult):
                return "result contains a non-ExecutionEntryResult entry"
            if not isinstance(result_entry.source, BackendKind) or not all(
                isinstance(value, str)
                for value in (result_entry.package_id, result_entry.name, result_entry.installation)
            ):
                return "result entry contains invalid identity fields"
            key = (result_entry.source, result_entry.package_id, result_entry.installation)
            expected = plan_by_key.get(key)
            if expected is None:
                return f"result entry {key!r} is not in the validated plan"
            if key in seen:
                return f"result contains duplicate entry {key!r}"
            if result_entry.name != expected.name:
                return f"result entry name for {key!r} does not match the validated plan"
            if not isinstance(result_entry.status, ExecutionStatus):
                return f"result entry {key!r} has an invalid status"
            if not isinstance(result_entry.message, str):
                return f"result entry {key!r} message must be a string"
            if result_entry.error is not None and not isinstance(
                result_entry.error, StructuredExecutionError
            ):
                return f"result entry {key!r} has an invalid error"
            seen.add(key)
        if seen != set(plan_by_key):
            return "result entries are missing from the validated plan"

        entry_statuses = [entry.status for entry in backend_result.entries]
        succeeded_entries = sum(status is ExecutionStatus.SUCCEEDED for status in entry_statuses)
        if backend_result.status is ExecutionStatus.SUCCEEDED:
            if backend_result.error is not None:
                return "successful result must not contain an error"
            if any(status is not ExecutionStatus.SUCCEEDED for status in entry_statuses):
                return "successful result contains a non-successful entry"
            if backend_result.completed != backend_result.total:
                return "successful result did not complete every entry"
        elif backend_result.status is ExecutionStatus.FAILED:
            if not isinstance(backend_result.error, StructuredExecutionError):
                return "failed result must contain a structured error"
            if any(
                status
                not in {
                    ExecutionStatus.SUCCEEDED,
                    ExecutionStatus.FAILED,
                    ExecutionStatus.PENDING,
                }
                for status in entry_statuses
            ):
                return "failed result contains an invalid entry status"
        elif backend_result.status is ExecutionStatus.CANCELLED:
            if backend_result.error is not None:
                return "cancelled result must not contain an error"
            if any(
                status not in {ExecutionStatus.SUCCEEDED, ExecutionStatus.CANCELLED}
                for status in entry_statuses
            ):
                return "cancelled result contains an invalid entry status"

        if backend_result.completed != succeeded_entries:
            return "completed count does not match the number of successful entries"
        return None

    def execute(
        self,
        request: ExecutionRequest,
        *,
        progress: Callable[[ExecutionProgress], None] | None = None,
    ) -> ExecutionResult:
        """Validate and execute a request with the configured backend.

        Validation/confirmation/conflict failures raise typed errors. Runtime
        failures inside the backend are converted into structured results.
        Cancellation requested before a terminal outcome takes precedence over
        success or backend failure.
        """
        if not self._lock.acquire(blocking=False):
            with self._state_lock:
                if self._cancel_event is None:
                    self._armed_cancel_event = None
            raise ConcurrentPackageManagerError("Another CachyPilot execution is already running.")

        log_lines: list[str] = []
        cancel_event = threading.Event()
        with self._state_lock:
            if self._armed_cancel_event is not None:
                cancel_event = self._armed_cancel_event
                self._armed_cancel_event = None
            self._cancel_event = cancel_event

        try:
            started_at = self._clock()
            plan = request.plan if isinstance(request, TransactionPlan) else None
            plan_entries = plan.entries if plan is not None else ()
            total = len(plan_entries)

            def emit_progress(event: ExecutionProgress) -> None:
                if progress is not None:
                    progress(event)

            def log(message: str) -> None:
                log_lines.append(message)
                self._logger.info("%s", message)

            def service_event(
                status: ExecutionStatus,
                phase: ExecutionPhase,
                message: str,
                completed: int = 0,
                error: StructuredExecutionError | None = None,
            ) -> None:
                emit_progress(
                    ExecutionProgress(
                        status=status,
                        phase=phase,
                        completed=completed,
                        total=total,
                        message=message,
                        percent=(completed / total * 100.0) if total else 0.0,
                        timestamp=self._clock(),
                        simulated=self.is_simulated,
                        error=error,
                    )
                )

            def cancellation_result(
                entries: tuple[Update, ...],
                phase: ExecutionPhase,
                *,
                completed: int = 0,
                message: str = "Execution cancelled.",
                note: str | None = None,
            ) -> ExecutionResult:
                finished_at = self._clock()
                if note:
                    log(note)
                entry_results = tuple(
                    ExecutionEntryResult(
                        package_id=entry.package_id,
                        name=entry.name,
                        source=entry.source,
                        installation=entry.installation,
                        status=ExecutionStatus.CANCELLED,
                        message="Cancelled before completion.",
                    )
                    for entry in entries
                )
                emit_progress(
                    ExecutionProgress(
                        status=ExecutionStatus.CANCELLED,
                        phase=phase,
                        completed=completed,
                        total=total,
                        message=message,
                        percent=(completed / total * 100.0) if total else 0.0,
                        timestamp=finished_at,
                        simulated=self.is_simulated,
                    )
                )
                log(f"execution cancelled at {phase.value}: {message}")
                return ExecutionResult(
                    status=ExecutionStatus.CANCELLED,
                    entries=entry_results,
                    started_at=started_at,
                    finished_at=finished_at,
                    simulated=self.is_simulated,
                    total=total,
                    completed=completed,
                    error=None,
                    messages=(message,),
                    log=tuple(log_lines),
                )

            def failed_result(
                entries: tuple[Update, ...],
                error: StructuredExecutionError,
                *,
                phase: ExecutionPhase = ExecutionPhase.APPLYING,
            ) -> ExecutionResult:
                finished_at = self._clock()
                failed_entries = tuple(
                    ExecutionEntryResult(
                        package_id=entry.package_id,
                        name=entry.name,
                        source=entry.source,
                        installation=entry.installation,
                        status=ExecutionStatus.FAILED,
                        message=error.message,
                        error=error,
                    )
                    for entry in entries
                )
                emit_progress(
                    ExecutionProgress(
                        status=ExecutionStatus.FAILED,
                        phase=phase,
                        completed=0,
                        total=total,
                        message=error.message,
                        percent=0.0,
                        timestamp=finished_at,
                        simulated=self.is_simulated,
                        error=error,
                    )
                )
                log(f"execution failed [{error.code}]: {error.message}")
                return ExecutionResult(
                    status=ExecutionStatus.FAILED,
                    entries=failed_entries,
                    started_at=started_at,
                    finished_at=finished_at,
                    simulated=self.is_simulated,
                    total=total,
                    completed=0,
                    error=error,
                    messages=(error.message,),
                    log=tuple(log_lines),
                )

            if cancel_event.is_set():
                return cancellation_result(
                    plan_entries,
                    ExecutionPhase.VALIDATING,
                    message="Execution cancelled before validation.",
                )

            service_event(
                ExecutionStatus.RUNNING,
                ExecutionPhase.VALIDATING,
                "Validating transaction request and explicit confirmation (simulated)."
                if self.is_simulated
                else "Validating transaction request and explicit confirmation.",
            )
            if cancel_event.is_set():
                return cancellation_result(
                    plan_entries,
                    ExecutionPhase.VALIDATING,
                    message="Execution cancelled during validation.",
                )

            try:
                prepared = self.prepare(request)
            except Exception:
                if cancel_event.is_set():
                    return cancellation_result(
                        plan_entries,
                        ExecutionPhase.VALIDATING,
                        message="Execution cancelled during validation.",
                    )
                raise
            if cancel_event.is_set():
                return cancellation_result(
                    prepared.entries,
                    ExecutionPhase.VALIDATING,
                    message="Execution cancelled during validation.",
                )
            log(f"request validated at {prepared.validated_at.isoformat()}")

            service_event(
                ExecutionStatus.RUNNING,
                ExecutionPhase.CONFLICT_CHECK,
                "Checking for conflicting package-manager activity.",
            )
            if cancel_event.is_set():
                return cancellation_result(
                    prepared.entries,
                    ExecutionPhase.CONFLICT_CHECK,
                    message="Execution cancelled during process inspection.",
                )

            try:
                inspection = self.check_conflicts()
            except Exception as exc:
                if cancel_event.is_set():
                    return cancellation_result(
                        prepared.entries,
                        ExecutionPhase.CONFLICT_CHECK,
                        message="Execution cancelled during process inspection.",
                    )
                log(f"process inspection failed: {exc}")
                raise ProcessInspectionError(f"Package-manager inspection failed: {exc}") from exc
            if cancel_event.is_set():
                return cancellation_result(
                    prepared.entries,
                    ExecutionPhase.CONFLICT_CHECK,
                    message="Execution cancelled during process inspection.",
                )
            if not isinstance(inspection, ProcessInspection):
                raise ProcessInspectionError(
                    "Package-manager inspection returned an invalid result."
                )
            if inspection.conflicts:
                names = ", ".join(inspection.conflicts)
                message = (
                    f"Conflicting package-manager activity is present: {names}. "
                    "Wait for it to finish and try again."
                )
                if inspection.problems:
                    message += " Inspection was also incomplete: " + "; ".join(inspection.problems)
                log(f"conflict check failed: {names}")
                raise ConcurrentPackageManagerError(message)
            if inspection.problems:
                problems = "; ".join(inspection.problems)
                log(f"process inspection incomplete: {problems}")
                raise ProcessInspectionError(
                    "Package-manager inspection is incomplete: "
                    f"{problems}. Conflict status could not be verified."
                )
            log("conflict check passed")
            if cancel_event.is_set():
                return cancellation_result(
                    prepared.entries,
                    ExecutionPhase.CONFLICT_CHECK,
                    message="Execution cancelled before backend start.",
                )

            log(f"starting backend {self._backend.name} (simulated={self.is_simulated})")
            try:
                backend_result = self._backend.execute(
                    prepared,
                    progress=emit_progress,
                    cancel_event=cancel_event,
                    log=log,
                )
            except Exception as exc:
                if cancel_event.is_set():
                    log(f"backend raised after cancellation was requested: {exc}")
                    return cancellation_result(
                        prepared.entries,
                        ExecutionPhase.APPLYING,
                        message="Execution cancelled.",
                    )
                error = StructuredExecutionError(
                    code="backend_failure",
                    message=f"Execution backend failed: {exc}",
                    detail=type(exc).__name__,
                )
                log(f"backend failure: {exc}")
                return failed_result(prepared.entries, error)

            if not isinstance(backend_result, ExecutionResult):
                if cancel_event.is_set():
                    return cancellation_result(
                        prepared.entries,
                        ExecutionPhase.APPLYING,
                        message="Execution cancelled.",
                    )
                error = StructuredExecutionError(
                    code="invalid_backend_result",
                    message="Execution backend returned an invalid result: "
                    "backend did not return an ExecutionResult",
                )
                log(f"invalid backend result: {error.message}")
                return failed_result(prepared.entries, error)

            try:
                invalid_reason = self._validate_backend_result(backend_result, prepared)
            except Exception as exc:
                # Defensive boundary: arbitrary malformed backend results must
                # become structured failures, never escape into the GUI.
                invalid_reason = f"validation failed ({type(exc).__name__}: {exc})"
            if invalid_reason is not None:
                if cancel_event.is_set():
                    return cancellation_result(
                        prepared.entries,
                        ExecutionPhase.APPLYING,
                        message="Execution cancelled.",
                    )
                error = StructuredExecutionError(
                    code="invalid_backend_result",
                    message=f"Execution backend returned an invalid result: {invalid_reason}",
                )
                log(f"invalid backend result: {invalid_reason}")
                return failed_result(prepared.entries, error)

            with self._state_lock:
                cancelled_now = cancel_event.is_set()
                if not cancelled_now and backend_result.status is ExecutionStatus.SUCCEEDED:
                    # Claim the successful terminal state while holding the
                    # state lock so a concurrent cancel() cannot be accepted
                    # after the final success check.
                    if self._cancel_event is cancel_event:
                        self._cancel_event = None
                    if self._armed_cancel_event is cancel_event:
                        self._armed_cancel_event = None
            if cancelled_now and backend_result.status is not ExecutionStatus.CANCELLED:
                return cancellation_result(
                    prepared.entries,
                    ExecutionPhase.APPLYING,
                    message="Execution cancelled.",
                )
            if backend_result.status is ExecutionStatus.SUCCEEDED:
                log("execution completed successfully (simulated)")
            # Preserve backend log messages plus orchestration log lines.
            return ExecutionResult(
                status=backend_result.status,
                entries=backend_result.entries,
                started_at=backend_result.started_at,
                finished_at=backend_result.finished_at,
                simulated=backend_result.simulated,
                total=backend_result.total,
                completed=backend_result.completed,
                error=backend_result.error,
                messages=backend_result.messages,
                log=tuple(log_lines) + tuple(backend_result.log),
            )
        finally:
            with self._state_lock:
                if self._cancel_event is cancel_event:
                    self._cancel_event = None
                if self._armed_cancel_event is cancel_event:
                    self._armed_cancel_event = None
            self._lock.release()
