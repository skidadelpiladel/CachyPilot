"""Transaction selection validation, planning, staleness and warnings."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from cachypilot.backends.base import PackageBackend
from cachypilot.core.errors import (
    ConfirmationRequiredError,
    InvalidSelectionError,
    StaleUpdateResultError,
    TransactionSourceUnavailableError,
)
from cachypilot.core.models import BackendKind, Package, Update
from cachypilot.transactions import (
    DEFAULT_MAX_RESULT_AGE,
    create_transaction_plan,
    validate_selection,
)
from cachypilot.updates import BackendCheckStatus, SourceStatus, UpdateCheckResult
from fakes import FakeRunner, make_which

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


class StubBackend(PackageBackend):
    """Backend that records calls; planning must only ask about availability."""

    _default_executable = "stub"

    def __init__(self, kind: BackendKind, *, available: bool = True) -> None:
        self.kind = kind
        self.runner = FakeRunner()
        super().__init__(
            runner=self.runner,
            which=make_which(["stub"] if available else []),
        )
        self.list_updates_calls = 0
        self.list_installed_calls = 0

    def list_installed(self) -> list[Package]:
        self.list_installed_calls += 1
        return []

    def list_updates(self) -> list[Update]:
        self.list_updates_calls += 1
        return []


def make_backends(
    *,
    unavailable: set[BackendKind] | None = None,
    missing: set[BackendKind] | None = None,
) -> list[StubBackend]:
    unavailable = unavailable or set()
    missing = missing or set()
    return [
        StubBackend(kind, available=kind not in unavailable)
        for kind in BackendKind
        if kind not in missing
    ]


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
    ]


def make_result(
    updates: list[Update] | None = None,
    *,
    failed: dict[BackendKind, str] | None = None,
    finished_at: datetime = NOW,
) -> UpdateCheckResult:
    updates = list(updates if updates is not None else sample_updates())
    failed = dict(failed or {})
    statuses: list[BackendCheckStatus] = []
    for kind in BackendKind:
        if kind in failed:
            statuses.append(
                BackendCheckStatus(
                    kind=kind,
                    status=SourceStatus.FAILED,
                    update_count=0,
                    error=failed[kind],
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


ALL_KEYS = [update.key for update in sample_updates()]


class TestSelectionValidation:
    def test_empty_selection_is_invalid(self) -> None:
        validation = validate_selection(make_result(), [], backends=make_backends(), now=NOW)
        assert not validation.is_valid
        assert any("Select at least one update" in error for error in validation.errors)

    def test_unknown_key_is_rejected(self) -> None:
        validation = validate_selection(
            make_result(),
            [(BackendKind.PACMAN, "not-there")],
            backends=make_backends(),
            now=NOW,
        )
        assert not validation.is_valid
        assert any("not in the current update result" in error for error in validation.errors)

    def test_partial_pacman_selection_is_rejected(self) -> None:
        validation = validate_selection(
            make_result(),
            [(BackendKind.PACMAN, "bash")],
            backends=make_backends(),
            now=NOW,
        )
        assert not validation.is_valid
        assert any("full-system upgrade" in error for error in validation.errors)
        assert any("Partial pacman upgrades" in error for error in validation.errors)

    def test_full_pacman_selection_is_valid_and_warned(self) -> None:
        validation = validate_selection(
            make_result(),
            [(BackendKind.PACMAN, "bash"), (BackendKind.PACMAN, "vlc")],
            backends=make_backends(),
            now=NOW,
        )
        assert validation.is_valid
        assert validation.full_pacman_upgrade
        assert len(validation.selected) == 2
        assert any("full-system upgrade" in warning for warning in validation.warnings)

    def test_selecting_only_aur_warns_about_unselected_pacman(self) -> None:
        validation = validate_selection(
            make_result(),
            [(BackendKind.AUR, "spotify")],
            backends=make_backends(),
            now=NOW,
        )
        assert validation.is_valid
        assert not validation.full_pacman_upgrade
        assert any("Repository (pacman) updates are available" in w for w in validation.warnings)
        assert any("built from source" in warning for warning in validation.warnings)

    def test_conflicting_same_package_id_from_multiple_sources(self) -> None:
        updates = [
            Update("same-id", "same-id", "1", "2", BackendKind.PACMAN),
            Update("same-id", "same-id", "1", "2", BackendKind.AUR, "AUR"),
        ]
        validation = validate_selection(
            make_result(updates),
            [
                (BackendKind.PACMAN, "same-id"),
                (BackendKind.AUR, "same-id"),
            ],
            backends=make_backends(),
            now=NOW,
        )
        assert not validation.is_valid
        assert any("Conflicting selection" in error for error in validation.errors)

    def test_duplicate_keys_are_collapsed(self) -> None:
        update = sample_updates()[2]
        selected = [update.key, update.key, update]
        validation = validate_selection(
            make_result(),
            selected,
            backends=make_backends(),
            now=NOW,
        )
        assert validation.is_valid
        assert validation.selected == (update,)

    def test_stale_result_is_rejected(self) -> None:
        old = NOW - DEFAULT_MAX_RESULT_AGE - timedelta(seconds=1)
        validation = validate_selection(
            make_result(finished_at=old),
            ALL_KEYS,
            backends=make_backends(),
            now=NOW,
        )
        assert not validation.is_valid
        assert validation.stale
        assert any("stale" in error for error in validation.errors)

    def test_result_exactly_at_max_age_is_not_stale(self) -> None:
        boundary = NOW - DEFAULT_MAX_RESULT_AGE
        validation = validate_selection(
            make_result(finished_at=boundary),
            ALL_KEYS,
            backends=make_backends(),
            now=NOW,
        )
        assert validation.is_valid
        assert not validation.stale

    def test_unavailable_selected_backend_is_rejected(self) -> None:
        validation = validate_selection(
            make_result(),
            [(BackendKind.AUR, "spotify")],
            backends=make_backends(unavailable={BackendKind.AUR}),
            now=NOW,
        )
        assert not validation.is_valid
        assert validation.unavailable_sources == (BackendKind.AUR,)
        assert any("currently unavailable" in error for error in validation.errors)

    def test_missing_selected_backend_is_rejected(self) -> None:
        validation = validate_selection(
            make_result(),
            [(BackendKind.FLATPAK, "org.gimp.GIMP", "system")],
            backends=make_backends(missing={BackendKind.FLATPAK}),
            now=NOW,
        )
        assert not validation.is_valid
        assert validation.unavailable_sources == (BackendKind.FLATPAK,)
        assert any("No flatpak backend is configured" in error for error in validation.errors)

    def test_failed_source_is_rejected_when_selected_and_warned_otherwise(self) -> None:
        result = make_result(failed={BackendKind.AUR: "RPC offline"})
        selected = validate_selection(
            result,
            [(BackendKind.AUR, "spotify")],
            backends=make_backends(),
            now=NOW,
        )
        assert not selected.is_valid
        assert selected.unavailable_sources == (BackendKind.AUR,)
        assert any("RPC offline" in error for error in selected.errors)

        warning_only = validate_selection(
            result,
            [(BackendKind.PACMAN, "bash"), (BackendKind.PACMAN, "vlc")],
            backends=make_backends(),
            now=NOW,
        )
        assert warning_only.is_valid
        assert any("aur could not be checked" in w.lower() for w in warning_only.warnings)

    def test_unavailable_unselected_source_is_warned(self) -> None:
        validation = validate_selection(
            make_result(),
            [(BackendKind.PACMAN, "bash"), (BackendKind.PACMAN, "vlc")],
            backends=make_backends(unavailable={BackendKind.FLATPAK}),
            now=NOW,
        )
        assert validation.is_valid
        assert any(
            "flatpak is currently unavailable" in warning.lower() for warning in validation.warnings
        )

    def test_flatpak_scope_validation(self) -> None:
        valid = Update(
            "org.gimp.GIMP",
            "GIMP",
            "1",
            "2",
            BackendKind.FLATPAK,
            "flathub",
            installation="user",
        )
        validation = validate_selection(
            make_result([valid]),
            [valid.key],
            backends=make_backends(),
            now=NOW,
        )
        assert validation.is_valid

        for scope in ("", "portable", "unknown-scope"):
            invalid = Update(
                "org.gimp.GIMP",
                "GIMP",
                "1",
                "2",
                BackendKind.FLATPAK,
                "flathub",
                installation=scope,
            )
            result = make_result([invalid])
            validation = validate_selection(
                result,
                [invalid.key],
                backends=make_backends(),
                now=NOW,
            )
            assert not validation.is_valid
            assert any("installation scope" in error for error in validation.errors)
            with pytest.raises(InvalidSelectionError, match="installation scope"):
                create_transaction_plan(
                    result,
                    [invalid.key],
                    confirmed=True,
                    backends=make_backends(),
                    now=NOW,
                )

    def test_non_flatpak_scope_is_rejected_during_planning(self) -> None:
        invalid = Update(
            "spotify", "spotify", "1", "2", BackendKind.AUR, "AUR", installation="system"
        )
        result = make_result([invalid])
        validation = validate_selection(
            result,
            [invalid.key],
            backends=make_backends(),
            now=NOW,
        )
        assert not validation.is_valid
        assert any("must not declare" in error for error in validation.errors)
        with pytest.raises(InvalidSelectionError, match="must not declare"):
            create_transaction_plan(
                result,
                [invalid.key],
                confirmed=True,
                backends=make_backends(),
                now=NOW,
            )

    def test_ignored_aur_update_produces_warning(self) -> None:
        updates = [
            Update(
                "linux-zen-git",
                "linux-zen-git",
                "6.17.r1-1",
                "latest-commit",
                BackendKind.AUR,
                "AUR",
                ignored=True,
            )
        ]
        validation = validate_selection(
            make_result(updates),
            [(BackendKind.AUR, "linux-zen-git")],
            backends=make_backends(),
            now=NOW,
        )
        assert validation.is_valid
        assert any("marked ignored" in warning for warning in validation.warnings)

    def test_flatpak_system_and_user_selections_stay_separate(self) -> None:
        system = Update(
            "org.gimp.GIMP",
            "GIMP",
            "2.10.38",
            "2.10.40",
            BackendKind.FLATPAK,
            "flathub",
            installation="system",
        )
        user = Update(
            "org.gimp.GIMP",
            "GIMP",
            "2.10.39",
            "2.10.40",
            BackendKind.FLATPAK,
            "flathub",
            installation="user",
        )
        result = make_result([system, user])
        plan = create_transaction_plan(
            result,
            [system.key, user.key],
            confirmed=True,
            backends=make_backends(),
            now=NOW,
        )
        assert [(entry.package_id, entry.installation) for entry in plan.entries] == [
            ("org.gimp.GIMP", "system"),
            ("org.gimp.GIMP", "user"),
        ]
        assert plan.entries[0].installed_version == "2.10.38"
        assert plan.entries[1].installed_version == "2.10.39"


class TestTransactionPlanning:
    def test_plan_requires_explicit_confirmation(self) -> None:
        with pytest.raises(ConfirmationRequiredError):
            create_transaction_plan(
                make_result(),
                ALL_KEYS,
                backends=make_backends(),
                now=NOW,
            )
        with pytest.raises(ConfirmationRequiredError):
            create_transaction_plan(
                make_result(),
                ALL_KEYS,
                confirmed=False,
                backends=make_backends(),
                now=NOW,
            )

    @pytest.mark.parametrize("confirmed", [1, "false"])
    def test_rejects_non_boolean_confirmation(self, confirmed: object) -> None:
        with pytest.raises(ConfirmationRequiredError):
            create_transaction_plan(
                make_result(),
                ALL_KEYS,
                confirmed=confirmed,  # type: ignore[arg-type]
                backends=make_backends(),
                now=NOW,
            )

    def test_creates_validated_plan_without_executing(self) -> None:
        backends = make_backends()
        result = make_result()

        plan = create_transaction_plan(
            result,
            ALL_KEYS,
            confirmed=True,
            backends=backends,
            now=NOW,
        )

        assert plan.total == 4
        assert plan.full_system_upgrade is True
        assert plan.sources == (BackendKind.PACMAN, BackendKind.AUR, BackendKind.FLATPAK)
        assert plan.source_counts() == {
            BackendKind.PACMAN: 2,
            BackendKind.AUR: 1,
            BackendKind.FLATPAK: 1,
        }
        assert plan.created_at == NOW
        assert plan.result_finished_at == result.finished_at
        assert plan.entries_for(BackendKind.AUR)[0].available_version == "1.2.64-1"
        assert plan.entries_for(BackendKind.FLATPAK)[0].repository == "flathub"
        assert "full-system pacman upgrade" in plan.summary
        assert "4 package(s)" in plan.summary
        assert any("full-system upgrade" in warning for warning in plan.warnings)
        assert any("AUR packages are built from source" in warning for warning in plan.warnings)
        # Planning only checks availability; it never queries or mutates backends.
        for backend in backends:
            assert backend.list_updates_calls == 0
            assert backend.list_installed_calls == 0
            assert backend.runner.calls == []

    def test_plan_revalidates_stale_result(self) -> None:
        stale = make_result(finished_at=NOW - timedelta(minutes=16))
        with pytest.raises(StaleUpdateResultError, match="stale"):
            create_transaction_plan(
                stale,
                ALL_KEYS,
                confirmed=True,
                backends=make_backends(),
                now=NOW,
            )

    def test_plan_rejects_unavailable_source(self) -> None:
        with pytest.raises(TransactionSourceUnavailableError, match="unavailable"):
            create_transaction_plan(
                make_result(),
                [(BackendKind.AUR, "spotify")],
                confirmed=True,
                backends=make_backends(unavailable={BackendKind.AUR}),
                now=NOW,
            )

    def test_plan_rejects_partial_pacman_selection(self) -> None:
        with pytest.raises(InvalidSelectionError, match="full-system upgrade"):
            create_transaction_plan(
                make_result(),
                [(BackendKind.PACMAN, "bash")],
                confirmed=True,
                backends=make_backends(),
                now=NOW,
            )

    def test_plan_without_pacman_is_not_full_system_upgrade(self) -> None:
        result = make_result(
            [
                Update(
                    "org.gimp.GIMP",
                    "GIMP",
                    "2.10.38",
                    "2.10.40",
                    BackendKind.FLATPAK,
                    "flathub",
                    installation="system",
                )
            ]
        )
        plan = create_transaction_plan(
            result,
            [(BackendKind.FLATPAK, "org.gimp.GIMP", "system")],
            confirmed=True,
            backends=make_backends(),
            now=NOW,
        )
        assert plan.full_system_upgrade is False
        assert plan.total == 1
        assert plan.entries[0].installation == "system"
        assert "full-system pacman upgrade" not in plan.summary

    def test_result_age_never_negative(self) -> None:
        future = NOW + timedelta(minutes=5)
        result = make_result(finished_at=future)
        assert result.age(now=NOW) == timedelta(0)
        assert not result.is_stale(now=NOW)

    def test_future_result_timestamp_is_rejected(self) -> None:
        future = NOW + timedelta(minutes=5)
        result = make_result(finished_at=future)

        validation = validate_selection(result, ALL_KEYS, backends=make_backends(), now=NOW)

        assert validation.stale
        assert any("future" in error for error in validation.errors)
        with pytest.raises(StaleUpdateResultError, match="future"):
            create_transaction_plan(
                result, ALL_KEYS, confirmed=True, backends=make_backends(), now=NOW
            )

    def test_malformed_clock_timestamps_and_max_age_are_rejected(self) -> None:
        naive = NOW.replace(tzinfo=None)
        for bad_now in (naive, "not-a-datetime"):
            validation = validate_selection(
                make_result(),
                ALL_KEYS,
                backends=make_backends(),
                now=bad_now,  # type: ignore[arg-type]
            )
            assert not validation.is_valid
            assert any("timezone-aware datetime" in error for error in validation.errors)
            with pytest.raises(InvalidSelectionError, match="timezone-aware datetime"):
                create_transaction_plan(
                    make_result(),
                    ALL_KEYS,
                    confirmed=True,
                    backends=make_backends(),
                    now=bad_now,  # type: ignore[arg-type]
                )

        bad_start = replace(make_result(), started_at=naive)
        validation = validate_selection(bad_start, ALL_KEYS, backends=make_backends(), now=NOW)
        assert not validation.is_valid
        assert any("timezone-aware datetime" in error for error in validation.errors)

        for bad_max_age in (timedelta(0), timedelta(seconds=-1), "15m"):
            with pytest.raises(InvalidSelectionError, match="Maximum result age"):
                create_transaction_plan(
                    make_result(),
                    ALL_KEYS,
                    confirmed=True,
                    backends=make_backends(),
                    now=NOW,
                    max_age=bad_max_age,  # type: ignore[arg-type]
                )

    def test_result_with_finished_before_started_is_rejected(self) -> None:
        result = replace(make_result(), started_at=NOW + timedelta(seconds=1), finished_at=NOW)
        validation = validate_selection(result, ALL_KEYS, backends=make_backends(), now=NOW)
        assert not validation.is_valid
        assert any("finished_at precedes started_at" in error for error in validation.errors)
        with pytest.raises(InvalidSelectionError, match="precedes"):
            create_transaction_plan(
                result,
                ALL_KEYS,
                confirmed=True,
                backends=make_backends(),
                now=NOW,
            )

    def test_small_clock_skew_within_tolerance_is_accepted(self) -> None:
        slightly_future = NOW + timedelta(seconds=5)
        result = make_result(finished_at=slightly_future)
        validation = validate_selection(result, ALL_KEYS, backends=make_backends(), now=NOW)
        assert validation.is_valid


@pytest.mark.parametrize("available_version", ["1.2.64-1", "9.0"])
def test_plan_rejects_duplicate_result_rows(available_version: str) -> None:
    aur = next(update for update in sample_updates() if update.source is BackendKind.AUR)
    result = make_result([aur, replace(aur, available_version=available_version)])

    validation = validate_selection(result, [aur.key], now=NOW)
    assert not validation.is_valid
    assert any("duplicate" in error for error in validation.errors)
    with pytest.raises(InvalidSelectionError, match="duplicate"):
        create_transaction_plan(result, [aur.key], confirmed=True, now=NOW)
