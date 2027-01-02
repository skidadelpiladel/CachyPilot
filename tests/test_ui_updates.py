"""Offscreen Qt tests for update checking UI states and background workers."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cachypilot.backends import discover_backends
from cachypilot.backends.base import BackendStatus, PackageBackend
from cachypilot.backends.flatpak import FlatpakBackend
from cachypilot.backends.pacman import PacmanBackend
from cachypilot.core.errors import CommandError
from cachypilot.core.models import BackendKind, Package, Update
from cachypilot.database.store import Database
from cachypilot.ui.main_window import MainWindow
from cachypilot.ui.pages.dashboard import DashboardPage
from cachypilot.ui.pages.packages import PackagesPage
from cachypilot.ui.workers import InstalledPackagesWorker, UpdateCheckWorker
from cachypilot.updates import BackendCheckStatus, SourceStatus, UpdateCheckResult, UpdateManager
from fakes import FakeRunner, make_which


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    return app


def make_result(
    updates: list[Update] | None = None,
    *,
    failed: dict[BackendKind, str] | None = None,
    unavailable: dict[BackendKind, str] | None = None,
    duration: float = 1.25,
) -> UpdateCheckResult:
    updates = list(updates or [])
    failed = dict(failed or {})
    unavailable = dict(unavailable or {})
    statuses: list[BackendCheckStatus] = []
    for kind in BackendKind:
        if kind in unavailable:
            statuses.append(
                BackendCheckStatus(
                    kind=kind,
                    status=SourceStatus.UNAVAILABLE,
                    update_count=0,
                    reason=unavailable[kind],
                    duration_seconds=0.1,
                )
            )
        elif kind in failed:
            statuses.append(
                BackendCheckStatus(
                    kind=kind,
                    status=SourceStatus.FAILED,
                    update_count=0,
                    error=failed[kind],
                    duration_seconds=0.1,
                )
            )
        else:
            statuses.append(
                BackendCheckStatus(
                    kind=kind,
                    status=SourceStatus.SUCCESS,
                    update_count=sum(1 for item in updates if item.source is kind),
                    duration_seconds=0.2,
                )
            )
    started = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    return UpdateCheckResult(
        updates=tuple(updates),
        statuses=tuple(statuses),
        started_at=started,
        finished_at=started + timedelta(seconds=duration),
    )


def sample_updates() -> list[Update]:
    return [
        Update("bash", "bash", "5.3.1-1", "5.3.2-1", BackendKind.PACMAN),
        Update("spotify", "spotify", "1.2.63-1", "1.2.64-1", BackendKind.AUR, "AUR"),
        Update(
            "org.gimp.GIMP",
            "GIMP",
            "2.10.38",
            "2.10.40",
            BackendKind.FLATPAK,
            "flathub",
        ),
    ]


def fake_backends():
    return discover_backends(
        runner=FakeRunner(),
        which=make_which(["pacman", "yay", "flatpak"]),
    )


def wait_until(app: QApplication, predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition was not met before timeout")


@pytest.mark.parametrize("startup", ["ready", "failed", "closing"])
def test_startup_check_waits_for_history(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch, startup: str
) -> None:
    database = Database(tmp_path / "history.db")
    checks: list[None] = []

    class SuccessfulManager:
        is_checking = False

        def check_updates(self) -> UpdateCheckResult:
            checks.append(None)
            return make_result()

    def fail_history() -> None:
        raise OSError("simulated startup failure")

    if startup == "failed":
        monkeypatch.setattr(database, "initialise", fail_history)
    window = MainWindow(backends=[], update_manager=SuccessfulManager(), database=database)
    try:
        window._dashboard._check_button.click()
        window._packages._updates_check_button.click()
        assert window._update_worker is None
        assert not checks
        if startup == "closing":
            window.close()

        wait_until(qapp, lambda: window._history_worker is None and window._update_worker is None)

        if startup == "closing":
            assert not checks
            assert not window._close_when_done
        else:
            assert len(checks) == 1
            assert window._dashboard._last_result is not None
            if startup == "ready":
                assert len(database.list_check_history()) == 1
            else:
                assert "simulated startup failure" in window._dashboard._history_label.text()
                assert "simulated startup failure" in window._history._status.text()
    finally:
        window.close()


def test_main_window_persists_completed_checks_and_shows_history(
    qapp: QApplication, tmp_path
) -> None:
    database = Database(tmp_path / "history.db")

    class SuccessfulManager:
        is_checking = False

        def check_updates(self):
            return make_result()

    window = MainWindow(
        backends=fake_backends(), update_manager=SuccessfulManager(), database=database
    )
    assert window._history._status.text() == "Loading update history…"
    wait_until(qapp, lambda: window._history_ready and window._history_worker is None)
    assert window._dashboard._history_label.text() == "No completed checks yet."
    assert window._history._status.text() == "No saved checks yet."

    window.request_update_check()
    wait_until(qapp, lambda: window._update_worker is None)

    history = database.list_check_history()
    assert len(history) == 1
    assert history[0].outcome.value == "success"
    assert "success" in window._dashboard._history_label.text()
    assert window._history._list.count() == 1
    window._packages._filter_combo.setCurrentIndex(window._packages._filter_combo.findData("aur"))
    wait_until(qapp, lambda: window._meta_worker is None)
    assert database.get_meta("update_source_filter") == "aur"

    window.close()
    restored = MainWindow(backends=[], database=Database(database.path))
    wait_until(qapp, lambda: restored._history_ready and restored._history_worker is None)
    assert "success" in restored._dashboard._history_label.text()
    assert restored._packages._filter_combo.currentData() == "aur"
    assert "Outcome: success" in restored._history._details.toPlainText()
    restored.close()


def test_history_page_browses_bounded_results_with_keyboard(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cachypilot.ui.workers.HISTORY_LIMIT", 2)
    database = Database(tmp_path / "history.db")
    database.initialise()
    result = make_result(
        sample_updates()[:1],
        failed={BackendKind.AUR: "helper timed out"},
        unavailable={BackendKind.FLATPAK: "tool missing"},
    )
    result = replace(
        result,
        statuses=tuple(
            replace(status, warnings=("custom <warning>",))
            if status.kind is BackendKind.PACMAN
            else status
            for status in result.statuses
        ),
    )
    database.begin_check(result.started_at - timedelta(minutes=2))
    database.begin_check(result.started_at - timedelta(minutes=1))

    class MixedManager:
        is_checking = False

        def check_updates(self) -> UpdateCheckResult:
            return result

    window = MainWindow(backends=[], update_manager=MixedManager(), database=database)
    try:
        window.resize(800, 540)
        window.show()
        qapp.processEvents()
        assert window._dashboard._check_button.geometry().bottom() < window._stack.height()
        window._navigation.setCurrentRow(1)
        QTest.keyClick(window._navigation, Qt.Key.Key_Down)
        page = window._history
        assert window._stack.currentWidget() is page
        wait_until(qapp, lambda: window._history_worker is None)
        assert window.height() == 540
        assert page._list.count() == 2
        page._list.setCurrentRow(0)
        assert "Incomplete" in page._list.currentItem().text()
        assert "Outcome: incomplete" in page._details.toPlainText()
        assert "Updates found" not in page._details.toPlainText()
        assert "incomplete" in window._dashboard._history_label.text()
        assert "0 update(s)" not in window._dashboard._history_label.text()
        assert all(entry.outcome.value == "running" for entry in database.list_check_history())

        window.request_update_check()
        wait_until(qapp, lambda: window._update_worker is None)
        assert page._list.count() == 2
        assert page._list.currentRow() == 1
        QTest.keyClick(page._list, Qt.Key.Key_Up)
        details = page._details.toPlainText()
        assert "Outcome: partial" in details
        assert "pacman: success · 1 update(s)" in details
        assert "aur: failed · helper timed out" in details
        assert "flatpak: unavailable · tool missing" in details
        assert "pacman: custom <warning>" in details
        assert "Advisory coverage: unavailable" in details
        assert page._details.isVisible() and page._details.isReadOnly()
    finally:
        window.close()


def test_history_compares_only_adjacent_successful_checks(qapp: QApplication) -> None:
    from cachypilot.database.store import CheckHistoryEntry, CheckOutcome
    from cachypilot.ui.pages.history import HistoryPage

    now = datetime.now(UTC)
    stamp = now.isoformat()
    older = (now - timedelta(hours=1)).isoformat()
    current = CheckHistoryEntry(
        "latest", stamp, stamp, CheckOutcome.SUCCESS, 3, "normal", "unavailable", (), ()
    )
    previous = replace(
        current, run_id="older", started_at=older, finished_at=older, total_updates=1
    )
    page = HistoryPage()
    page.set_history((current, previous))
    assert "+2 vs previous check" in page._summary.text()
    page.set_history((current, replace(previous, outcome=CheckOutcome.PARTIAL)))
    assert "previous" not in page._summary.text()
    page.set_history((replace(current, outcome=CheckOutcome.FAILED, total_updates=0), previous))
    assert page._summary.text() == "Failed"
    assert "Updates found: N/A" in page._details.toPlainText()


def test_history_write_failure_does_not_discard_update_result(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "history.db")
    original_complete = database.complete_check

    def failed_complete(*args, **kwargs):
        raise OSError("simulated storage failure")

    monkeypatch.setattr(database, "complete_check", failed_complete)
    window = MainWindow(backends=fake_backends(), database=database)
    wait_until(qapp, lambda: window._history_ready and window._history_worker is None)

    window.request_update_check()
    wait_until(qapp, lambda: window._update_worker is None)

    assert window._dashboard._last_result is not None
    assert "simulated storage failure" in window._dashboard._history_label.text()
    assert "simulated storage failure" in window._history._status.text()
    monkeypatch.setattr(database, "complete_check", original_complete)


def make_dashboard(qapp: QApplication) -> DashboardPage:
    page = DashboardPage(fake_backends())
    wait_until(
        qapp,
        lambda: not page.is_refreshing_status and page._status_worker is None,
    )
    return page


class BlockingBackend(PackageBackend):
    """Backend that records calls and blocks until released."""

    _default_executable = "stub"

    def __init__(self, kind: BackendKind, release: object) -> None:
        super().__init__(runner=FakeRunner(), which=lambda _name: None)
        self.kind = kind
        self._release = release
        self.calls = 0

    def list_installed(self) -> list[Package]:
        return []

    def list_updates(self) -> list[Update]:
        self.calls += 1
        self._release.wait(timeout=5.0)
        return [
            Update("bash", "bash", "5.3.1-1", "5.3.2-1", BackendKind.PACMAN),
            Update("vlc", "vlc", "3.0.20-1", "3.0.21-1", BackendKind.PACMAN),
        ]


class FailingManager:
    is_checking = False

    def check_updates(self) -> UpdateCheckResult:
        raise RuntimeError("backend manager exploded")


def test_dashboard_activity_and_package_navigation(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cachypilot.database.store import CheckHistoryEntry, CheckOutcome
    from cachypilot.ui.widgets.activity import source_shares

    monkeypatch.setattr(DashboardPage, "refresh", lambda self: None)
    window = MainWindow(backends=[])
    page = window._dashboard
    window.resize(800, 540)
    window.show()
    try:
        result = make_result(sample_updates())
        window._on_update_check_finished(result)
        assert sum(source_shares(result).values()) == result.total
        assert not source_shares(make_result())
        assert not source_shares(
            make_result(sample_updates()[:1], failed={BackendKind.AUR: "error"})
        )
        window._show_history(())
        assert page._chart.isHidden()
        entries = tuple(
            CheckHistoryEntry(
                str(i), stamp, stamp, CheckOutcome.SUCCESS, i, "normal", "unavailable", (), ()
            )
            for i in range(9)
            for stamp in [(result.started_at - timedelta(days=i)).isoformat()]
        )
        window._show_history(entries[:1])
        assert page._chart.isHidden() and not page._single.isHidden()
        page._single.click()
        assert window._stack.currentWidget() is window._history
        window._navigation.setCurrentRow(0)
        entries = (
            entries[0],
            replace(entries[1], outcome=CheckOutcome.FAILED, total_updates=0),
            *entries[2:],
        )
        window._show_history(entries)
        qapp.processEvents()
        assert page._chart.entries == entries[:8][::-1]
        column = page._chart.layout().itemAt(6).widget()
        assert "failed" in column.accessibleName() and "0 updates" not in column.accessibleName()
        column.setFocus()
        QTest.keyClick(column, Qt.Key.Key_Space)
        assert window._history._list.currentRow() == 1
        assert "not saved" in window._history._details.toPlainText()
        window._navigation.setCurrentRow(0)
        QTest.mouseClick(page._chart.layout().itemAt(0).widget(), Qt.MouseButton.LeftButton)
        assert window._history._list.currentRow() == 7
        window._navigation.setCurrentRow(0)
        window._packages._tabs.setCurrentIndex(1)
        page._review_button.click()
        assert window._stack.currentWidget() is window._packages
        assert window._packages._tabs.currentIndex() == 0
        assert window._packages._updates_table.rowCount() == result.total
        page.set_history_error("storage unavailable")
        assert page._chart.isHidden() and not page._chart.entries
    finally:
        window.close()


class TestDashboardUpdates:
    def test_checking_state_disables_button(self, qapp: QApplication) -> None:
        page = make_dashboard(qapp)
        assert page._check_button.isEnabled()
        assert page._total_updates_label.text() == "Updates not checked yet"

        page.set_checking(True)
        assert not page._check_button.isEnabled()
        assert page._total_updates_label.text() == "Checking for updates\u2026"

        page.set_checking(False)
        assert page._check_button.isEnabled()
        assert page._total_updates_label.text() == "Updates not checked yet"

    def test_displays_counts_errors_and_timestamp(self, qapp: QApplication) -> None:
        page = make_dashboard(qapp)
        result = make_result(
            sample_updates(),
            failed={BackendKind.FLATPAK: "flatpak is not installed"},
        )

        page.set_check_result(result)

        assert page._total_updates_label.text() == "3 update(s) available"
        assert page._count_labels[BackendKind.PACMAN].text() == "pacman: 1 update(s)"
        assert page._count_labels[BackendKind.AUR].text() == "aur: 1 update(s)"
        flatpak_text = page._count_labels[BackendKind.FLATPAK].text()
        assert "check failed" in flatpak_text
        assert "flatpak is not installed" in flatpak_text
        assert "Last check:" in page._last_check_label.text()
        assert "1.2 s" in page._last_check_label.text()
        source_text = page._source_labels[BackendKind.FLATPAK].text()
        assert "flatpak is not installed" in source_text
        assert "1 update(s)" in page._source_labels[BackendKind.PACMAN].text()

    def test_no_updates_state(self, qapp: QApplication) -> None:
        page = make_dashboard(qapp)
        page.set_check_result(make_result([]))
        assert page._total_updates_label.text() == "No updates available"
        assert page._count_labels[BackendKind.PACMAN].text() == "pacman: 0 update(s)"

    def test_unavailable_source_displays_reason_without_calling_it_failed(
        self, qapp: QApplication
    ) -> None:
        result = make_result(unavailable={BackendKind.AUR: "no AUR helper installed"})
        dashboard = make_dashboard(qapp)
        dashboard.set_check_result(result)

        assert dashboard._count_labels[BackendKind.AUR].text() == (
            "aur: unavailable · no AUR helper installed"
        )
        assert (
            "unavailable: no AUR helper installed"
            in dashboard._source_labels[BackendKind.AUR].text()
        )

        packages = PackagesPage(fake_backends())
        packages.set_check_result(result)
        assert "Some sources are unavailable" in packages._updates_errors.text()
        assert "no AUR helper installed" in packages._updates_errors.text()

    def test_check_error_is_shown(self, qapp: QApplication) -> None:
        page = make_dashboard(qapp)
        assert page._update_error_label.isHidden()
        page.set_check_result(make_result(sample_updates()))
        assert page._count_labels[BackendKind.PACMAN].text() == "pacman: 1 update(s)"
        page.set_check_error("Update check failed: boom")
        assert not page._update_error_label.isHidden()
        assert "boom" in page._update_error_label.text()
        assert page._total_updates_label.text() == "Update check failed"
        assert page._last_check_label.text() == "Last check failed"
        assert page._count_labels[BackendKind.PACMAN].text() == "pacman: not checked"
        source_text = page._source_labels[BackendKind.PACMAN].text()
        assert "update(s)" not in source_text

    def test_check_button_emits_signal(self, qapp: QApplication) -> None:
        page = make_dashboard(qapp)
        emitted: list[bool] = []
        page.check_requested.connect(lambda: emitted.append(True))
        page._check_button.click()
        assert emitted == [True]

    def test_malformed_backend_status_is_isolated(self, qapp: QApplication) -> None:
        class BadStatusBackend(PackageBackend):
            kind = BackendKind.PACMAN
            _default_executable = "stub"

            def __init__(self) -> None:
                super().__init__(runner=FakeRunner(), which=make_which(["stub"]))

            def status(self):
                return None

            def list_installed(self) -> list[Package]:
                return []

            def list_updates(self) -> list[Update]:
                return []

        page = DashboardPage([BadStatusBackend()])
        try:
            wait_until(
                qapp,
                lambda: not page.is_refreshing_status and page._status_worker is None,
            )
            text = page._source_labels[BackendKind.PACMAN].text()
            assert "not available" in text
            assert "expected BackendStatus" in text
        finally:
            page.close()

    def test_status_with_mismatched_kind_is_isolated(self, qapp: QApplication) -> None:
        class WrongKindStatusBackend(PackageBackend):
            kind = BackendKind.PACMAN
            _default_executable = "stub"

            def __init__(self) -> None:
                super().__init__(runner=FakeRunner(), which=make_which(["stub"]))

            def status(self):
                return BackendStatus(
                    kind=BackendKind.AUR,
                    available=True,
                    executable="/usr/bin/yay",
                )

            def list_installed(self) -> list[Package]:
                return []

            def list_updates(self) -> list[Update]:
                return []

        page = DashboardPage([WrongKindStatusBackend()])
        try:
            wait_until(
                qapp,
                lambda: not page.is_refreshing_status and page._status_worker is None,
            )
            text = page._source_labels[BackendKind.PACMAN].text()
            assert "not available" in text
            assert "does not match backend kind" in text
        finally:
            page.close()

    def test_status_refresh_runs_off_ui_thread(self, qapp: QApplication) -> None:
        import threading

        entered = threading.Event()
        release = threading.Event()

        class BlockingStatusBackend(PackageBackend):
            kind = BackendKind.PACMAN
            _default_executable = "stub"

            def __init__(self) -> None:
                super().__init__(runner=FakeRunner(), which=make_which(["stub"]))
                self.status_calls = 0

            def status(self) -> BackendStatus:
                self.status_calls += 1
                entered.set()
                assert release.wait(timeout=5.0)
                return BackendStatus(
                    kind=BackendKind.PACMAN,
                    available=True,
                    executable="/usr/bin/pacman",
                    version="Pacman v7.1.0",
                )

            def list_installed(self) -> list[Package]:
                return []

            def list_updates(self) -> list[Update]:
                return []

        backend = BlockingStatusBackend()
        page = DashboardPage([backend])
        try:
            wait_until(qapp, lambda: entered.is_set())
            assert page.is_refreshing_status
            assert not page._refresh_button.isEnabled()
            assert "checking status" in page._source_labels[BackendKind.PACMAN].text()
            page.refresh()
            assert backend.status_calls == 1
        finally:
            release.set()
        wait_until(
            qapp,
            lambda: not page.is_refreshing_status and page._status_worker is None,
        )
        assert page._refresh_button.isEnabled()
        label = page._source_labels[BackendKind.PACMAN].text()
        assert "available" in label
        assert "Pacman v7.1.0" in label

    def test_status_refresh_rejected_before_worker_thread_starts(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cachypilot.ui.workers import BackendStatusWorker

        monkeypatch.setattr(BackendStatusWorker, "start", lambda self: None)
        backends = fake_backends()
        page = DashboardPage(backends)
        first_worker = page._status_worker
        assert first_worker is not None
        assert page.is_refreshing_status
        assert not page._refresh_button.isEnabled()

        page.refresh()

        assert page._status_worker is first_worker
        assert not page._refresh_button.isEnabled()
        page._status_worker = None


class TestPackagesUpdatesTab:
    def test_source_filter_persists_and_restores(self, qapp: QApplication) -> None:
        page = PackagesPage([])
        changed: list[str] = []
        page.source_filter_changed.connect(changed.append)
        page._filter_combo.setCurrentIndex(page._filter_combo.findData("aur"))
        assert changed == ["aur"]

        restored = PackagesPage([])
        restored.set_source_filter(changed[0])
        assert restored._filter_combo.currentData() == "aur"

    def test_renders_updates_and_filters_by_source(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends())
        page.set_check_result(make_result(sample_updates()))

        assert page._updates_table.rowCount() == 3
        assert page._updates_table.item(0, 0).text() == "pacman"
        assert page._updates_table.item(0, 1).text() == "bash"
        assert page._updates_table.item(0, 2).text() == "5.3.1-1"
        assert page._updates_table.item(0, 3).text() == "5.3.2-1"
        assert page._updates_status.text() == "3 update(s) available."

        aur_index = page._filter_combo.findData("aur")
        page._filter_combo.setCurrentIndex(aur_index)
        assert page._updates_table.rowCount() == 1
        assert page._updates_table.item(0, 1).text() == "spotify"
        assert page._updates_status.text() == "Showing 1 of 3 update(s)."

        flatpak_index = page._filter_combo.findData("flatpak")
        page._filter_combo.setCurrentIndex(flatpak_index)
        assert page._updates_table.rowCount() == 1
        assert page._updates_table.item(0, 4).text() == "flathub"

    def test_no_updates_message(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends())
        page.set_check_result(make_result([]))
        assert page._updates_table.rowCount() == 0
        assert "All packages are up to date" in page._updates_status.text()

    def test_partial_failures_are_presented_with_results(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends())
        page.set_check_result(
            make_result(
                sample_updates(),
                failed={BackendKind.FLATPAK: "flatpak remote-ls failed"},
            )
        )
        assert page._updates_table.rowCount() == 3
        assert not page._updates_errors.isHidden()
        assert "flatpak: flatpak remote-ls failed" in page._updates_errors.text()

    def test_check_error_and_loading_states(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends())
        page.set_checking(True)
        assert not page._updates_check_button.isEnabled()
        assert page._updates_status.text() == "Checking for updates\u2026"

        page.set_checking(False)
        assert page._updates_check_button.isEnabled()
        assert page._updates_status.text() == "No update check has been run yet."

        page.set_check_error("Update check failed: network down")
        assert page._updates_status.text() == "Update check failed."
        assert not page._updates_errors.isHidden()
        assert "network down" in page._updates_errors.text()

    def test_check_button_emits_signal(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends())
        emitted: list[bool] = []
        page.check_requested.connect(lambda: emitted.append(True))
        page._updates_check_button.click()
        assert emitted == [True]

    def test_installed_packages_command_failure_is_reported_without_crashing(
        self, qapp: QApplication
    ) -> None:
        class FailingRunner:
            def run(self, argv, *, timeout=30):
                raise CommandError("could not launch command")

        good_runner = FakeRunner()
        good_runner.add(
            ["/usr/bin/flatpak", "list", "--app", "--columns=application,version"],
            stdout="org.gimp.GIMP\t2.10.38\n",
        )
        backends = [
            PacmanBackend(runner=FailingRunner(), which=make_which(["pacman"])),
            FlatpakBackend(runner=good_runner, which=make_which(["flatpak"])),
        ]
        page = PackagesPage(backends)

        page.refresh()

        wait_until(
            qapp,
            lambda: page._table.rowCount() == 1 and page._installed_worker is None,
        )
        assert page._table.item(0, 1).text() == "org.gimp.GIMP"
        summary = page._summary.text()
        assert "1 package(s)" in summary
        assert "pacman query failed: could not launch command" in summary

    def test_installed_packages_unexpected_backend_error_keeps_other_results(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        runner = FakeRunner()
        runner.add(
            ["/usr/bin/flatpak", "list", "--app", "--columns=application,version"],
            stdout="org.gimp.GIMP\t2.10.38\n",
        )
        pacman_backend = PacmanBackend(runner=runner, which=make_which(["pacman"]))
        flatpak_backend = FlatpakBackend(runner=runner, which=make_which(["flatpak"]))

        def broken() -> list[Package]:
            raise RuntimeError("backend bug")

        monkeypatch.setattr(pacman_backend, "list_installed", broken)
        page = PackagesPage([pacman_backend, flatpak_backend])

        page.refresh()

        wait_until(
            qapp,
            lambda: page._table.rowCount() == 1 and page._installed_worker is None,
        )
        assert page._table.rowCount() == 1
        assert "unexpected backend error: backend bug" in page._summary.text()

    def test_installed_packages_malformed_backend_result_is_isolated(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        runner = FakeRunner()
        runner.add(
            ["/usr/bin/flatpak", "list", "--app", "--columns=application,version"],
            stdout="org.gimp.GIMP\t2.10.38\n",
        )
        pacman_backend = PacmanBackend(runner=runner, which=make_which(["pacman"]))
        flatpak_backend = FlatpakBackend(runner=runner, which=make_which(["flatpak"]))

        monkeypatch.setattr(
            pacman_backend,
            "list_installed",
            lambda: [Package("bash", "5.3.2-1", BackendKind.PACMAN), "not-a-package"],
        )
        page = PackagesPage([pacman_backend, flatpak_backend])

        page.refresh()

        wait_until(
            qapp,
            lambda: page._table.rowCount() == 1 and page._installed_worker is None,
        )
        assert page._table.rowCount() == 1
        assert page._table.item(0, 1).text() == "org.gimp.GIMP"
        summary = page._summary.text()
        assert "1 package(s)" in summary
        assert "non-Package" in summary

    @pytest.mark.parametrize(
        ("bad_package", "expected_error"),
        [
            (Package(None, "1.0", BackendKind.PACMAN), "Package.name must be a non-blank string"),
            (
                Package("bash", "1.0", BackendKind.AUR),
                "does not match backend kind",
            ),
        ],
    )
    def test_malformed_installed_package_metadata_is_isolated(
        self,
        qapp: QApplication,
        monkeypatch: pytest.MonkeyPatch,
        bad_package: Package,
        expected_error: str,
    ) -> None:
        runner = FakeRunner()
        runner.add(
            ["/usr/bin/flatpak", "list", "--app", "--columns=application,version"],
            stdout="org.gimp.GIMP\t2.10.38\n",
        )
        pacman_backend = PacmanBackend(runner=runner, which=make_which(["pacman"]))
        flatpak_backend = FlatpakBackend(runner=runner, which=make_which(["flatpak"]))
        monkeypatch.setattr(pacman_backend, "list_installed", lambda: [bad_package])
        page = PackagesPage([pacman_backend, flatpak_backend])

        page.refresh()

        wait_until(
            qapp,
            lambda: page._table.rowCount() == 1 and page._installed_worker is None,
        )
        assert page._table.item(0, 1).text() == "org.gimp.GIMP"
        assert expected_error in page._summary.text()

    def test_installed_refresh_runs_off_ui_thread_and_ignores_duplicates(
        self, qapp: QApplication
    ) -> None:
        import threading

        entered = threading.Event()
        release = threading.Event()

        class BlockingInstalledBackend(PackageBackend):
            kind = BackendKind.PACMAN
            _default_executable = "stub"

            def __init__(self) -> None:
                super().__init__(runner=FakeRunner(), which=make_which(["stub"]))
                self.calls = 0

            def list_installed(self) -> list[Package]:
                self.calls += 1
                entered.set()
                assert release.wait(timeout=5.0)
                return [Package("bash", "5.3.2-1", BackendKind.PACMAN)]

            def list_updates(self) -> list[Update]:
                return []

        backend = BlockingInstalledBackend()
        page = PackagesPage([backend])
        finished: list[bool] = []
        page.refresh_finished.connect(lambda: finished.append(True))

        page.refresh()
        try:
            wait_until(qapp, lambda: entered.is_set())
            assert page.is_refreshing
            assert not page._refresh_button.isEnabled()
            assert "Loading installed packages" in page._summary.text()
            worker = page._installed_worker
            page.refresh()
            assert backend.calls == 1
            assert page._installed_worker is worker
        finally:
            release.set()

        wait_until(qapp, lambda: page._table.rowCount() == 1 and page._installed_worker is None)
        assert page._table.item(0, 1).text() == "bash"
        assert page._refresh_button.isEnabled()
        assert finished == [True]

    def test_installed_refresh_rejected_before_worker_thread_starts(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(InstalledPackagesWorker, "start", lambda self: None)
        page = PackagesPage(fake_backends())
        page.refresh()
        first_worker = page._installed_worker
        assert first_worker is not None
        assert page.is_refreshing
        assert not page._refresh_button.isEnabled()

        page.refresh()

        assert page._installed_worker is first_worker
        assert not page._refresh_button.isEnabled()
        page._installed_worker = None

    def test_close_waits_for_installed_packages_worker(self, qapp: QApplication) -> None:
        import threading

        entered = threading.Event()
        release = threading.Event()

        class BlockingInstalledBackend(PackageBackend):
            kind = BackendKind.PACMAN
            _default_executable = "stub"

            def __init__(self) -> None:
                super().__init__(runner=FakeRunner(), which=make_which(["stub"]))

            def list_installed(self) -> list[Package]:
                entered.set()
                assert release.wait(timeout=5.0)
                return []

            def list_updates(self) -> list[Update]:
                return []

        backend = BlockingInstalledBackend()
        window = MainWindow(backends=[backend], update_manager=UpdateManager([]))
        window._packages.refresh()
        try:
            wait_until(qapp, lambda: entered.is_set())
            window.close()
            assert window._close_when_done is True
            assert window._packages.is_refreshing
        finally:
            release.set()
        wait_until(qapp, lambda: not window._close_when_done)
        assert not window._packages.is_refreshing
        assert window._packages._installed_worker is None


class TestMainWindowUpdateChecks:
    def test_background_check_runs_and_prevents_duplicates(self, qapp: QApplication) -> None:
        import threading

        release = threading.Event()
        backend = BlockingBackend(BackendKind.PACMAN, release)
        manager = UpdateManager([backend])
        window = MainWindow(backends=[], update_manager=manager)

        window.request_update_check()
        wait_until(qapp, lambda: window._check_in_progress)

        assert not window._dashboard._check_button.isEnabled()
        assert not window._packages._updates_check_button.isEnabled()
        assert "Checking for updates" in window.statusBar().currentMessage()

        window.request_update_check()
        assert backend.calls == 1
        assert "already running" in window.statusBar().currentMessage()

        release.set()
        wait_until(
            qapp,
            lambda: not window._check_in_progress and window._update_worker is None,
        )

        assert backend.calls == 1
        assert window._dashboard._total_updates_label.text() == "2 update(s) available"
        assert window._packages._updates_table.rowCount() == 2
        assert window._dashboard._check_button.isEnabled()
        assert "Update check finished" in window.statusBar().currentMessage()
        assert "2 update(s) available" in window.statusBar().currentMessage()
        assert manager.last_result is not None
        window.close()

    def test_worker_failure_is_presented(self, qapp: QApplication) -> None:
        window = MainWindow(backends=[], update_manager=FailingManager())

        window.request_update_check()
        wait_until(
            qapp,
            lambda: not window._check_in_progress and window._update_worker is None,
        )

        assert "Update check failed" in window.statusBar().currentMessage()
        assert "backend manager exploded" in window.statusBar().currentMessage()
        assert not window._dashboard._update_error_label.isHidden()
        assert not window._packages._updates_errors.isHidden()
        assert "backend manager exploded" in window._packages._updates_errors.text()
        assert window._dashboard._check_button.isEnabled()
        assert window._packages._updates_check_button.isEnabled()
        window.close()

    def test_malformed_manager_result_is_presented_as_failure(self, qapp: QApplication) -> None:
        class MalformedManager:
            is_checking = False

            def check_updates(self):
                return object()

        window = MainWindow(backends=[], update_manager=MalformedManager())
        try:
            window.request_update_check()
            wait_until(
                qapp,
                lambda: not window._check_in_progress and window._update_worker is None,
            )
            assert "Update check failed" in window.statusBar().currentMessage()
            assert "expected UpdateCheckResult" in window.statusBar().currentMessage()
            assert not window._dashboard._update_error_label.isHidden()
            assert window._dashboard._check_button.isEnabled()
            assert window._packages._updates_check_button.isEnabled()
        finally:
            window.close()

    def test_request_while_old_worker_is_finishing_is_rejected(self, qapp: QApplication) -> None:
        manager = UpdateManager([])
        window = MainWindow(backends=[], update_manager=manager)

        class PendingWorker:
            def isRunning(self) -> bool:
                return False

        window._update_worker = PendingWorker()  # type: ignore[assignment]
        window.request_update_check()

        assert "already running" in window.statusBar().currentMessage()
        assert isinstance(window._update_worker, PendingWorker)
        window._update_worker = None
        window.close()

    def test_stale_worker_finished_signal_does_not_clear_new_worker(
        self, qapp: QApplication
    ) -> None:
        manager = UpdateManager([])
        window = MainWindow(backends=[], update_manager=manager)
        old_worker = UpdateCheckWorker(manager, window)
        old_worker.finished.connect(window._on_update_worker_finished)
        new_worker = UpdateCheckWorker(manager, window)
        window._update_worker = new_worker

        old_worker.finished.emit()

        assert window._update_worker is new_worker
        window._update_worker = None
        new_worker.deleteLater()
        window.close()


def test_select_all_respects_source_filter(qapp: QApplication) -> None:
    page = PackagesPage(fake_backends())
    updates = sample_updates()
    page.set_check_result(make_result(updates))
    page.set_source_filter("aur")
    page._select_all_button.click()

    assert page._selected_keys == {
        update.key for update in updates if update.source is BackendKind.AUR
    }

    page.set_source_filter("flatpak")
    page._select_all_button.click()
    assert page._selected_keys == {
        update.key for update in updates if update.source is not BackendKind.PACMAN
    }

    page.set_check_result(make_result([updates[0]]))
    assert not page._select_all_button.isEnabled()


def test_preference_write_failure_preserves_dashboard_history(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DashboardPage, "refresh", lambda self: None)
    database = Database(tmp_path / "history.sqlite")
    database.initialise()
    database.begin_check(make_result().started_at)
    window = MainWindow(backends=[])
    try:
        window._show_history(database.list_check_history())
        summary = window._dashboard._history_label.text()
        assert "incomplete" in summary

        window._on_preference_failure("Could not save application preference")

        assert window.statusBar().currentMessage() == "Could not save application preference"
        assert window._dashboard._history_label.text() == summary
    finally:
        window.close()


@pytest.mark.parametrize("state", ["failed", "unavailable", "partial", "complete"])
def test_zero_updates_with_incomplete_sources(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    monkeypatch.setattr(DashboardPage, "refresh", lambda self: None)
    page = DashboardPage(fake_backends())
    result = make_result()
    if state == "failed":
        result = make_result(failed={BackendKind.AUR: "helper timed out"})
    elif state == "unavailable":
        result = make_result(unavailable={BackendKind.AUR: "helper missing"})
    elif state == "partial":
        result = replace(
            result,
            statuses=tuple(
                replace(status, partial=True) if status.kind is BackendKind.FLATPAK else status
                for status in result.statuses
            ),
        )
    page.set_check_result(result)
    expected = (
        "No updates available" if state == "complete" else "No updates found (check incomplete)"
    )
    assert page._total_updates_label.text() == expected


def test_compact_package_actions_follow_table_in_keyboard_order(qapp: QApplication) -> None:
    page = PackagesPage(fake_backends())
    page.resize(736, 518)
    page.set_check_result(make_result(sample_updates()))
    page.show()
    qapp.processEvents()
    try:
        page._filter_combo.setFocus()
        QTest.keyClick(page._filter_combo, Qt.Key.Key_Tab)
        assert page._updates_check_button.hasFocus()
        QTest.keyClick(page._updates_check_button, Qt.Key.Key_Tab)
        assert page._updates_table.hasFocus()
        QTest.keyClick(page._updates_table, Qt.Key.Key_Tab)
        assert page._select_all_button.hasFocus()
        QTest.keyClick(page._select_all_button, Qt.Key.Key_Space)
        assert page._review_button.isEnabled()
        page._tabs.setCurrentIndex(1)
        assert page._table.isVisible()
        assert page._refresh_button.isVisible()
    finally:
        page.close()
