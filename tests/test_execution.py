"""Execution architecture, safety validation and simulated dry-run tests."""

from __future__ import annotations

import ast
import os
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cachypilot.backends.base import PackageBackend
from cachypilot.core.errors import (
    ConcurrentPackageManagerError,
    ConfirmationRequiredError,
    InvalidExecutionRequestError,
    InvalidSelectionError,
    ProcessInspectionError,
    StaleTransactionError,
    StaleUpdateResultError,
    TransactionSourceUnavailableError,
)
from cachypilot.core.models import BackendKind, Package, Update
from cachypilot.execution import (
    CLOCK_SKEW_TOLERANCE,
    MAX_EXECUTION_RESULT_AGE,
    ExecutionEntryResult,
    ExecutionError,
    ExecutionPhase,
    ExecutionRequest,
    ExecutionResult,
    ExecutionService,
    ExecutionStatus,
    InspectionOutcome,
    NullProcessInspector,
    ProcessInspection,
    ProcProcessInspector,
    SimulatedExecutionBackend,
)
from cachypilot.transactions import (
    DEFAULT_MAX_RESULT_AGE,
    TransactionPlan,
    create_transaction_plan,
)
from cachypilot.updates import BackendCheckStatus, SourceStatus, UpdateCheckResult
from fakes import FakeRunner, make_which

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


class StubBackend(PackageBackend):
    _default_executable = "stub"

    def __init__(self, kind: BackendKind, *, available: bool = True) -> None:
        self.kind = kind
        self.runner = FakeRunner()
        super().__init__(runner=self.runner, which=make_which(["stub"] if available else []))

    def list_installed(self) -> list[Package]:
        return []

    def list_updates(self) -> list[Update]:
        return []


def make_backends(*, missing: set[BackendKind] | None = None) -> list[StubBackend]:
    missing = missing or set()
    return [StubBackend(kind) for kind in BackendKind if kind not in missing]


def sample_updates() -> list[Update]:
    return [
        Update("bash", "bash", "5.3.1-1", "5.3.2-1", BackendKind.PACMAN),
        Update("vlc", "vlc", "3.0.20-1", "3.0.21-1", BackendKind.PACMAN),
        Update("spotify", "spotify", "1.2.63-1", "1.2.64-1", BackendKind.AUR, "AUR"),
        Update(
            "org.gimp.GIMP",
            "GIMP",
            "2.10.38",
            "2.10.40",
            BackendKind.FLATPAK,
            "flathub",
            installation="system",
        ),
        Update(
            "org.gimp.GIMP",
            "GIMP",
            "2.10.39",
            "2.10.40",
            BackendKind.FLATPAK,
            "flathub",
            installation="user",
        ),
    ]


def make_result(
    updates: list[Update] | None = None,
    *,
    finished_at: datetime = NOW,
    failed: dict[BackendKind, str] | None = None,
) -> UpdateCheckResult:
    updates = list(updates if updates is not None else sample_updates())
    failed = dict(failed or {})
    statuses: list[BackendCheckStatus] = []
    for kind in BackendKind:
        if kind in failed:
            statuses.append(
                BackendCheckStatus(
                    kind=kind, status=SourceStatus.FAILED, update_count=0, error=failed[kind]
                )
            )
        else:
            statuses.append(
                BackendCheckStatus(
                    kind=kind,
                    status=SourceStatus.SUCCESS,
                    update_count=sum(1 for update in updates if update.source is kind),
                )
            )
    return UpdateCheckResult(
        updates=tuple(updates),
        statuses=tuple(statuses),
        started_at=finished_at - timedelta(seconds=1),
        finished_at=finished_at,
    )


def make_plan(
    result: UpdateCheckResult | None = None,
    selected: list[tuple[BackendKind, str, str]] | None = None,
    *,
    backends: list[StubBackend] | None = None,
    now: datetime = NOW,
) -> TransactionPlan:
    result = result or make_result()
    if selected is None:
        selected = [update.key for update in result.updates]
    return create_transaction_plan(
        result,
        selected,
        confirmed=True,
        backends=backends if backends is not None else make_backends(),
        now=now,
    )


def make_service(
    *,
    scenario: str = "success",
    delay: float = 0.0,
    inspector=None,
    logger=None,
    clock=lambda: NOW,
) -> ExecutionService:
    backend = SimulatedExecutionBackend(scenario=scenario, delay=delay, clock=clock)
    return ExecutionService(
        backend,
        process_inspector=inspector or NullProcessInspector(),
        clock=clock,
        logger=logger,
    )


def make_request(
    plan: TransactionPlan | None = None,
    result: UpdateCheckResult | None = None,
    *,
    confirmed: bool = True,
    backends: list[StubBackend] | None = None,
    now: datetime = NOW,
) -> ExecutionRequest:
    result = result or make_result()
    plan = plan or make_plan(result, backends=backends)
    return ExecutionRequest.create(
        plan,
        result,
        backends=backends if backends is not None else make_backends(),
        confirmed=confirmed,
        now=now,
    )


class ActiveInspector:
    def __init__(
        self,
        active: tuple[str, ...] = (),
        problems: tuple[str, ...] = (),
    ) -> None:
        self.inspection = ProcessInspection(conflicts=active, problems=problems)

    def inspect(self) -> ProcessInspection:
        return self.inspection


class BlockingInspector:
    """Deterministic synchronization point during conflict inspection."""

    def __init__(self, inspection: ProcessInspection | None = None) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.inspection = inspection or ProcessInspection()

    def inspect(self) -> ProcessInspection:
        self.entered.set()
        assert self.release.wait(timeout=5.0)
        return self.inspection


class RealLookingBackend:
    name = "real"
    is_simulated = False

    def execute(self, execution, *, progress, cancel_event, log):  # pragma: no cover
        raise AssertionError("must never be called")


def make_scripted_service(script, *, inspector=None, clock=lambda: NOW) -> ExecutionService:
    """Create a service whose approved simulated backend runs a custom script."""
    backend = SimulatedExecutionBackend(delay=0.0, clock=clock)
    backend.execute = script
    return ExecutionService(
        backend,
        process_inspector=inspector or NullProcessInspector(),
        clock=clock,
    )


def make_execution_result(
    execution,
    *,
    status: ExecutionStatus = ExecutionStatus.SUCCEEDED,
    entry_status: ExecutionStatus | None = None,
    started_at: datetime = NOW,
    finished_at: datetime = NOW,
    simulated: bool = True,
    total: int | None = None,
    completed: int | None = None,
    error=None,
    entries: tuple[ExecutionEntryResult, ...] | None = None,
    messages: tuple[str, ...] = (),
    log: tuple[str, ...] = (),
) -> ExecutionResult:
    entry_status = entry_status or status
    if entries is None:
        entries = tuple(
            ExecutionEntryResult(
                package_id=entry.package_id,
                name=entry.name,
                source=entry.source,
                installation=entry.installation,
                status=entry_status,
                message="scripted",
            )
            for entry in execution.entries
        )
    if total is None:
        total = len(entries)
    if completed is None:
        completed = sum(item.status is ExecutionStatus.SUCCEEDED for item in entries)
    return ExecutionResult(
        status=status,
        entries=entries,
        started_at=started_at,
        finished_at=finished_at,
        simulated=simulated,
        total=total,
        completed=completed,
        error=error,
        messages=messages,
        log=log,
    )


class TestPlanImmutabilityAndValidation:
    def test_transaction_plan_is_frozen(self) -> None:
        plan = make_plan()
        with pytest.raises(AttributeError):
            plan.full_system_upgrade = False  # type: ignore[misc]
        with pytest.raises(AttributeError):
            plan.entries[0].available_version = "9.9"  # type: ignore[misc]

    @pytest.mark.parametrize("confirmed", [False, 1, "false"])
    def test_missing_confirmation_is_rejected(self, confirmed: object) -> None:
        request = make_request(confirmed=confirmed)  # type: ignore[arg-type]
        service = make_service()
        with pytest.raises(ConfirmationRequiredError):
            service.prepare(request)
        with pytest.raises(ConfirmationRequiredError):
            service.execute(request)
        assert not service.is_running

    def test_rejects_non_request_object(self) -> None:
        service = make_service()
        with pytest.raises(InvalidExecutionRequestError):
            service.prepare(object())  # type: ignore[arg-type]

    def test_real_execution_backend_is_refused(self) -> None:
        with pytest.raises(InvalidExecutionRequestError, match="not implemented"):
            ExecutionService(RealLookingBackend())

    def test_empty_plan_is_rejected(self) -> None:
        result = make_result()
        empty_plan = TransactionPlan(
            entries=(),
            warnings=(),
            created_at=NOW,
            result_finished_at=result.finished_at,
            full_system_upgrade=False,
            sources=(),
        )
        request = ExecutionRequest.create(
            empty_plan, result, make_backends(), confirmed=True, now=NOW
        )
        with pytest.raises(InvalidSelectionError):
            make_service().prepare(request)

    def test_stale_result_is_rejected(self) -> None:
        old = NOW - DEFAULT_MAX_RESULT_AGE - timedelta(seconds=1)
        old_result = make_result(finished_at=old)
        backends = make_backends()
        plan = create_transaction_plan(
            old_result,
            [update.key for update in old_result.updates],
            confirmed=True,
            backends=backends,
            now=old,
        )
        request = ExecutionRequest.create(plan, old_result, backends, confirmed=True, now=NOW)
        with pytest.raises(StaleUpdateResultError):
            make_service().prepare(request)

    def test_stale_plan_is_rejected_even_when_result_is_fresh(self) -> None:
        result = make_result(finished_at=NOW - timedelta(minutes=14, seconds=40))
        plan = make_plan(result, now=NOW - timedelta(minutes=15, seconds=1))
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(StaleTransactionError, match="plan is stale"):
            make_service().prepare(request)

    def test_result_exactly_at_max_age_is_accepted(self) -> None:
        boundary = NOW - DEFAULT_MAX_RESULT_AGE
        result = make_result(finished_at=boundary)
        plan = make_plan(result, now=boundary)
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        assert make_service().prepare(request).plan is plan

    def test_service_maximum_age_matches_default(self) -> None:
        assert MAX_EXECUTION_RESULT_AGE == DEFAULT_MAX_RESULT_AGE

    def test_caller_cannot_increase_max_age(self) -> None:
        result = make_result()
        plan = make_plan(result)
        request = ExecutionRequest.create(
            plan,
            result,
            make_backends(),
            confirmed=True,
            now=NOW,
            max_age=timedelta(days=1),
        )
        with pytest.raises(InvalidExecutionRequestError, match="cannot exceed"):
            make_service().prepare(request)

    def test_stricter_caller_max_age_is_enforced(self) -> None:
        old = NOW - timedelta(minutes=6)
        result = make_result(finished_at=old)
        plan = make_plan(result, now=old)
        request = ExecutionRequest.create(
            plan,
            result,
            make_backends(),
            confirmed=True,
            now=NOW,
            max_age=timedelta(minutes=5),
        )
        with pytest.raises(StaleUpdateResultError):
            make_service().prepare(request)

    def test_future_result_timestamp_is_rejected(self) -> None:
        future = NOW + CLOCK_SKEW_TOLERANCE + timedelta(seconds=1)
        result = make_result(finished_at=future)
        plan = make_plan(result, now=future)
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(StaleUpdateResultError, match="future"):
            make_service().prepare(request)

    def test_future_result_within_clock_skew_is_accepted(self) -> None:
        future = NOW + CLOCK_SKEW_TOLERANCE
        result = make_result(finished_at=future)
        plan = make_plan(result, now=NOW)
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        assert make_service().prepare(request).plan is plan

    def test_future_plan_timestamp_is_rejected(self) -> None:
        result = make_result()
        future = NOW + CLOCK_SKEW_TOLERANCE + timedelta(seconds=1)
        plan = make_plan(result, now=future)
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(StaleTransactionError, match="future"):
            make_service().prepare(request)

    def test_future_plan_within_clock_skew_is_accepted(self) -> None:
        result = make_result()
        future = NOW + CLOCK_SKEW_TOLERANCE
        plan = make_plan(result, now=future)
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        assert make_service().prepare(request).plan is plan

    def test_plan_created_far_before_result_is_rejected(self) -> None:
        result = make_result()
        early = NOW - CLOCK_SKEW_TOLERANCE - timedelta(seconds=1)
        plan = replace(make_plan(result), created_at=early)
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(StaleTransactionError, match="predates"):
            make_service().prepare(request)

    def test_request_clock_must_match_service_clock(self) -> None:
        result = make_result()
        plan = make_plan(result)
        request = ExecutionRequest.create(
            plan,
            result,
            make_backends(),
            confirmed=True,
            now=NOW + timedelta(hours=1),
        )
        with pytest.raises(InvalidExecutionRequestError, match="inconsistent"):
            make_service().prepare(request)

    def test_prepare_clock_override_must_match_service_clock(self) -> None:
        request = make_request()
        with pytest.raises(InvalidExecutionRequestError, match="inconsistent"):
            make_service().prepare(request, now=NOW + timedelta(hours=1))

    @pytest.mark.parametrize("bad_value", [NOW.replace(tzinfo=None), "not-a-datetime"])
    def test_malformed_request_clock_is_rejected(self, bad_value) -> None:
        result = make_result()
        plan = make_plan(result)
        request = ExecutionRequest.create(
            plan,
            result,
            make_backends(),
            confirmed=True,
            now=bad_value,  # type: ignore[arg-type]
        )
        with pytest.raises(InvalidExecutionRequestError, match="timezone-aware datetime"):
            make_service().prepare(request)

    @pytest.mark.parametrize(
        ("field_name", "bad_value"),
        [
            ("started_at", NOW.replace(tzinfo=None)),
            ("finished_at", NOW.replace(tzinfo=None)),
            ("started_at", "not-a-datetime"),
            ("finished_at", "not-a-datetime"),
        ],
    )
    def test_malformed_result_timestamps_are_rejected(self, field_name, bad_value) -> None:
        result = make_result()
        plan = make_plan(result)
        bad_result = replace(result, **{field_name: bad_value})
        request = ExecutionRequest.create(
            plan, bad_result, make_backends(), confirmed=True, now=NOW
        )
        with pytest.raises(InvalidExecutionRequestError, match="timezone-aware datetime"):
            make_service().prepare(request)

    @pytest.mark.parametrize(
        ("field_name", "bad_value"),
        [
            ("created_at", NOW.replace(tzinfo=None)),
            ("result_finished_at", NOW.replace(tzinfo=None)),
            ("created_at", "not-a-datetime"),
            ("result_finished_at", "not-a-datetime"),
        ],
    )
    def test_malformed_plan_timestamps_are_rejected(self, field_name, bad_value) -> None:
        result = make_result()
        plan = replace(make_plan(result), **{field_name: bad_value})
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(InvalidExecutionRequestError, match="timezone-aware datetime"):
            make_service().prepare(request)

    def test_malformed_prepare_clock_override_is_rejected(self) -> None:
        with pytest.raises(InvalidExecutionRequestError, match="timezone-aware datetime"):
            make_service().prepare(make_request(), now=NOW.replace(tzinfo=None))
        with pytest.raises(InvalidExecutionRequestError, match="timezone-aware datetime"):
            make_service().prepare(make_request(), now="not-a-datetime")  # type: ignore[arg-type]

    def test_malformed_service_clock_is_rejected(self) -> None:
        service = make_service(clock=lambda: NOW.replace(tzinfo=None))
        with pytest.raises(InvalidExecutionRequestError, match="service clock"):
            service.prepare(make_request())

    def test_execute_rejects_malformed_timestamp_as_typed_error(self) -> None:
        result = make_result()
        plan = make_plan(result)
        bad_result = replace(result, finished_at=NOW.replace(tzinfo=None))
        request = ExecutionRequest.create(
            plan, bad_result, make_backends(), confirmed=True, now=NOW
        )
        service = make_service()
        with pytest.raises(InvalidExecutionRequestError, match="timezone-aware datetime"):
            service.execute(request)
        assert not service.is_running

    @pytest.mark.parametrize(
        ("mutator", "message"),
        [
            (
                lambda plan: replace(plan, entries=("not-an-update",)),
                "entries must be a tuple of Update",
            ),
            (
                lambda plan: replace(plan, entries=list(plan.entries)),
                "entries must be a tuple of Update",
            ),
            (
                lambda plan: replace(plan, warnings=("ok", 3)),
                "warnings must be a tuple of strings",
            ),
            (
                lambda plan: replace(plan, warnings=["not", "a", "tuple"]),
                "warnings must be a tuple of strings",
            ),
            (
                lambda plan: replace(plan, full_system_upgrade=1),
                "full_system_upgrade must be a bool",
            ),
        ],
    )
    def test_malformed_plan_metadata_is_rejected(self, mutator, message) -> None:
        result = make_result()
        plan = mutator(make_plan(result))
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(InvalidExecutionRequestError, match=message):
            make_service().prepare(request)

    @pytest.mark.parametrize("bad_backends", ([object()], "not-a-sequence"))
    def test_malformed_request_backends_are_rejected(self, bad_backends) -> None:
        result = make_result()
        plan = make_plan(result)
        request = ExecutionRequest.create(
            plan,
            result,
            bad_backends,  # type: ignore[arg-type]
            confirmed=True,
            now=NOW,
        )
        with pytest.raises(InvalidExecutionRequestError, match="PackageBackend"):
            make_service().prepare(request)

    def test_plan_from_different_result_is_rejected(self) -> None:
        result = make_result()
        plan = make_plan(result)
        other = make_result(finished_at=NOW + timedelta(seconds=1))
        request = ExecutionRequest.create(plan, other, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(StaleTransactionError, match="different update-check"):
            make_service().prepare(request)

    def test_changed_package_version_is_rejected(self) -> None:
        result = make_result()
        backends = make_backends()
        plan = make_plan(result, backends=backends)
        # Same finish time, but the package now offers a different version.
        changed_updates = list(result.updates)
        first = changed_updates[0]
        changed_updates[0] = Update(
            first.package_id,
            first.name,
            first.installed_version,
            "9.9.9-1",
            first.source,
            first.repository,
            first.ignored,
            first.installation,
        )
        changed = make_result(changed_updates)
        request = ExecutionRequest.create(plan, changed, backends, confirmed=True, now=NOW)
        with pytest.raises(StaleTransactionError, match="changed since the plan"):
            make_service().prepare(request)

    def test_changed_installed_version_is_rejected(self) -> None:
        result = make_result()
        backends = make_backends()
        plan = make_plan(result, backends=backends)
        changed_updates = list(result.updates)
        first = changed_updates[0]
        changed_updates[0] = Update(
            first.package_id,
            first.name,
            "5.3.0-1",
            first.available_version,
            first.source,
            first.repository,
            first.ignored,
            first.installation,
        )
        changed = make_result(changed_updates)
        request = ExecutionRequest.create(plan, changed, backends, confirmed=True, now=NOW)
        with pytest.raises(StaleTransactionError, match="changed since the plan"):
            make_service().prepare(request)

    def test_plan_entry_missing_from_result_is_stale(self) -> None:
        result = make_result()
        backends = make_backends()
        plan = make_plan(result, backends=backends)
        removed = make_result([u for u in result.updates if u.package_id != "spotify"])
        request = ExecutionRequest.create(plan, removed, backends, confirmed=True, now=NOW)
        with pytest.raises(StaleTransactionError, match="no longer present"):
            make_service().prepare(request)

    def test_inconsistent_plan_sources_metadata_is_rejected(self) -> None:
        result = make_result()
        base = make_plan(result)
        bad_plan = TransactionPlan(
            entries=base.entries,
            warnings=base.warnings,
            created_at=base.created_at,
            result_finished_at=base.result_finished_at,
            full_system_upgrade=base.full_system_upgrade,
            sources=base.sources[:-1],
        )
        request = ExecutionRequest.create(
            bad_plan, result, make_backends(), confirmed=True, now=NOW
        )
        with pytest.raises(InvalidExecutionRequestError, match="source metadata"):
            make_service().prepare(request)

    def test_unavailable_backend_is_rejected(self) -> None:
        result = make_result()
        backends = make_backends(missing={BackendKind.AUR})
        plan = make_plan(result, backends=make_backends())
        request = ExecutionRequest.create(plan, result, backends, confirmed=True, now=NOW)
        with pytest.raises(TransactionSourceUnavailableError):
            make_service().prepare(request)


class TestPacmanAndFlatpakSafety:
    def test_full_pacman_plan_is_accepted_and_flagged(self) -> None:
        result = make_result()
        plan = make_plan(result)
        prepared = make_service().prepare(make_request(plan, result))
        assert plan.full_system_upgrade is True
        assert len([u for u in prepared.entries if u.source is BackendKind.PACMAN]) == 2

    def test_pacman_plan_not_marked_full_system_is_rejected(self) -> None:
        result = make_result()
        base = make_plan(result)
        plan = TransactionPlan(
            entries=base.entries,
            warnings=base.warnings,
            created_at=base.created_at,
            result_finished_at=base.result_finished_at,
            full_system_upgrade=False,
            sources=base.sources,
        )
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(InvalidSelectionError, match="marked as a full-system"):
            make_service().prepare(request)

    def test_partial_pacman_plan_is_rejected(self) -> None:
        result = make_result()
        pacman_only_one = result.updates[0]
        plan = TransactionPlan(
            entries=(pacman_only_one,),
            warnings=(),
            created_at=NOW,
            result_finished_at=result.finished_at,
            full_system_upgrade=True,
            sources=(BackendKind.PACMAN,),
        )
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(InvalidSelectionError):
            make_service().prepare(request)

    def test_full_system_flag_without_pacman_is_rejected(self) -> None:
        result = make_result()
        flatpak_only = [u for u in result.updates if u.source is BackendKind.FLATPAK]
        plan = make_plan(result, [u.key for u in flatpak_only])
        bad_plan = TransactionPlan(
            entries=plan.entries,
            warnings=plan.warnings,
            created_at=plan.created_at,
            result_finished_at=plan.result_finished_at,
            full_system_upgrade=True,
            sources=plan.sources,
        )
        request = ExecutionRequest.create(
            bad_plan, result, make_backends(), confirmed=True, now=NOW
        )
        with pytest.raises(InvalidSelectionError, match="no pacman updates"):
            make_service().prepare(request)

    def test_flatpak_scope_is_required_and_preserved(self) -> None:
        result = make_result()
        flatpak_only = [u for u in result.updates if u.source is BackendKind.FLATPAK]
        plan = make_plan(result, [u.key for u in flatpak_only])
        prepared = make_service().prepare(make_request(plan, result))
        assert [(e.package_id, e.installation) for e in prepared.entries] == [
            ("org.gimp.GIMP", "system"),
            ("org.gimp.GIMP", "user"),
        ]
        assert plan.full_system_upgrade is False

    def test_flatpak_entry_without_scope_is_rejected(self) -> None:
        update = Update(
            "org.gimp.GIMP",
            "GIMP",
            "2.10.38",
            "2.10.40",
            BackendKind.FLATPAK,
            "flathub",
            installation="",
        )
        result = make_result([update])
        with pytest.raises(InvalidSelectionError, match="installation scope"):
            make_plan(result, [update.key])
        # Execution-time validation remains defense in depth for manually
        # constructed plans.
        plan = TransactionPlan(
            entries=(update,),
            warnings=(),
            created_at=NOW,
            result_finished_at=result.finished_at,
            full_system_upgrade=False,
            sources=(BackendKind.FLATPAK,),
        )
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(InvalidSelectionError, match="installation scope"):
            make_service().prepare(request)

    def test_flatpak_entry_with_unknown_scope_is_rejected(self) -> None:
        update = Update(
            "org.gimp.GIMP",
            "GIMP",
            "2.10.38",
            "2.10.40",
            BackendKind.FLATPAK,
            "flathub",
            installation="portable",
        )
        result = make_result([update])
        with pytest.raises(InvalidSelectionError, match="installation scope"):
            make_plan(result, [update.key])
        plan = TransactionPlan(
            entries=(update,),
            warnings=(),
            created_at=NOW,
            result_finished_at=result.finished_at,
            full_system_upgrade=False,
            sources=(BackendKind.FLATPAK,),
        )
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(InvalidSelectionError, match="installation scope"):
            make_service().prepare(request)

    def test_non_flatpak_entry_with_scope_is_rejected(self) -> None:
        update = Update(
            "spotify", "spotify", "1", "2", BackendKind.AUR, "AUR", installation="system"
        )
        result = make_result([update])
        with pytest.raises(InvalidSelectionError, match="must not declare"):
            make_plan(result, [update.key])
        plan = TransactionPlan(
            entries=(update,),
            warnings=(),
            created_at=NOW,
            result_finished_at=result.finished_at,
            full_system_upgrade=False,
            sources=(BackendKind.AUR,),
        )
        request = ExecutionRequest.create(plan, result, make_backends(), confirmed=True, now=NOW)
        with pytest.raises(InvalidSelectionError, match="must not declare"):
            make_service().prepare(request)


class TestConflictsAndCancellation:
    def test_active_package_manager_process_blocks_execution(self) -> None:
        service = make_service(inspector=ActiveInspector(("pacman", "yay")))
        request = make_request()
        events = []
        with pytest.raises(ConcurrentPackageManagerError, match="pacman, yay"):
            service.execute(request, progress=events.append)
        assert not service.is_running
        # Progress reached validation and conflict-check phases before failing.
        assert [event.phase for event in events] == [
            ExecutionPhase.VALIDATING,
            ExecutionPhase.CONFLICT_CHECK,
        ]

    def test_incomplete_inspection_blocks_execution_explicitly(self) -> None:
        service = make_service(
            inspector=ActiveInspector((), ("cannot inspect process directory /proc: denied",))
        )
        with pytest.raises(ProcessInspectionError, match="incomplete"):
            service.execute(make_request())
        assert not service.is_running

    def test_conflicts_with_incomplete_inspection_report_both(self) -> None:
        service = make_service(
            inspector=ActiveInspector(("pacman",), ("cannot read cmdline for process 9",))
        )
        with pytest.raises(ConcurrentPackageManagerError, match="incomplete"):
            service.execute(make_request())

    def test_second_execution_is_rejected_while_running(self) -> None:
        inspector = BlockingInspector()
        service = make_service(inspector=inspector)
        request = make_request()
        results = []
        errors = []

        def run() -> None:
            try:
                results.append(service.execute(request))
            except BaseException as exc:  # pragma: no cover - test plumbing
                errors.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        assert inspector.entered.wait(timeout=2.0)
        try:
            with pytest.raises(ConcurrentPackageManagerError, match="already running"):
                service.execute(request)
        finally:
            inspector.release.set()
            thread.join(timeout=5.0)
        assert not thread.is_alive()
        assert not errors
        assert len(results) == 1
        assert results[0].status is ExecutionStatus.SUCCEEDED
        assert not service.is_running

    def test_separate_service_instances_share_process_lock(self) -> None:
        inspector = BlockingInspector()
        first = make_service(inspector=inspector)
        second = make_service()
        request = make_request()
        results = []

        def run() -> None:
            results.append(first.execute(request))

        thread = threading.Thread(target=run)
        thread.start()
        assert inspector.entered.wait(timeout=2.0)
        try:
            with pytest.raises(ConcurrentPackageManagerError, match="already running"):
                second.execute(request)
        finally:
            inspector.release.set()
            thread.join(timeout=5.0)
        assert not thread.is_alive()
        assert results[0].status is ExecutionStatus.SUCCEEDED
        # Once released, another service instance can execute.
        rerun = second.execute(request)
        assert rerun.status is ExecutionStatus.SUCCEEDED

    def test_lock_released_after_failure_cancellation_and_validation_error(self) -> None:
        request = make_request()

        failed = make_service(scenario="failure").execute(request)
        assert failed.status is ExecutionStatus.FAILED
        assert make_service().execute(request).status is ExecutionStatus.SUCCEEDED

        cancelled_service = make_service()
        cancelled_service.arm_cancellation()
        assert cancelled_service.cancel() is True
        cancelled = cancelled_service.execute(request)
        assert cancelled.status is ExecutionStatus.CANCELLED
        assert make_service().execute(request).status is ExecutionStatus.SUCCEEDED

        invalid = make_service()
        with pytest.raises(ConfirmationRequiredError):
            invalid.execute(make_request(confirmed=False))
        assert not invalid.is_running
        assert make_service().execute(request).status is ExecutionStatus.SUCCEEDED

    def test_cancel_without_active_execution_returns_false(self) -> None:
        assert make_service().cancel() is False

    def test_cancel_before_execution_is_not_lost(self) -> None:
        service = make_service()
        service.arm_cancellation()
        assert service.cancel() is True
        assert service.cancel() is True
        events = []
        result = service.execute(make_request(), progress=events.append)
        assert result.status is ExecutionStatus.CANCELLED
        assert result.completed == 0
        assert all(event.status is not ExecutionStatus.SUCCEEDED for event in events)
        assert not service.is_running
        assert service.cancel() is False

    def test_cancel_during_validation_is_not_lost(self, monkeypatch) -> None:
        inspector = BlockingInspector()
        service = make_service(inspector=inspector)
        entered = threading.Event()
        release = threading.Event()
        original_prepare = service.prepare

        def slow_prepare(request):
            entered.set()
            assert release.wait(timeout=5.0)
            return original_prepare(request)

        monkeypatch.setattr(service, "prepare", slow_prepare)
        events = []
        results = []

        def run() -> None:
            results.append(service.execute(make_request(), progress=events.append))

        thread = threading.Thread(target=run)
        thread.start()
        assert entered.wait(timeout=2.0)
        assert service.cancel() is True
        release.set()
        thread.join(timeout=5.0)
        assert not thread.is_alive()
        assert results[0].status is ExecutionStatus.CANCELLED
        assert not inspector.entered.is_set()
        assert events
        assert all(event.phase is ExecutionPhase.VALIDATING for event in events)
        assert service.cancel() is False

    def test_cancel_during_process_inspection_is_not_lost(self) -> None:
        inspector = BlockingInspector()
        service = make_service(inspector=inspector)
        events = []
        results = []

        def run() -> None:
            results.append(service.execute(make_request(), progress=events.append))

        thread = threading.Thread(target=run)
        thread.start()
        assert inspector.entered.wait(timeout=2.0)
        assert service.cancel() is True
        inspector.release.set()
        thread.join(timeout=5.0)
        assert not thread.is_alive()
        assert results[0].status is ExecutionStatus.CANCELLED
        assert ExecutionPhase.CONFLICT_CHECK in [event.phase for event in events]
        assert ExecutionPhase.DOWNLOADING not in [event.phase for event in events]
        assert not service.is_running

    @pytest.mark.parametrize(
        "phase",
        [
            ExecutionPhase.DOWNLOADING,
            ExecutionPhase.PREPARING,
            ExecutionPhase.APPLYING,
            ExecutionPhase.VERIFYING,
        ],
    )
    def test_cancel_during_each_simulated_phase(self, phase: ExecutionPhase) -> None:
        service = make_service(delay=0.0)
        events = []
        accepted = []

        def on_progress(event) -> None:
            events.append(event)
            if event.phase is phase and not accepted:
                accepted.append(service.cancel())

        result = service.execute(make_request(), progress=on_progress)
        assert accepted == [True]
        assert result.status is ExecutionStatus.CANCELLED
        assert any(
            event.status is ExecutionStatus.CANCELLED and event.phase is phase for event in events
        )
        assert not service.is_running
        assert service.cancel() is False

    def test_cancel_between_entries_is_not_lost(self) -> None:
        backend = SimulatedExecutionBackend(delay=0.0, clock=lambda: NOW)
        original_wait = backend._wait
        calls = [0]

        def wait_then_cancel(cancel_event: threading.Event) -> bool:
            result = original_wait(cancel_event)
            calls[0] += 1
            if calls[0] == 4:
                cancel_event.set()
            return result

        backend._wait = wait_then_cancel
        service = ExecutionService(
            backend,
            process_inspector=NullProcessInspector(),
            clock=lambda: NOW,
        )
        events = []
        result = service.execute(make_request(), progress=events.append)
        assert result.status is ExecutionStatus.CANCELLED
        assert not any(event.status is ExecutionStatus.SUCCEEDED for event in events)
        assert service.cancel() is False

    def test_cancel_after_final_wait_is_not_success(self) -> None:
        backend = SimulatedExecutionBackend(delay=0.0, clock=lambda: NOW)
        original_wait = backend._wait
        calls = [0]

        def wait_then_cancel(cancel_event: threading.Event) -> bool:
            result = original_wait(cancel_event)
            calls[0] += 1
            if calls[0] == 20:
                cancel_event.set()
            return result

        backend._wait = wait_then_cancel
        service = ExecutionService(
            backend,
            process_inspector=NullProcessInspector(),
            clock=lambda: NOW,
        )
        events = []
        result = service.execute(make_request(), progress=events.append)
        assert calls[0] == 20
        assert result.status is ExecutionStatus.CANCELLED
        assert not any(
            event.status is ExecutionStatus.SUCCEEDED and event.phase is ExecutionPhase.COMPLETED
            for event in events
        )
        assert service.cancel() is False

    def test_cancel_during_final_success_event_is_not_success(self) -> None:
        service = make_service(delay=0.0)
        events = []
        cancel_result = []

        def on_progress(event) -> None:
            events.append(event)
            if (
                event.phase is ExecutionPhase.COMPLETED
                and event.status is ExecutionStatus.SUCCEEDED
            ):
                cancel_result.append(service.cancel())

        result = service.execute(make_request(), progress=on_progress)
        assert cancel_result == [True]
        assert result.status is ExecutionStatus.CANCELLED
        assert result.error is None
        assert service.cancel() is False

    def test_repeated_cancellation_is_safe(self) -> None:
        service = make_service(delay=0.0)
        outcomes = []

        def on_progress(event) -> None:
            if event.phase is ExecutionPhase.DOWNLOADING and not outcomes:
                outcomes.append(service.cancel())
                outcomes.append(service.cancel())

        result = service.execute(make_request(), progress=on_progress)
        assert outcomes == [True, True]
        assert result.status is ExecutionStatus.CANCELLED
        assert service.cancel() is False

    def test_cancellation_wins_over_backend_exception(self) -> None:
        def cancel_then_raise(execution, *, progress, cancel_event, log):
            cancel_event.set()
            raise RuntimeError("backend exploded after cancellation")

        service = make_scripted_service(cancel_then_raise)
        result = service.execute(make_request())
        assert result.status is ExecutionStatus.CANCELLED
        assert result.error is None
        assert not service.is_running

    def test_cancellation_wins_over_backend_failure_result(self) -> None:
        service = make_service(scenario="failure", delay=0.0)
        accepted = []

        def on_progress(event) -> None:
            if event.status is ExecutionStatus.FAILED and event.error is not None and not accepted:
                accepted.append(service.cancel())

        result = service.execute(make_request(), progress=on_progress)
        assert accepted == [True]
        assert result.status is ExecutionStatus.CANCELLED
        assert result.error is None
        assert not any(entry.status is ExecutionStatus.FAILED for entry in result.entries)

    def test_cancel_after_completion_returns_false(self) -> None:
        service = make_service()
        result = service.execute(make_request())
        assert result.status is ExecutionStatus.SUCCEEDED
        assert service.cancel() is False

    def test_simulated_cancellation_scenario_returns_cancelled(self) -> None:
        service = make_service(scenario="cancelled")
        events = []
        result = service.execute(make_request(), progress=events.append)
        assert result.status is ExecutionStatus.CANCELLED
        assert result.cancelled
        assert result.simulated
        assert result.completed == 0
        assert all(entry.status is ExecutionStatus.CANCELLED for entry in result.entries)
        assert any(event.status is ExecutionStatus.CANCELLED for event in events)

    def test_external_cancel_during_progress_reports_cancelled(self) -> None:
        service = make_service(delay=0.01)
        events = []
        cancel_requested = False

        def on_progress(event) -> None:
            nonlocal cancel_requested
            events.append(event)
            if event.phase is ExecutionPhase.APPLYING and not cancel_requested:
                cancel_requested = True
                assert service.cancel() is True

        result = service.execute(make_request(), progress=on_progress)
        assert result.status is ExecutionStatus.CANCELLED
        assert result.completed == 0
        assert any(event.status is ExecutionStatus.CANCELLED for event in events)
        # Service is reusable after cancellation.
        rerun = service.execute(make_request())
        assert rerun.status is ExecutionStatus.SUCCEEDED


class TestProgressAndBackendFailures:
    def test_success_emits_ordered_structured_progress_and_log(self) -> None:
        service = make_service(clock=lambda: NOW)
        backends = make_backends()
        request = make_request(backends=backends)
        events = []
        result = service.execute(request, progress=events.append)

        assert result.status is ExecutionStatus.SUCCEEDED
        assert result.succeeded
        assert result.simulated
        assert result.total == 5
        assert result.completed == 5
        assert all(entry.status is ExecutionStatus.SUCCEEDED for entry in result.entries)
        assert all(event.simulated for event in events)
        phases = [event.phase for event in events]
        assert phases[0] is ExecutionPhase.VALIDATING
        assert phases[1] is ExecutionPhase.CONFLICT_CHECK
        assert ExecutionPhase.DOWNLOADING in phases
        assert ExecutionPhase.PREPARING in phases
        assert ExecutionPhase.APPLYING in phases
        assert ExecutionPhase.VERIFYING in phases
        assert phases[-1] is ExecutionPhase.COMPLETED
        assert events[-1].percent == 100.0
        assert events[-1].status is ExecutionStatus.SUCCEEDED
        assert result.log
        assert any("conflict check passed" in line for line in result.log)
        assert any("simulation finished" in line for line in result.log)
        # The exact backend instances supplied to the request were untouched.
        assert len(backends) == len(BackendKind)
        for backend in backends:
            assert backend.runner.calls == []

    def test_simulated_failure_returns_structured_error(self) -> None:
        service = make_service(scenario="failure")
        events = []
        result = service.execute(make_request(), progress=events.append)

        assert result.status is ExecutionStatus.FAILED
        assert result.error is not None
        assert result.error.code == "simulated_failure"
        assert "Simulated failure" in result.error.message
        assert result.completed == 4
        assert result.entries[-1].status is ExecutionStatus.FAILED
        assert result.entries[-1].error is not None
        assert any(
            event.status is ExecutionStatus.FAILED and event.error is not None for event in events
        )
        assert service.is_running is False

    def test_backend_exception_becomes_structured_failure(self) -> None:
        def explode(execution, *, progress, cancel_event, log):
            log("about to explode")
            raise RuntimeError("backend exploded")

        service = make_scripted_service(explode)
        events = []
        result = service.execute(make_request(), progress=events.append)
        assert result.status is ExecutionStatus.FAILED
        assert result.error is not None
        assert result.error.code == "backend_failure"
        assert "backend exploded" in result.error.message
        assert any("about to explode" in line for line in result.log)
        assert not service.is_running
        assert events[-1].status is ExecutionStatus.FAILED

    def test_simulation_never_calls_subprocess(self, monkeypatch) -> None:
        import os
        import subprocess

        def forbid(*args, **kwargs):  # pragma: no cover - must never run
            raise AssertionError("simulation must not invoke a command")

        monkeypatch.setattr(subprocess, "run", forbid)
        monkeypatch.setattr(subprocess, "Popen", forbid)
        monkeypatch.setattr(os, "system", forbid)
        monkeypatch.setattr(os, "posix_spawn", forbid)
        service = make_service(delay=0.0)
        result = service.execute(make_request())
        assert result.succeeded
        assert result.simulated


class TestBackendAndResultValidation:
    def test_simulated_looking_foreign_backend_is_refused(self) -> None:
        class SimulatedLooking:
            name = "looks-simulated"
            is_simulated = True

            def execute(self, execution, *, progress, cancel_event, log):  # pragma: no cover
                raise AssertionError("must never be called")

        with pytest.raises(InvalidExecutionRequestError, match="not implemented"):
            ExecutionService(SimulatedLooking())

    def test_unapproved_simulated_subclass_is_refused(self) -> None:
        class UnapprovedSimulated(SimulatedExecutionBackend):
            pass

        with pytest.raises(InvalidExecutionRequestError, match="not implemented"):
            ExecutionService(UnapprovedSimulated())

    def test_explicit_false_flag_on_simulated_backend_is_refused(self) -> None:
        backend = SimulatedExecutionBackend()
        backend.is_simulated = False
        with pytest.raises(InvalidExecutionRequestError, match="not implemented"):
            ExecutionService(backend)

    @pytest.mark.parametrize(
        "mutator",
        [
            lambda execution, result: object(),
            lambda execution, result: ExecutionResult(
                status=result.status,
                entries=result.entries,
                started_at=result.started_at,
                finished_at=result.finished_at,
                simulated=False,
                total=result.total,
                completed=result.completed,
            ),
            lambda execution, result: make_execution_result(
                execution, status=ExecutionStatus.RUNNING
            ),
            lambda execution, result: make_execution_result(
                execution,
                status="succeeded",  # type: ignore[arg-type]
                entry_status=ExecutionStatus.SUCCEEDED,
            ),
            lambda execution, result: make_execution_result(
                execution,
                simulated=1,  # type: ignore[arg-type]
            ),
            lambda execution, result: make_execution_result(execution, total=99),
            lambda execution, result: make_execution_result(execution, completed=True),
            lambda execution, result: make_execution_result(execution, entries=()),
            lambda execution, result: make_execution_result(
                execution, entries=list(result.entries)
            ),
            lambda execution, result: make_execution_result(
                execution, finished_at=result.started_at - timedelta(seconds=1)
            ),
            lambda execution, result: make_execution_result(
                execution, status=ExecutionStatus.SUCCEEDED, entry_status=ExecutionStatus.PENDING
            ),
            lambda execution, result: make_execution_result(
                execution,
                status=ExecutionStatus.SUCCEEDED,
                error=ExecutionError(code="x", message="contradictory error"),
            ),
            lambda execution, result: make_execution_result(
                execution,
                status=ExecutionStatus.FAILED,
                error=None,
            ),
            lambda execution, result: make_execution_result(
                execution,
                status=ExecutionStatus.CANCELLED,
                entry_status=ExecutionStatus.FAILED,
            ),
            lambda execution, result: make_execution_result(
                execution,
                entries=(
                    ExecutionEntryResult(
                        package_id="wrong",
                        name="wrong",
                        source=BackendKind.PACMAN,
                        installation="",
                        status=ExecutionStatus.SUCCEEDED,
                    ),
                    *result.entries[1:],
                ),
            ),
            lambda execution, result: make_execution_result(
                execution, entries=(result.entries[0], result.entries[0], *result.entries[2:])
            ),
            lambda execution, result: make_execution_result(
                execution,
                started_at=datetime(2026, 12, 21, 12, 0),
                finished_at=datetime(2026, 12, 21, 12, 0),
            ),
            lambda execution, result: make_execution_result(
                execution,
                started_at=datetime(2026, 12, 21, 12, 0),
                finished_at=result.finished_at,
            ),
            lambda execution, result: make_execution_result(
                execution, messages=["not", "a", "tuple"]
            ),
            lambda execution, result: make_execution_result(execution, messages=(1, 2)),
            lambda execution, result: make_execution_result(execution, log=["not", "a", "tuple"]),
            lambda execution, result: make_execution_result(execution, log=(b"bytes",)),
            lambda execution, result: make_execution_result(
                execution,
                entries=(
                    ExecutionEntryResult(
                        package_id=result.entries[0].package_id,
                        name=result.entries[0].name,
                        source=result.entries[0].source,
                        installation=result.entries[0].installation,
                        status=result.entries[0].status,
                        message=123,  # type: ignore[arg-type]
                    ),
                    *result.entries[1:],
                ),
            ),
            lambda execution, result: make_execution_result(
                execution,
                entries=(
                    ExecutionEntryResult(
                        package_id=result.entries[0].package_id,
                        name=result.entries[0].name,
                        source=result.entries[0].source,
                        installation=result.entries[0].installation,
                        status=result.entries[0].status,
                        error="not an error",  # type: ignore[arg-type]
                    ),
                    *result.entries[1:],
                ),
            ),
        ],
    )
    def test_malformed_backend_results_become_structured_failures(self, mutator) -> None:
        def malformed(execution, *, progress, cancel_event, log):
            valid = make_execution_result(execution)
            return mutator(execution, valid)

        service = make_scripted_service(malformed)
        result = service.execute(make_request())
        assert result.status is ExecutionStatus.FAILED
        assert result.error is not None
        assert result.error.code == "invalid_backend_result"
        assert not result.succeeded
        assert not service.is_running

    def test_malformed_entry_name_is_rejected(self) -> None:
        def malformed(execution, *, progress, cancel_event, log):
            valid = make_execution_result(execution)
            first = valid.entries[0]
            wrong = ExecutionEntryResult(
                package_id=first.package_id,
                name="renamed",
                source=first.source,
                installation=first.installation,
                status=first.status,
            )
            return make_execution_result(execution, entries=(wrong, *valid.entries[1:]))

        service = make_scripted_service(malformed)
        result = service.execute(make_request())
        assert result.status is ExecutionStatus.FAILED
        assert result.error is not None
        assert result.error.code == "invalid_backend_result"


class TestProcessInspector:
    def make_proc_entry(
        self,
        proc: Path,
        pid: str,
        *,
        cmdline: bytes = b"",
        comm: str = "",
        state: str = "S",
        exe_target: str | None = None,
    ) -> Path:
        directory = proc / pid
        directory.mkdir()
        (directory / "stat").write_text(
            f"{pid} ({comm or 'proc'}) {state} 1 2 3 4 5 6 7\n", encoding="utf-8"
        )
        (directory / "cmdline").write_bytes(cmdline)
        if comm:
            (directory / "comm").write_text(comm + "\n", encoding="utf-8")
        if exe_target is not None:
            (directory / "exe").symlink_to(exe_target)
        return directory

    def test_proc_inspector_reads_names_and_lock_files(self, tmp_path: Path) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        for pid, argv0, comm in (
            ("101", "/usr/bin/pacman", "pacman"),
            ("102", "/usr/bin/paru", "paru"),
            ("103", "/usr/bin/firefox", "firefox"),
        ):
            self.make_proc_entry(proc, pid, cmdline=argv0.encode() + b"\x00-x", comm=comm)
        lock = tmp_path / "db.lck"
        lock.write_text("", encoding="utf-8")
        inspector = ProcProcessInspector(proc_root=proc, lock_files=(lock,))
        inspection = inspector.inspect()
        assert inspection.outcome is InspectionOutcome.CONFLICTS
        assert "pacman" in inspection.conflicts
        assert "paru" in inspection.conflicts
        assert "firefox" not in inspection.conflicts
        assert any("pacman database lock" in entry for entry in inspection.conflicts)
        assert inspection.problems == ()
        assert lock.exists()

    def test_successful_inspection_with_no_conflicts(self, tmp_path: Path) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        self.make_proc_entry(proc, "103", cmdline=b"/usr/bin/firefox\x00", comm="firefox")
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CLEAR
        assert inspection.complete
        assert inspection.conflicts == ()
        assert inspection.problems == ()

    def test_missing_proc_is_incomplete_not_clear(self, tmp_path: Path) -> None:
        inspector = ProcProcessInspector(
            proc_root=tmp_path / "absent", lock_files=(tmp_path / "no.lck",)
        )
        inspection = inspector.inspect()
        assert inspection.outcome is InspectionOutcome.INCOMPLETE
        assert not inspection.complete
        assert inspection.conflicts == ()
        assert any("cannot inspect process directory" in problem for problem in inspection.problems)

    def test_unreadable_proc_is_incomplete(self, tmp_path: Path) -> None:
        not_a_directory = tmp_path / "proc-file"
        not_a_directory.write_text("not a proc dir", encoding="utf-8")
        inspection = ProcProcessInspector(
            proc_root=not_a_directory, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.INCOMPLETE
        assert inspection.problems

    def test_disappearing_process_entry_is_not_a_problem(self, tmp_path: Path) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        (proc / "201").mkdir()  # entry vanished between listing and reading
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CLEAR
        assert inspection.problems == ()

    def test_empty_cmdline_falls_back_to_comm(self, tmp_path: Path) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        self.make_proc_entry(proc, "202", cmdline=b"", comm="pacman")
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CONFLICTS
        assert inspection.conflicts == ("pacman",)

    def test_empty_cmdline_falls_back_to_exe(self, tmp_path: Path) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        self.make_proc_entry(proc, "203", cmdline=b"", comm="wrapper", exe_target="/usr/bin/yay")
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CONFLICTS
        assert inspection.conflicts == ("yay",)

    def test_truncated_comm_names_are_matched(self, tmp_path: Path) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        self.make_proc_entry(proc, "204", cmdline=b"", comm="flatpak-system-")
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CONFLICTS
        assert inspection.conflicts == ("flatpak-system-helper",)

    def test_zombie_process_is_ignored(self, tmp_path: Path) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        self.make_proc_entry(
            proc,
            "205",
            cmdline=b"/usr/bin/pacman\x00",
            comm="pacman",
            state="Z",
        )
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CLEAR
        assert inspection.conflicts == ()

    def test_unreadable_cmdline_is_reported(self, tmp_path: Path, monkeypatch) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        entry = self.make_proc_entry(proc, "206", cmdline=b"/usr/bin/pacman\x00", comm="pacman")
        original_read_bytes = Path.read_bytes

        def deny(path_self: Path) -> bytes:
            if path_self == entry / "cmdline":
                raise PermissionError("cmdline denied")
            return original_read_bytes(path_self)

        monkeypatch.setattr(Path, "read_bytes", deny)
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.INCOMPLETE
        assert "pacman" in inspection.conflicts
        assert any("cmdline" in problem for problem in inspection.problems)

    def test_unreadable_process_state_is_reported(self, tmp_path: Path, monkeypatch) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        entry = self.make_proc_entry(proc, "207", cmdline=b"", comm="firefox")
        original_read_text = Path.read_text

        def deny(path_self: Path, *args, **kwargs) -> str:
            if path_self == entry / "stat":
                raise PermissionError("stat denied")
            return original_read_text(path_self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", deny)
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.INCOMPLETE
        assert any("process state" in problem for problem in inspection.problems)

    def test_unreadable_exe_is_best_effort_not_incomplete(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        entry = self.make_proc_entry(
            proc, "208", cmdline=b"", comm="firefox", exe_target="/usr/bin/firefox"
        )
        original_readlink = os.readlink

        def deny(path) -> str:
            if Path(path) == entry / "exe":
                raise PermissionError("exe denied for other user")
            return original_readlink(path)

        monkeypatch.setattr(os, "readlink", deny)
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CLEAR
        assert inspection.problems == ()
        assert inspection.conflicts == ()

    def test_conflict_detected_by_cmdline_even_when_exe_unreadable(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        entry = self.make_proc_entry(proc, "209", cmdline=b"/usr/bin/pacman\x00-Qn", comm="wrapper")

        def deny(path) -> str:
            if Path(path) == entry / "exe":
                raise PermissionError("exe denied")
            raise AssertionError(f"unexpected readlink of {path}")

        monkeypatch.setattr(os, "readlink", deny)
        inspection = ProcProcessInspector(
            proc_root=proc, lock_files=(tmp_path / "no.lck",)
        ).inspect()
        assert inspection.outcome is InspectionOutcome.CONFLICTS
        assert inspection.conflicts == ("pacman",)
        assert inspection.problems == ()

    def test_unreadable_lock_path_is_incomplete(self, tmp_path: Path, monkeypatch) -> None:
        proc = tmp_path / "proc"
        proc.mkdir()
        lock = tmp_path / "db.lck"
        lock.write_text("", encoding="utf-8")
        original_stat = Path.stat

        def deny(path_self: Path, *args, **kwargs):
            if path_self == lock:
                raise PermissionError("lock denied")
            return original_stat(path_self, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", deny)
        inspection = ProcProcessInspector(proc_root=proc, lock_files=(lock,)).inspect()
        assert inspection.outcome is InspectionOutcome.INCOMPLETE
        assert any("lock path" in problem for problem in inspection.problems)

    def test_null_inspector_is_clear(self) -> None:
        inspection = NullProcessInspector().inspect()
        assert inspection.outcome is InspectionOutcome.CLEAR
        assert inspection.complete


class TestExecutionPackageIsolation:
    def test_execution_package_has_no_command_or_privileged_imports(self) -> None:
        package = Path(__file__).resolve().parents[1] / "src" / "cachypilot" / "execution"
        forbidden_modules = {
            "subprocess",
            "pty",
            "popen2",
            "commands",
            "shutil",
            "system",
            "shell",
        }
        forbidden_calls = {
            "system",
            "popen",
            "spawnl",
            "spawnv",
            "spawnlp",
            "spawnvp",
            "execl",
            "execv",
            "execlp",
            "execvp",
        }
        for path in sorted(package.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not any(
                            part in forbidden_modules for part in alias.name.split(".")
                        ), f"{path.name} imports {alias.name}"
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    assert not any(part in forbidden_modules for part in module.split(".")), (
                        f"{path.name} imports from {module}"
                    )
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in forbidden_calls, (
                        f"{path.name} calls .{node.func.attr}()"
                    )
            for token in ("sudo", "pkexec", "--noconfirm", "shell=True"):
                assert token not in source, f"{path.name} contains forbidden token {token!r}"
