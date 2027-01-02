"""UpdateManager aggregation, deduplication, failure isolation and locking."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from cachypilot.backends.base import PackageBackend
from cachypilot.core.errors import (
    BackendUnavailableError,
    UpdateCheckError,
    UpdateCheckInProgressError,
    UpdateToolUnavailableError,
)
from cachypilot.core.models import BackendKind, Package, Update
from cachypilot.updates import SourceStatus, UpdateManager
from fakes import FakeRunner


class StubBackend(PackageBackend):
    """Backend with canned updates or a canned failure."""

    _default_executable = "stub"

    def __init__(
        self,
        kind: BackendKind,
        updates: list[Update] | None = None,
        error: Exception | None = None,
        delay: float = 0.0,
        warnings: tuple[str, ...] = (),
    ) -> None:
        super().__init__(runner=FakeRunner(), which=lambda _name: None)
        self.kind = kind
        self._updates = list(updates or [])
        self._error = error
        self._delay = delay
        self._set_last_warnings(warnings)

    def list_installed(self) -> list[Package]:
        return []

    def list_updates(self) -> list[Update]:
        if self._delay:
            time.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return list(self._updates)


def update(name: str, source: BackendKind, *, available: str = "2.0") -> Update:
    return Update(
        package_id=name,
        name=name,
        installed_version="1.0",
        available_version=available,
        source=source,
        repository="flathub" if source is BackendKind.FLATPAK else "",
        installation="system" if source is BackendKind.FLATPAK else "",
    )


def test_aggregates_all_sources_with_timing() -> None:
    backends = [
        StubBackend(BackendKind.PACMAN, [update("bash", BackendKind.PACMAN)]),
        StubBackend(BackendKind.AUR, [update("spotify", BackendKind.AUR)]),
        StubBackend(BackendKind.FLATPAK, [update("org.gimp.GIMP", BackendKind.FLATPAK)]),
    ]
    manager = UpdateManager(backends)

    result = manager.check_updates()

    assert result.total == 3
    assert result.count_for(BackendKind.PACMAN) == 1
    assert result.count_for(BackendKind.AUR) == 1
    assert result.count_for(BackendKind.FLATPAK) == 1
    assert [status.kind for status in result.statuses] == [
        BackendKind.PACMAN,
        BackendKind.AUR,
        BackendKind.FLATPAK,
    ]
    assert all(status.ok and status.update_count == 1 for status in result.statuses)
    assert result.started_at.tzinfo is not None
    assert result.finished_at >= result.started_at
    assert result.duration_seconds >= 0.0
    assert manager.last_result is result
    assert not manager.is_checking


def test_partial_failure_keeps_successful_results() -> None:
    backends = [
        StubBackend(
            BackendKind.PACMAN,
            error=UpdateToolUnavailableError("checkupdates not found"),
        ),
        StubBackend(BackendKind.AUR, [update("spotify", BackendKind.AUR)]),
        StubBackend(
            BackendKind.FLATPAK,
            error=UpdateCheckError("flatpak remote-ls failed"),
        ),
    ]

    result = UpdateManager(backends).check_updates()

    assert result.total == 1
    assert result.updates[0].name == "spotify"
    pacman_status = result.status_for(BackendKind.PACMAN)
    assert pacman_status is not None
    assert pacman_status.ok is False
    assert pacman_status.status is SourceStatus.UNAVAILABLE
    assert "checkupdates not found" in (pacman_status.reason or "")
    aur_status = result.status_for(BackendKind.AUR)
    assert aur_status is not None and aur_status.ok is True
    flatpak_status = result.status_for(BackendKind.FLATPAK)
    assert flatpak_status is not None and flatpak_status.ok is False
    assert result.count_for(BackendKind.PACMAN) == 0


def test_backend_warnings_propagate_to_status() -> None:
    warning = "flatpak list --user failed: user installation missing"
    backends = [
        StubBackend(
            BackendKind.FLATPAK,
            [update("org.gimp.GIMP", BackendKind.FLATPAK)],
            warnings=(warning,),
        )
    ]
    result = UpdateManager(backends).check_updates()
    status = result.status_for(BackendKind.FLATPAK)
    assert status is not None
    assert status.ok is True
    assert status.warnings == (warning,)


def test_unexpected_exception_is_isolated() -> None:
    backends = [
        StubBackend(BackendKind.PACMAN, error=RuntimeError("unexpected boom")),
        StubBackend(BackendKind.AUR, [update("spotify", BackendKind.AUR)]),
    ]
    result = UpdateManager(backends).check_updates()
    pacman_status = result.status_for(BackendKind.PACMAN)
    assert pacman_status is not None
    assert pacman_status.ok is False
    assert "unexpected boom" in (pacman_status.error or "")
    assert [u.name for u in result.updates] == ["spotify"]


def test_base_backend_unavailable_errors_are_isolated() -> None:
    backends = [
        StubBackend(BackendKind.PACMAN, error=BackendUnavailableError("missing")),
        StubBackend(BackendKind.AUR, [update("spotify", BackendKind.AUR)]),
    ]
    result = UpdateManager(backends).check_updates()
    assert result.total == 1
    status = result.status_for(BackendKind.PACMAN)
    assert status is not None
    assert status.status is SourceStatus.UNAVAILABLE
    assert status.reason == "missing"
    assert status.error is None


def test_malformed_backend_update_list_is_isolated() -> None:
    class NonListBackend(StubBackend):
        def list_updates(self):
            return None

    class MixedItemsBackend(StubBackend):
        def list_updates(self):
            return [update("spotify", BackendKind.AUR), "not-an-update"]

    backends = [
        NonListBackend(BackendKind.PACMAN, [update("bash", BackendKind.PACMAN)]),
        MixedItemsBackend(BackendKind.AUR, []),
        StubBackend(BackendKind.FLATPAK, [update("org.gimp.GIMP", BackendKind.FLATPAK)]),
    ]

    result = UpdateManager(backends).check_updates()

    # Malformed backends fail individually and contribute nothing; the healthy
    # backend's updates are still returned.
    assert [item.name for item in result.updates] == ["org.gimp.GIMP"]
    pacman_status = result.status_for(BackendKind.PACMAN)
    aur_status = result.status_for(BackendKind.AUR)
    assert pacman_status is not None and not pacman_status.ok
    assert "expected a list" in (pacman_status.error or "")
    assert aur_status is not None and not aur_status.ok
    assert "non-Update" in (aur_status.error or "")
    flatpak_status = result.status_for(BackendKind.FLATPAK)
    assert flatpak_status is not None and flatpak_status.ok


def test_malformed_update_metadata_and_source_mismatch_are_isolated() -> None:
    wrong_source = Update(
        package_id="bash",
        name="bash",
        installed_version="1.0",
        available_version="2.0",
        source=BackendKind.PACMAN,
    )
    bad_name = Update(
        package_id="spotify",
        name=None,  # type: ignore[arg-type]
        installed_version="1.0",
        available_version="2.0",
        source=BackendKind.AUR,
    )
    backends = [
        StubBackend(BackendKind.AUR, [wrong_source]),
        StubBackend(BackendKind.FLATPAK, [bad_name]),
        StubBackend(BackendKind.PACMAN, [update("vlc", BackendKind.PACMAN)]),
    ]

    result = UpdateManager(backends).check_updates()

    assert [item.name for item in result.updates] == ["vlc"]
    aur_status = result.status_for(BackendKind.AUR)
    flatpak_status = result.status_for(BackendKind.FLATPAK)
    pacman_status = result.status_for(BackendKind.PACMAN)
    assert aur_status is not None and not aur_status.ok
    assert "does not match backend kind" in (aur_status.error or "")
    assert flatpak_status is not None and not flatpak_status.ok
    assert "Update.name must be a string" in (flatpak_status.error or "")
    assert pacman_status is not None and pacman_status.ok
    assert pacman_status.update_count == 1


@pytest.mark.parametrize(
    ("kind", "scope"),
    [
        (BackendKind.FLATPAK, ""),
        (BackendKind.FLATPAK, " "),
        (BackendKind.FLATPAK, "unknown"),
        (BackendKind.AUR, "user"),
    ],
)
def test_invalid_update_scope_fails_only_its_source(kind: BackendKind, scope: str) -> None:
    invalid = replace(update("invalid", kind), installation=scope)
    pacman = update("bash", BackendKind.PACMAN)
    result = UpdateManager(
        [
            StubBackend(kind, [update("valid", kind), invalid]),
            StubBackend(BackendKind.PACMAN, [pacman]),
        ]
    ).check_updates()

    assert result.updates == (pacman,)
    status = result.status_for(kind)
    assert status is not None and status.status is SourceStatus.FAILED
    assert status.update_count == 0
    assert "installation scope" in (status.error or "")


def test_malformed_backend_warnings_are_isolated() -> None:
    class BadWarningsBackend(StubBackend):
        @property
        def last_warnings(self):
            return None

    result = UpdateManager(
        [
            BadWarningsBackend(BackendKind.AUR, [update("spotify", BackendKind.AUR)]),
            StubBackend(BackendKind.PACMAN, [update("bash", BackendKind.PACMAN)]),
        ]
    ).check_updates()

    assert [item.name for item in result.updates] == ["bash"]
    aur_status = result.status_for(BackendKind.AUR)
    assert aur_status is not None and not aur_status.ok
    assert "warnings must be a sequence of strings" in (aur_status.error or "")


def test_duplicate_updates_are_removed() -> None:
    duplicate = update("bash", BackendKind.PACMAN)
    backend = StubBackend(
        BackendKind.PACMAN,
        [
            duplicate,
            update("bash", BackendKind.PACMAN, available="9.9"),
            update("vlc", BackendKind.PACMAN),
        ],
    )
    other = StubBackend(BackendKind.AUR, [update("spotify", BackendKind.AUR)])

    result = UpdateManager([backend, other]).check_updates()

    names = [item.name for item in result.updates]
    assert names.count("bash") == 1
    assert len(names) == len(set(names))
    # First occurrence wins.
    bash = next(item for item in result.updates if item.name == "bash")
    assert bash.available_version == "2.0"
    status = result.status_for(BackendKind.PACMAN)
    assert status is not None and status.ok and status.update_count == 2


def test_same_name_in_different_sources_is_not_deduplicated() -> None:
    pacman_update = update("bash", BackendKind.PACMAN)
    aur_update = update("bash", BackendKind.AUR)
    assert pacman_update.key != aur_update.key

    result = UpdateManager(
        [
            StubBackend(BackendKind.PACMAN, [pacman_update]),
            StubBackend(BackendKind.AUR, [aur_update]),
        ]
    ).check_updates()

    assert result.total == 2
    assert {item.source for item in result.updates} == {BackendKind.PACMAN, BackendKind.AUR}


def test_empty_results_produce_no_updates() -> None:
    result = UpdateManager(
        [
            StubBackend(BackendKind.PACMAN),
            StubBackend(BackendKind.AUR),
            StubBackend(BackendKind.FLATPAK),
        ]
    ).check_updates()
    assert result.total == 0
    assert result.updates == ()
    assert all(status.ok and status.update_count == 0 for status in result.statuses)


def test_concurrent_checks_are_prevented() -> None:
    started = threading.Event()
    release = threading.Event()

    class BlockingBackend(StubBackend):
        def list_updates(self) -> list[Update]:
            started.set()
            assert release.wait(timeout=5.0)
            return [update("bash", BackendKind.PACMAN)]

    manager = UpdateManager([BlockingBackend(BackendKind.PACMAN)])
    results: list[object] = []
    errors: list[BaseException] = []

    def run_first() -> None:
        try:
            results.append(manager.check_updates())
        except BaseException as exc:  # pragma: no cover - test plumbing
            errors.append(exc)

    thread = threading.Thread(target=run_first)
    thread.start()
    assert started.wait(timeout=2.0)
    assert manager.is_checking

    with pytest.raises(UpdateCheckInProgressError):
        manager.check_updates()

    release.set()
    thread.join(timeout=5.0)
    assert not thread.is_alive()
    assert not errors
    assert len(results) == 1
    assert not manager.is_checking
    assert manager.last_result is results[0]


def test_check_after_failure_still_runs() -> None:
    class FlakyBackend(StubBackend):
        calls = 0

        def list_updates(self) -> list[Update]:
            type(self).calls += 1
            raise UpdateCheckError("broken")

    manager = UpdateManager([FlakyBackend(BackendKind.PACMAN)])
    first = manager.check_updates()
    second = manager.check_updates()
    assert first.total == second.total == 0
    assert FlakyBackend.calls == 2
    assert manager.last_result is second


def test_timestamps_are_recent_utc() -> None:
    result = UpdateManager([]).check_updates()
    assert result.started_at >= datetime(2025, 1, 1, tzinfo=UTC)
    assert result.finished_at >= result.started_at
    assert result.duration_seconds >= 0.0


def test_update_manager_rejects_duplicate_source_backends() -> None:
    first = StubBackend(BackendKind.PACMAN, [update("bash", BackendKind.PACMAN)])
    second = StubBackend(BackendKind.PACMAN, [update("editor", BackendKind.PACMAN)])

    with pytest.raises(ValueError, match="one backend per source"):
        UpdateManager([first, second])
