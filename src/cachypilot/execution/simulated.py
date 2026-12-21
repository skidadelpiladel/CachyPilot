"""Simulated execution backend for dry runs and GUI previews.

This backend never imports the shell layer, never spawns processes, never
requires privileges and never changes the system. All emitted events are
marked ``simulated=True``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from ..core.models import Update
from .models import (
    ExecutionEntryResult,
    ExecutionError,
    ExecutionPhase,
    ExecutionProgress,
    ExecutionResult,
    ExecutionStatus,
    ValidatedExecution,
)

LOGGER = logging.getLogger("cachypilot.execution.simulated")

SIMULATION_SCENARIOS = ("success", "failure", "cancelled")


class SimulatedExecutionBackend:
    """Produces deterministic simulated progress, failure or cancellation."""

    name = "simulated"
    is_simulated = True

    def __init__(
        self,
        *,
        scenario: str = "success",
        delay: float = 0.01,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if scenario not in SIMULATION_SCENARIOS:
            raise ValueError(f"unknown simulation scenario: {scenario!r}")
        self._scenario = scenario
        self._delay = max(float(delay), 0.0)
        self._clock = clock or (lambda: datetime.now(UTC))

    @property
    def scenario(self) -> str:
        return self._scenario

    def _wait(self, cancel_event: threading.Event) -> bool:
        """Sleep a small simulated step. Returns True if cancellation fired."""
        if self._delay and cancel_event.wait(self._delay):
            return True
        return cancel_event.is_set()

    def _progress(
        self,
        *,
        status: ExecutionStatus,
        phase: ExecutionPhase,
        completed: int,
        total: int,
        message: str,
        entry: Update | None = None,
        percent: float | None = None,
        error: ExecutionError | None = None,
    ) -> ExecutionProgress:
        if percent is None:
            percent = (completed / total * 100.0) if total else 100.0
        return ExecutionProgress(
            status=status,
            phase=phase,
            completed=completed,
            total=total,
            message=message,
            current_package=entry.name if entry else "",
            source=entry.source if entry else None,
            percent=round(percent, 1),
            timestamp=self._clock(),
            simulated=True,
            error=error,
        )

    def execute(
        self,
        execution: ValidatedExecution,
        *,
        progress: Callable[[ExecutionProgress], None],
        cancel_event: threading.Event,
        log: Callable[[str], None],
    ) -> ExecutionResult:
        started_at = self._clock()
        entries = execution.entries
        total = len(entries)
        entry_results: dict[int, ExecutionEntryResult] = {}
        messages: list[str] = []
        completed = 0
        stage_index = 0
        stages: tuple[tuple[ExecutionPhase, str], ...] = (
            (ExecutionPhase.DOWNLOADING, "Downloading (simulated)"),
            (ExecutionPhase.PREPARING, "Preparing (simulated)"),
            (ExecutionPhase.APPLYING, "Applying (simulated)"),
            (ExecutionPhase.VERIFYING, "Verifying (simulated)"),
        )
        stage_count = len(stages)
        total_steps = max(total * stage_count, 1)
        log(f"simulation started: scenario={self._scenario}, packages={total}")

        def emit(event: ExecutionProgress) -> None:
            progress(event)
            if event.status is ExecutionStatus.FAILED and event.error:
                log(f"error [{event.error.code}]: {event.error.message}")
            elif (
                event.phase is not ExecutionPhase.COMPLETED
                or event.status is not ExecutionStatus.RUNNING
            ):
                log(f"{event.phase.value}: {event.message}")

        def finish(
            final_status: ExecutionStatus,
            *,
            error: ExecutionError | None = None,
        ) -> ExecutionResult:
            final_entries: list[ExecutionEntryResult] = []
            for index, entry in enumerate(entries):
                existing = entry_results.get(index)
                if existing is not None:
                    final_entries.append(existing)
                else:
                    entry_status = (
                        ExecutionStatus.CANCELLED
                        if final_status is ExecutionStatus.CANCELLED
                        else ExecutionStatus.PENDING
                    )
                    final_entries.append(
                        ExecutionEntryResult(
                            package_id=entry.package_id,
                            name=entry.name,
                            source=entry.source,
                            installation=entry.installation,
                            status=entry_status,
                            message=(
                                "not processed (cancelled)"
                                if entry_status is ExecutionStatus.CANCELLED
                                else "not processed"
                            ),
                        )
                    )
            finished_at = self._clock()
            log(f"simulation finished: status={final_status.value}, completed={completed}/{total}")
            return ExecutionResult(
                status=final_status,
                entries=tuple(final_entries),
                started_at=started_at,
                finished_at=finished_at,
                simulated=True,
                total=total,
                completed=completed,
                error=error,
                messages=tuple(messages),
                log=(),
            )

        if self._scenario == "cancelled":
            # Cancellation is requested by the simulation itself at the start.
            cancel_event.set()

        for index, entry in enumerate(entries):
            for phase, label in stages:
                if cancel_event.is_set():
                    cancelled_event = self._progress(
                        status=ExecutionStatus.CANCELLED,
                        phase=phase,
                        completed=completed,
                        total=total,
                        message="Simulation cancelled (simulated).",
                        entry=entry,
                    )
                    emit(cancelled_event)
                    messages.append("Simulation cancelled before completion.")
                    return finish(ExecutionStatus.CANCELLED)

                if (
                    self._scenario == "failure"
                    and index == total - 1
                    and phase is ExecutionPhase.APPLYING
                ):
                    error = ExecutionError(
                        code="simulated_failure",
                        message=f"Simulated failure while applying {entry.name}.",
                        source=entry.source,
                        package_id=entry.package_id,
                    )
                    entry_results[index] = ExecutionEntryResult(
                        package_id=entry.package_id,
                        name=entry.name,
                        source=entry.source,
                        installation=entry.installation,
                        status=ExecutionStatus.FAILED,
                        message=error.message,
                        error=error,
                    )
                    failed_event = self._progress(
                        status=ExecutionStatus.FAILED,
                        phase=ExecutionPhase.APPLYING,
                        completed=completed,
                        total=total,
                        message=error.message,
                        entry=entry,
                        error=error,
                    )
                    emit(failed_event)
                    messages.append(error.message)
                    log(f"simulated failure on {entry.name}")
                    return finish(ExecutionStatus.FAILED, error=error)

                stage_index += 1
                percent = (completed * stage_count + stage_index - 1) / total_steps * 100.0
                event = self._progress(
                    status=ExecutionStatus.RUNNING,
                    phase=phase,
                    completed=completed,
                    total=total,
                    message=f"{label}: {entry.name}",
                    entry=entry,
                    percent=percent,
                )
                emit(event)
                if self._wait(cancel_event):
                    cancel_event.set()
                    cancelled_event = self._progress(
                        status=ExecutionStatus.CANCELLED,
                        phase=phase,
                        completed=completed,
                        total=total,
                        message="Simulation cancelled (simulated).",
                        entry=entry,
                    )
                    emit(cancelled_event)
                    messages.append("Simulation cancelled.")
                    return finish(ExecutionStatus.CANCELLED)

            if cancel_event.is_set():
                cancelled_event = self._progress(
                    status=ExecutionStatus.CANCELLED,
                    phase=ExecutionPhase.VERIFYING,
                    completed=completed,
                    total=total,
                    message="Simulation cancelled (simulated).",
                    entry=entry,
                )
                emit(cancelled_event)
                messages.append("Simulation cancelled.")
                return finish(ExecutionStatus.CANCELLED)

            completed += 1
            entry_results[index] = ExecutionEntryResult(
                package_id=entry.package_id,
                name=entry.name,
                source=entry.source,
                installation=entry.installation,
                status=ExecutionStatus.SUCCEEDED,
                message="Simulated update completed.",
            )

        # Final cancellation check before claiming success; a cancellation
        # requested after the last simulated wait must not be reported as success.
        if cancel_event.is_set():
            cancelled_event = self._progress(
                status=ExecutionStatus.CANCELLED,
                phase=ExecutionPhase.COMPLETED,
                completed=completed,
                total=total,
                message="Simulation cancelled before completion (simulated).",
            )
            emit(cancelled_event)
            messages.append("Simulation cancelled before completion.")
            return finish(ExecutionStatus.CANCELLED)

        completed_event = self._progress(
            status=ExecutionStatus.SUCCEEDED,
            phase=ExecutionPhase.COMPLETED,
            completed=total,
            total=total,
            message="Simulation completed successfully (no changes were made).",
            percent=100.0,
        )
        emit(completed_event)
        messages.append("Simulation completed successfully; no system changes were made.")
        return finish(ExecutionStatus.SUCCEEDED)
