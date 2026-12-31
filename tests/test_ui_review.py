"""Offscreen Qt tests for update selection and transaction review planning."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cachypilot.backends import discover_backends
from cachypilot.core.models import BackendKind, Update
from cachypilot.execution import (
    ExecutionStatus,
    NullProcessInspector,
    ProcessInspection,
)
from cachypilot.transactions import TransactionPlan
from cachypilot.ui.dialogs.execution_preview import ExecutionPreviewDialog
from cachypilot.ui.dialogs.transaction_review import TransactionReviewDialog
from cachypilot.ui.pages.packages import PackagesPage
from cachypilot.updates import BackendCheckStatus, SourceStatus, UpdateCheckResult
from fakes import FakeRunner, make_which

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest"])
    return app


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
    finished_at: datetime = NOW,
    failed: dict[BackendKind, str] | None = None,
    warnings: dict[BackendKind, tuple[str, ...]] | None = None,
) -> UpdateCheckResult:
    updates = list(updates if updates is not None else sample_updates())
    failed = dict(failed or {})
    warnings = dict(warnings or {})
    statuses = []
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
                    update_count=sum(1 for item in updates if item.source is kind),
                    warnings=warnings.get(kind, ()),
                )
            )
    return UpdateCheckResult(
        updates=tuple(updates),
        statuses=tuple(statuses),
        started_at=finished_at - timedelta(seconds=1),
        finished_at=finished_at,
    )


def fake_backends(available: list[str] | None = None):
    return discover_backends(
        runner=FakeRunner(),
        which=make_which(available if available is not None else ["pacman", "yay", "flatpak"]),
    )


def check_item(page: PackagesPage, row: int, checked: bool) -> None:
    item = page._updates_table.item(row, 1)
    assert item is not None
    item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)


class TestPackagesSelection:
    def test_rows_are_checkable_and_show_sources_and_versions(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(make_result())

        assert page._updates_table.rowCount() == 4
        assert page._updates_table.item(0, 0).text() == "pacman"
        assert page._updates_table.item(0, 1).text() == "bash"
        assert page._updates_table.item(0, 2).text() == "5.3.1-1"
        assert page._updates_table.item(0, 3).text() == "5.3.2-1"
        assert page._updates_table.item(0, 4).text() == "\u2014"
        item = page._updates_table.item(0, 1)
        assert item is not None
        assert item.flags() & Qt.ItemFlag.ItemIsUserCheckable
        assert not page._review_button.isEnabled()

        check_item(page, 0, True)

        assert page._selected_keys == {
            (BackendKind.PACMAN, "bash", ""),
            (BackendKind.PACMAN, "vlc", ""),
        }
        assert page._selected_label.text() == "2 selected"
        assert page._review_button.isEnabled()

    def test_pacman_selection_is_atomic(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(make_result())

        check_item(page, 0, True)
        assert page._updates_table.item(0, 1).checkState() == Qt.CheckState.Checked
        assert page._updates_table.item(1, 1).checkState() == Qt.CheckState.Checked

        # Unchecking either pacman update clears the whole repository group.
        check_item(page, 1, False)
        assert page._selected_keys == set()
        assert page._updates_table.item(0, 1).checkState() == Qt.CheckState.Unchecked
        assert not page._review_button.isEnabled()

    def test_selection_persists_across_source_filter(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(make_result())

        check_item(page, 2, True)  # spotify (AUR)
        assert page._selected_keys == {(BackendKind.AUR, "spotify", "")}

        page._filter_combo.setCurrentIndex(page._filter_combo.findData("aur"))
        assert page._updates_table.rowCount() == 1
        assert page._updates_table.item(0, 1).checkState() == Qt.CheckState.Checked

        page._filter_combo.setCurrentIndex(page._filter_combo.findData("pacman"))
        assert page._updates_table.rowCount() == 2
        check_item(page, 0, True)
        assert page._selected_keys == {
            (BackendKind.AUR, "spotify", ""),
            (BackendKind.PACMAN, "bash", ""),
            (BackendKind.PACMAN, "vlc", ""),
        }

        page._filter_combo.setCurrentIndex(0)
        assert page._updates_table.rowCount() == 4
        for row in (0, 1, 2):
            assert page._updates_table.item(row, 1).checkState() == Qt.CheckState.Checked
        assert page._updates_table.item(3, 1).checkState() == Qt.CheckState.Unchecked
        assert page._selected_label.text() == "3 selected"

    def test_select_all_and_clear_selection(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(make_result())

        page._select_all_button.click()
        assert len(page._selected_keys) == 4
        assert page._selected_label.text() == "4 selected"
        assert page._review_button.isEnabled()

        page._clear_selection_button.click()
        assert page._selected_keys == set()
        assert page._selected_label.text() == "0 selected"
        assert not page._review_button.isEnabled()

    def test_new_result_clears_selection_and_checking_disables_review(
        self, qapp: QApplication
    ) -> None:
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(make_result())
        page._select_all_button.click()
        assert page._review_button.isEnabled()

        page.set_checking(True)
        assert not page._review_button.isEnabled()
        assert not page._updates_check_button.isEnabled()
        page.set_checking(False)
        assert page._review_button.isEnabled()

        page.set_check_result(make_result(sample_updates()[:1]))
        assert page._selected_keys == set()
        assert not page._review_button.isEnabled()

    def test_check_error_clears_stale_selection_and_table(self, qapp: QApplication) -> None:
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(make_result())
        page._select_all_button.click()

        page.set_check_error("Update check failed: network down")

        assert page._result is None
        assert page._selected_keys == set()
        assert page._updates_table.rowCount() == 0
        assert not page._review_button.isEnabled()

    def test_open_review_dialog_creates_plan_from_selection(self, qapp, monkeypatch) -> None:
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(make_result())
        page._select_all_button.click()
        created_plans: list[TransactionPlan] = []
        page.plan_created.connect(created_plans.append)

        def fake_exec(dialog: TransactionReviewDialog) -> int:
            assert dialog.plan is None
            dialog._confirm_checkbox.setChecked(True)
            assert dialog._create_button.isEnabled()
            dialog._create_button.click()
            assert dialog.plan is not None
            return 0

        monkeypatch.setattr(TransactionReviewDialog, "exec", fake_exec)
        page.open_review_dialog()

        assert page._last_review_dialog is not None
        assert len(created_plans) == 1
        assert page._last_plan is created_plans[0]
        assert page._last_plan.total == 4
        assert page._last_plan.full_system_upgrade is True


class TestTransactionReviewDialog:
    def test_displays_entries_sources_and_warnings(self, qapp: QApplication) -> None:
        result = make_result()
        dialog = TransactionReviewDialog(
            result,
            [update.key for update in sample_updates()],
            fake_backends(),
            clock=lambda: NOW,
        )

        assert dialog._table.rowCount() == 4
        assert [dialog._table.item(0, col).text() for col in range(5)] == [
            "pacman",
            "bash",
            "5.3.1-1",
            "5.3.2-1",
            "\u2014",
        ]
        assert dialog._table.item(2, 0).text() == "aur"
        assert dialog._table.item(2, 4).text() == "AUR"
        assert dialog._table.item(3, 4).text() == "flathub (system)"

        source_text = dialog._source_info.text()
        assert "pacman: 2 update(s)" in source_text
        assert "full-system upgrade" in source_text
        assert "aur: 1 update(s)" in source_text
        assert "flatpak: 1 update(s)" in source_text

        assert not dialog._warnings_box.isHidden()
        warnings = dialog._warnings.toPlainText()
        assert "full-system upgrade" in warnings
        assert "AUR packages are built from source" in warnings
        assert "Flatpak updates" in warnings
        assert dialog._errors_label.isHidden()
        assert dialog.validation.is_valid

    def test_compact_review_warnings_can_be_scrolled_with_keyboard(
        self, qapp: QApplication
    ) -> None:
        warnings = tuple(f"Warning {i}: review the source before planning." for i in range(20))
        result = make_result(warnings={BackendKind.FLATPAK: warnings})
        dialog = TransactionReviewDialog(
            result, [update.key for update in result.updates], fake_backends(), clock=lambda: NOW
        )
        try:
            dialog.resize(760, 500)
            dialog.show()
            qapp.processEvents()
            view = dialog._warnings
            assert view.isReadOnly()
            assert warnings[-1] in view.toPlainText()
            scrollbar = view.verticalScrollBar()
            assert scrollbar.maximum() > 0
            view.setFocus()
            QTest.keyClick(view, Qt.Key.Key_PageDown)
            assert scrollbar.value() > 0
            assert not dialog._confirm_checkbox.isChecked()
            assert not dialog._create_button.isEnabled()
        finally:
            dialog.close()

    def test_requires_explicit_confirmation_before_plan(self, qapp: QApplication) -> None:
        result = make_result()
        dialog = TransactionReviewDialog(
            result,
            [update.key for update in sample_updates()],
            fake_backends(),
            clock=lambda: NOW,
        )
        plans: list[TransactionPlan] = []
        dialog.plan_created.connect(plans.append)

        assert dialog.plan is None
        assert not dialog._confirm_checkbox.isChecked()
        assert not dialog._create_button.isEnabled()
        assert dialog._confirm_checkbox.isEnabled()

        dialog._confirm_checkbox.setChecked(True)
        assert dialog._create_button.isEnabled()
        dialog._create_button.click()

        assert dialog.plan is not None
        assert plans == [dialog.plan]
        assert dialog.plan.total == 4
        assert dialog.plan.full_system_upgrade is True
        assert "not executed" in dialog._plan_label.text()
        assert not dialog._plan_label.isHidden()
        assert not dialog._create_button.isEnabled()
        assert dialog._create_button.text() == "Plan Created (not executed)"
        assert not dialog._confirm_checkbox.isEnabled()

    def test_partial_pacman_selection_blocks_confirmation(self, qapp: QApplication) -> None:
        dialog = TransactionReviewDialog(
            make_result(),
            [(BackendKind.PACMAN, "bash")],
            fake_backends(),
            clock=lambda: NOW,
        )
        assert not dialog.validation.is_valid
        assert not dialog._errors_label.isHidden()
        assert "full-system upgrade" in dialog._errors_label.text()
        assert not dialog._confirm_checkbox.isEnabled()
        assert not dialog._create_button.isEnabled()

    def test_unavailable_selected_backend_blocks_plan(self, qapp: QApplication) -> None:
        dialog = TransactionReviewDialog(
            make_result(),
            [(BackendKind.AUR, "spotify")],
            fake_backends(["pacman", "flatpak"]),
            clock=lambda: NOW,
        )
        assert not dialog.validation.is_valid
        assert "aur backend is currently unavailable" in dialog._errors_label.text()
        assert not dialog._confirm_checkbox.isEnabled()
        assert not dialog._create_button.isEnabled()

    def test_unavailable_unselected_backend_is_warned(self, qapp: QApplication) -> None:
        dialog = TransactionReviewDialog(
            make_result(),
            [(BackendKind.PACMAN, "bash"), (BackendKind.PACMAN, "vlc")],
            fake_backends(["pacman", "yay"]),
            clock=lambda: NOW,
        )
        assert dialog.validation.is_valid
        assert not dialog._warnings_box.isHidden()
        assert "flatpak is currently unavailable" in dialog._warnings.toPlainText()
        assert dialog._confirm_checkbox.isEnabled()

    def test_stale_result_blocks_plan_immediately(self, qapp: QApplication) -> None:
        result = make_result(finished_at=NOW - timedelta(minutes=16))
        dialog = TransactionReviewDialog(
            result,
            [update.key for update in sample_updates()],
            fake_backends(),
            clock=lambda: NOW,
        )
        assert dialog.validation.stale
        assert not dialog._errors_label.isHidden()
        assert "stale" in dialog._errors_label.text()
        assert not dialog._confirm_checkbox.isEnabled()
        assert not dialog._create_button.isEnabled()

    def test_result_becoming_stale_before_confirmation_is_rejected(
        self, qapp: QApplication
    ) -> None:
        current = [NOW]
        dialog = TransactionReviewDialog(
            make_result(),
            [update.key for update in sample_updates()],
            fake_backends(),
            clock=lambda: current[0],
        )
        dialog._confirm_checkbox.setChecked(True)
        assert dialog._create_button.isEnabled()

        current[0] = NOW + timedelta(minutes=16)
        dialog._create_button.click()

        assert dialog.plan is None
        assert dialog.validation.stale
        assert "stale" in dialog._errors_label.text()
        assert not dialog._errors_label.isHidden()
        assert not dialog._create_button.isEnabled()

    def test_conflicting_selection_is_rejected(self, qapp: QApplication) -> None:
        updates = [
            Update("same-id", "same-id", "1", "2", BackendKind.PACMAN),
            Update("same-id", "same-id", "1", "2", BackendKind.AUR, "AUR"),
        ]
        dialog = TransactionReviewDialog(
            make_result(updates),
            [
                (BackendKind.PACMAN, "same-id"),
                (BackendKind.AUR, "same-id"),
            ],
            fake_backends(),
            clock=lambda: NOW,
        )
        assert not dialog.validation.is_valid
        assert "Conflicting selection" in dialog._errors_label.text()
        assert not dialog._confirm_checkbox.isEnabled()


def create_plan(result: UpdateCheckResult | None = None, *, backends=None):
    from cachypilot.transactions import create_transaction_plan

    result = result or make_result()
    backends = backends if backends is not None else fake_backends()
    return create_transaction_plan(
        result,
        [update.key for update in result.updates],
        confirmed=True,
        backends=backends,
        now=NOW,
    )


def wait_until(app: QApplication, predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition was not met before timeout")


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
    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def inspect(self) -> ProcessInspection:
        self.entered.set()
        if not self.release.wait(timeout=5.0):
            return ProcessInspection(problems=("inspection timed out in test",))
        return ProcessInspection()


class TestScopeAndPreviewIntegration:
    def test_flatpak_system_and_user_updates_are_separate_scopes(self, qapp: QApplication) -> None:
        updates = [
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
        result = make_result(updates)
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(result)
        assert page._updates_table.rowCount() == 2
        assert page._updates_table.item(0, 4).text() == "flathub (system)"
        assert page._updates_table.item(1, 4).text() == "flathub (user)"

        check_item(page, 0, True)
        check_item(page, 1, True)
        assert page._selected_keys == {
            (BackendKind.FLATPAK, "org.gimp.GIMP", "system"),
            (BackendKind.FLATPAK, "org.gimp.GIMP", "user"),
        }
        dialog = page._create_review_dialog()
        assert dialog.validation.is_valid
        assert dialog._table.rowCount() == 2
        assert dialog._table.item(0, 4).text() == "flathub (system)"
        assert dialog._table.item(1, 4).text() == "flathub (user)"
        assert "system: 1" in dialog._source_info.text()
        assert "user: 1" in dialog._source_info.text()

    def test_preview_button_enabled_only_after_plan_and_opens_simulation(
        self, qapp: QApplication, monkeypatch
    ) -> None:
        dialog = TransactionReviewDialog(
            make_result(),
            [update.key for update in sample_updates()],
            fake_backends(),
            clock=lambda: NOW,
            process_inspector=NullProcessInspector(),
            simulation_delay=0.0,
        )
        assert not dialog.preview_button.isEnabled()

        dialog._confirm_checkbox.setChecked(True)
        dialog._create_button.click()
        assert dialog.plan is not None
        assert dialog.preview_button.isEnabled()

        opened: list[ExecutionPreviewDialog] = []

        def fake_exec(self_dialog: ExecutionPreviewDialog) -> int:
            opened.append(self_dialog)
            assert self_dialog._plan is dialog.plan
            assert "SIMULATION ONLY" in self_dialog._banner.text()
            return 0

        monkeypatch.setattr(ExecutionPreviewDialog, "exec", fake_exec)
        dialog.preview_button.click()
        assert len(opened) == 1
        assert dialog._last_preview_dialog is opened[0]


class TestExecutionPreviewDialog:
    def make_dialog(
        self,
        *,
        scenario: str = "success",
        inspector=None,
    ) -> ExecutionPreviewDialog:
        result = make_result()
        plan = create_plan(result)
        dialog = ExecutionPreviewDialog(
            plan,
            result,
            fake_backends(),
            process_inspector=inspector or NullProcessInspector(),
            clock=lambda: NOW,
            delay=0.0,
        )
        index = dialog._scenario_combo.findData(scenario)
        dialog._scenario_combo.setCurrentIndex(index)
        return dialog

    def test_banner_and_confirmation_required(self, qapp: QApplication) -> None:
        dialog = self.make_dialog()
        assert "SIMULATION ONLY" in dialog._banner.text()
        assert "no commands are executed" in dialog._banner.text()
        assert not dialog._start_button.isEnabled()
        assert "Simulated" in dialog.windowTitle()
        dialog._confirm_checkbox.setChecked(True)
        assert dialog._start_button.isEnabled()
        dialog._confirm_checkbox.setChecked(False)
        assert not dialog._start_button.isEnabled()

    def test_successful_simulation_progress_and_clear_label(self, qapp: QApplication) -> None:
        dialog = self.make_dialog()
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)

        result = dialog.result
        assert result is not None
        assert result.status is ExecutionStatus.SUCCEEDED
        assert result.simulated
        assert dialog._progress_bar.value() == 100
        assert "simulated only" in dialog._status_label.text().lower()
        assert "no packages were changed" in dialog._status_label.text()
        assert dialog.progress_events
        assert all(event.simulated for event in dialog.progress_events)
        log_text = dialog._log.toPlainText()
        assert "downloading" in log_text
        assert "applying" in log_text
        assert "simulation finished" in log_text
        # Confirmation is cleared for any subsequent run.
        assert not dialog._confirm_checkbox.isChecked()
        assert not dialog._start_button.isEnabled()

    def test_failure_scenario_shows_structured_failure(self, qapp: QApplication) -> None:
        dialog = self.make_dialog(scenario="failure")
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)

        result = dialog.result
        assert result is not None
        assert result.status is ExecutionStatus.FAILED
        assert result.error is not None
        assert "Simulation failed" in dialog._status_label.text()
        assert "no packages were changed" in dialog._status_label.text()

    def test_cancellation_scenario_shows_cancelled(self, qapp: QApplication) -> None:
        dialog = self.make_dialog(scenario="cancelled")
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)

        result = dialog.result
        assert result is not None
        assert result.status is ExecutionStatus.CANCELLED
        assert "cancelled" in dialog._status_label.text().lower()
        assert "no packages were changed" in dialog._status_label.text()

    def test_conflicting_package_manager_blocks_simulation(self, qapp: QApplication) -> None:
        dialog = self.make_dialog(inspector=ActiveInspector(("pacman",)))
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        wait_until(
            qapp,
            lambda: dialog.worker is None and "could not start" in dialog._status_label.text(),
        )
        assert dialog.result is None
        assert "pacman" in dialog._status_label.text()
        assert "conflict" in dialog._log.toPlainText().lower()

    def test_incomplete_inspection_is_explained_to_user(self, qapp: QApplication) -> None:
        dialog = self.make_dialog(
            inspector=ActiveInspector(
                problems=("cannot inspect process directory /proc: permission denied",)
            )
        )
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        wait_until(
            qapp,
            lambda: dialog.worker is None and "could not start" in dialog._status_label.text(),
        )
        assert dialog.result is None
        status = dialog._status_label.text().lower()
        assert "inspection was incomplete" in status
        assert "permission denied" in status

    def test_cancel_accepted_keeps_control_available_and_cancels(self, qapp: QApplication) -> None:
        inspector = BlockingInspector()
        dialog = self.make_dialog(inspector=inspector)
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        try:
            wait_until(qapp, lambda: inspector.entered.is_set() and dialog.is_running)
            dialog._cancel_button.click()
            assert "cancellation requested" in dialog._status_label.text().lower()
            assert dialog._cancel_button.isEnabled()
        finally:
            inspector.release.set()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)
        assert dialog.result is not None
        assert dialog.result.status is ExecutionStatus.CANCELLED
        assert "cancelled" in dialog._status_label.text().lower()
        assert not dialog._cancel_button.isEnabled()

    def test_cancel_rejected_after_completion_reports_and_disables(
        self, qapp: QApplication
    ) -> None:
        dialog = self.make_dialog()
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)
        dialog.cancel_simulation()
        assert "could not be requested" in dialog._status_label.text().lower()
        assert not dialog._cancel_button.isEnabled()

    def test_cancel_rejected_while_running_keeps_control_enabled(self, qapp: QApplication) -> None:
        inspector = BlockingInspector()
        dialog = self.make_dialog(inspector=inspector)
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        try:
            wait_until(qapp, lambda: inspector.entered.is_set() and dialog.is_running)
            assert dialog._service is not None
            dialog._service.cancel = lambda: False  # type: ignore[method-assign]
            dialog._cancel_button.click()
            assert "could not be requested" in dialog._status_label.text().lower()
            assert dialog._cancel_button.isEnabled()
        finally:
            inspector.release.set()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)
        assert dialog.result is not None
        assert dialog.result.status is ExecutionStatus.SUCCEEDED

    def test_duplicate_start_is_rejected_while_worker_is_active(self, qapp: QApplication) -> None:
        inspector = BlockingInspector()
        dialog = self.make_dialog(inspector=inspector)
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        try:
            wait_until(qapp, lambda: inspector.entered.is_set() and dialog.is_running)
            first_worker = dialog.worker
            # Even if the confirmation flag were re-enabled programmatically, a
            # second worker must not replace the active one.
            dialog._confirm_checkbox.setChecked(True)
            dialog.start_simulation()
            assert dialog.worker is first_worker
        finally:
            inspector.release.set()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)
        assert dialog.result is not None
        assert dialog.result.status is ExecutionStatus.SUCCEEDED

    def test_stale_worker_finished_signal_does_not_clear_new_worker(
        self, qapp: QApplication
    ) -> None:
        from cachypilot.ui.workers import ExecutionWorker

        dialog = self.make_dialog()
        old_worker = ExecutionWorker(object(), object(), dialog)
        old_worker.finished.connect(dialog._on_worker_finished)
        new_worker = ExecutionWorker(object(), object(), dialog)
        dialog._worker = new_worker

        old_worker.finished.emit()

        assert dialog.worker is new_worker
        dialog._worker = None
        new_worker.deleteLater()

    def test_close_while_running_requests_cancel_and_closes_when_done(
        self, qapp: QApplication
    ) -> None:
        inspector = BlockingInspector()
        dialog = self.make_dialog(inspector=inspector)
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        try:
            wait_until(qapp, lambda: inspector.entered.is_set() and dialog.is_running)
            dialog.close()
            assert dialog._close_when_done is True
            assert "cancellation requested" in dialog._status_label.text().lower()
        finally:
            inspector.release.set()
        wait_until(
            qapp,
            lambda: (
                dialog.result is not None and dialog.worker is None and not dialog._close_when_done
            ),
        )
        assert dialog.result is not None
        assert dialog.result.status is ExecutionStatus.CANCELLED

    def test_flatpak_partial_failure_warning_propagates_to_page_and_review(
        self, qapp: QApplication
    ) -> None:
        warning = "flatpak list --user failed: user installation unavailable"
        result = make_result(warnings={BackendKind.FLATPAK: (warning,)})
        page = PackagesPage(fake_backends(), clock=lambda: NOW)
        page.set_check_result(result)
        assert "Warnings:" in page._updates_errors.text()
        assert warning in page._updates_errors.text()

        dialog = TransactionReviewDialog(
            result,
            [update.key for update in result.updates],
            fake_backends(),
            clock=lambda: NOW,
        )
        assert dialog.validation.is_valid
        assert warning in dialog._warnings.toPlainText()

    def test_flatpak_scopes_remain_independent_through_plan_and_simulation(
        self, qapp: QApplication
    ) -> None:
        updates = [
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
        result = make_result(updates)
        plan = create_plan(result)
        dialog = ExecutionPreviewDialog(
            plan,
            result,
            fake_backends(),
            process_inspector=NullProcessInspector(),
            clock=lambda: NOW,
            delay=0.0,
        )
        dialog._confirm_checkbox.setChecked(True)
        dialog._start_button.click()
        wait_until(qapp, lambda: dialog.result is not None and dialog.worker is None)
        simulated = dialog.result
        assert simulated is not None
        assert simulated.status is ExecutionStatus.SUCCEEDED
        assert [(entry.package_id, entry.installation) for entry in simulated.entries] == [
            ("org.gimp.GIMP", "system"),
            ("org.gimp.GIMP", "user"),
        ]
