"""Packages page: available updates and installed packages (read-only)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...backends.base import PackageBackend
from ...core.models import BackendKind, Update
from ...transactions import TransactionPlan
from ...updates.manager import SourceStatus, UpdateCheckResult
from ..dialogs.transaction_review import TransactionReviewDialog
from ..workers import InstalledPackagesWorker

UPDATES_COLUMNS = ["Source", "Package", "Installed", "Available", "Remote"]


def _make_table(parent: QWidget, headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers), parent)
    table.setHorizontalHeaderLabels(headers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(34)
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    for column in range(2, len(headers)):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
    return table


class PackagesPage(QWidget):
    """Lists available updates and installed packages.

    Users can select available updates and open a read-only transaction review
    dialog. Creating a plan never executes package operations.
    """

    check_requested = Signal()
    plan_created = Signal(object)
    refresh_finished = Signal()
    source_filter_changed = Signal(str)

    def __init__(
        self,
        backends: Sequence[PackageBackend],
        parent=None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(parent)
        self._backends = list(backends)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._result: UpdateCheckResult | None = None
        self._checking = False
        self._selected_keys: set[tuple[BackendKind, str, str]] = set()
        self._visible_updates: list[Update] = []
        self._updating_items = False
        self._last_review_dialog: TransactionReviewDialog | None = None
        self._last_plan: TransactionPlan | None = None
        self._installed_worker: InstalledPackagesWorker | None = None

        self.setObjectName("PackagesPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)

        title = QLabel("Packages", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        note = QLabel("Review detected updates or browse installed packages.", self)
        note.setObjectName("Hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        self._tabs = QTabWidget(self)
        self._tabs.setObjectName("PackageTabs")
        self._tabs.setAccessibleName("Package views")
        self._tabs.addTab(self._build_updates_tab(), "Available Updates")
        self._tabs.addTab(self._build_installed_tab(), "Installed Packages")
        layout.addWidget(self._tabs, 1)

    # ------------------------------------------------------------------ updates

    def show_updates(self) -> None:
        self._tabs.setCurrentIndex(0)
        self._updates_table.setFocus()

    def _build_updates_tab(self) -> QWidget:
        tab = QWidget(self)
        tab.setObjectName("PackageView")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)

        toolbar = QFrame(tab)
        toolbar.setObjectName("Panel")
        controls = QHBoxLayout(toolbar)
        controls.setContentsMargins(12, 8, 12, 8)
        source_label = QLabel("&Source", toolbar)
        controls.addWidget(source_label)
        self._filter_combo = QComboBox(tab)
        source_label.setBuddy(self._filter_combo)
        self._filter_combo.setAccessibleName("Update source")
        self._filter_combo.addItem("All sources", None)
        for kind in BackendKind:
            self._filter_combo.addItem(kind.value.capitalize(), kind.value)
        self._filter_combo.currentIndexChanged.connect(self._render_updates)
        self._filter_combo.currentIndexChanged.connect(self._save_source_filter)
        controls.addWidget(self._filter_combo)

        self._updates_check_button = QPushButton("Check for Updates", tab)
        self._updates_check_button.setObjectName("PrimaryAction")
        self._updates_check_button.clicked.connect(self.check_requested.emit)
        controls.addStretch(1)
        controls.addWidget(self._updates_check_button)
        layout.addWidget(toolbar)

        selection_bar = QFrame(tab)
        selection_bar.setObjectName("Panel")
        selection_controls = QHBoxLayout(selection_bar)
        selection_controls.setContentsMargins(12, 8, 12, 8)
        self._select_all_button = QPushButton("Select all shown", tab)
        self._select_all_button.clicked.connect(self._select_all_updates)
        selection_controls.addWidget(self._select_all_button)
        self._clear_selection_button = QPushButton("Clear selection", tab)
        self._clear_selection_button.clicked.connect(self._clear_selection)
        selection_controls.addWidget(self._clear_selection_button)
        self._selected_label = QLabel("0 selected", tab)
        self._selected_label.setObjectName("Hint")
        selection_controls.addWidget(self._selected_label)
        selection_controls.addStretch(1)
        self._review_button = QPushButton("Review Selected\u2026", tab)
        self._review_button.setObjectName("ReviewSelection")
        self._review_button.setEnabled(False)
        self._review_button.clicked.connect(self.open_review_dialog)
        selection_controls.addWidget(self._review_button)

        pacman_hint = QLabel(
            "Pacman updates are selected together for a full-system upgrade.",
            tab,
        )
        pacman_hint.setObjectName("Hint")
        pacman_hint.setWordWrap(True)

        self._updates_status = QLabel("No update check has been run yet.", tab)
        self._updates_status.setObjectName("PanelHeading")
        self._updates_status.setWordWrap(True)
        layout.addWidget(self._updates_status)

        self._updates_errors = QLabel("", tab)
        self._updates_errors.setObjectName("ErrorText")
        self._updates_errors.setTextFormat(Qt.TextFormat.PlainText)
        self._updates_errors.setWordWrap(True)
        self._updates_errors.setVisible(False)
        layout.addWidget(self._updates_errors)

        self._updates_table = _make_table(tab, UPDATES_COLUMNS)
        self._updates_table.setAccessibleName("Available package updates")
        self._updates_table.setTabKeyNavigation(False)
        self._updates_table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._updates_table, 1)
        layout.addWidget(selection_bar)
        layout.addWidget(pacman_hint)
        QWidget.setTabOrder(self._updates_check_button, self._updates_table)
        QWidget.setTabOrder(self._updates_table, self._select_all_button)
        self._update_selection_controls()
        return tab

    def _save_source_filter(self, _index: int) -> None:
        self.source_filter_changed.emit(self._filter_combo.currentData() or "")

    def set_source_filter(self, source: str) -> None:
        index = self._filter_combo.findData(source or None)
        self._filter_combo.setCurrentIndex(max(0, index))

    def set_checking(self, checking: bool) -> None:
        self._checking = checking
        self._updates_check_button.setEnabled(not checking)
        if checking:
            self._updates_check_button.setText("Checking\u2026")
            self._updates_status.setText("Checking for updates\u2026")
            self._updates_errors.setVisible(False)
        else:
            self._updates_check_button.setText("Check for Updates")
            if self._result is None:
                self._updates_status.setText("No update check has been run yet.")
            else:
                self._render_updates()
        self._update_selection_controls()

    def set_check_result(self, result: UpdateCheckResult) -> None:
        self._result = result
        self._selected_keys.clear()
        failures = [
            f"{status.kind.value}: {status.error}"
            for status in result.statuses
            if status.status is SourceStatus.FAILED and status.error
        ]
        unavailable = [
            f"{status.kind.value}: unavailable ({status.reason})"
            for status in result.statuses
            if status.status is SourceStatus.UNAVAILABLE
        ]
        warnings = [
            f"{status.kind.value}: {warning}"
            for status in result.statuses
            for warning in status.warnings
        ]
        lines: list[str] = []
        if failures:
            lines.append("Some sources failed:\n" + "\n".join(failures))
        if unavailable:
            lines.append("Some sources are unavailable:\n" + "\n".join(unavailable))
        if warnings:
            lines.append("Warnings:\n" + "\n".join(warnings))
        if lines:
            self._updates_errors.setText("\n".join(lines))
            self._updates_errors.setVisible(True)
        else:
            self._updates_errors.setText("")
            self._updates_errors.setVisible(False)
        self._render_updates()

    def set_check_error(self, message: str) -> None:
        self._result = None
        self._selected_keys.clear()
        self._visible_updates = []
        self._updates_table.setRowCount(0)
        self._updates_status.setText("Update check failed.")
        self._updates_errors.setText(message)
        self._updates_errors.setVisible(True)
        self._update_selection_controls()

    def _render_updates(self) -> None:
        result = self._result
        if result is None:
            self._visible_updates = []
            self._updates_table.setRowCount(0)
            self._update_selection_controls()
            return
        selected = self._filter_combo.currentData()
        updates = [
            update
            for update in result.updates
            if selected is None or update.source.value == selected
        ]
        self._visible_updates = list(updates)

        self._updating_items = True
        try:
            self._updates_table.setRowCount(len(updates))
            for row, update in enumerate(updates):
                self._updates_table.setItem(row, 0, QTableWidgetItem(update.source.value))
                package_item = QTableWidgetItem(update.name)
                package_item.setFlags(package_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                package_item.setCheckState(
                    Qt.CheckState.Checked
                    if update.key in self._selected_keys
                    else Qt.CheckState.Unchecked
                )
                self._updates_table.setItem(row, 1, package_item)
                self._updates_table.setItem(
                    row, 2, QTableWidgetItem(update.installed_version or "N/A")
                )
                self._updates_table.setItem(
                    row, 3, QTableWidgetItem(update.available_version or "N/A")
                )
                remote = update.repository or "N/A"
                if update.installation:
                    remote = f"{remote} ({update.installation})"
                self._updates_table.setItem(row, 4, QTableWidgetItem(remote))
        finally:
            self._updating_items = False

        if result.total == 0:
            self._updates_status.setText("All packages are up to date · no updates available.")
        elif not updates:
            self._updates_status.setText(
                "No updates from the selected source "
                f"({result.total} update(s) available in total)."
            )
        elif len(updates) == result.total:
            self._updates_status.setText(f"{result.total} update(s) available.")
        else:
            self._updates_status.setText(f"Showing {len(updates)} of {result.total} update(s).")
        self._update_selection_controls()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_items or item.column() != 1:
            return
        row = item.row()
        if row < 0 or row >= len(self._visible_updates):
            return
        update = self._visible_updates[row]
        checked = item.checkState() == Qt.CheckState.Checked
        if update.source is BackendKind.PACMAN and self._result is not None:
            # Pacman updates are atomic: never allow a partial repository selection.
            for candidate in self._result.updates:
                if candidate.source is not BackendKind.PACMAN:
                    continue
                if checked:
                    self._selected_keys.add(candidate.key)
                else:
                    self._selected_keys.discard(candidate.key)
        elif checked:
            self._selected_keys.add(update.key)
        else:
            self._selected_keys.discard(update.key)
        self._sync_checkboxes()
        self._update_selection_controls()

    def _sync_checkboxes(self) -> None:
        self._updating_items = True
        try:
            for row, update in enumerate(self._visible_updates):
                item = self._updates_table.item(row, 1)
                if item is None:
                    continue
                desired = (
                    Qt.CheckState.Checked
                    if update.key in self._selected_keys
                    else Qt.CheckState.Unchecked
                )
                if item.checkState() != desired:
                    item.setCheckState(desired)
        finally:
            self._updating_items = False

    def _select_all_updates(self) -> None:
        if self._result is None or self._checking:
            return
        self._selected_keys.update(update.key for update in self._visible_updates)
        self._sync_checkboxes()
        self._update_selection_controls()

    def _clear_selection(self) -> None:
        self._selected_keys.clear()
        self._sync_checkboxes()
        self._update_selection_controls()

    def _update_selection_controls(self) -> None:
        count = len(self._selected_keys)
        self._selected_label.setText(f"{count} selected")
        has_result = self._result is not None
        self._review_button.setEnabled(has_result and count > 0 and not self._checking)
        self._select_all_button.setEnabled(bool(self._visible_updates) and not self._checking)
        self._clear_selection_button.setEnabled(count > 0 and not self._checking)

    def _create_review_dialog(self) -> TransactionReviewDialog:
        if self._result is None:
            raise RuntimeError("no update result available")
        return TransactionReviewDialog(
            self._result,
            tuple(self._selected_keys),
            self._backends,
            parent=self,
            clock=self._clock,
        )

    def open_review_dialog(self) -> None:
        if self._result is None or not self._selected_keys:
            return
        dialog = self._create_review_dialog()
        dialog.plan_created.connect(self._on_plan_created)
        self._last_review_dialog = dialog
        dialog.exec()

    def _on_plan_created(self, plan: TransactionPlan) -> None:
        self._last_plan = plan
        self.plan_created.emit(plan)

    # ---------------------------------------------------------------- installed

    def _build_installed_tab(self) -> QWidget:
        tab = QWidget(self)
        tab.setObjectName("PackageView")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)

        inventory = QFrame(tab)
        inventory.setObjectName("Panel")
        controls = QHBoxLayout(inventory)
        controls.setContentsMargins(12, 10, 12, 10)
        description = QVBoxLayout()
        title = QLabel("Package inventory", inventory)
        title.setObjectName("PanelHeading")
        description.addWidget(title)
        self._summary = QLabel("Load the inventory from your configured sources.", inventory)
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setObjectName("Hint")
        self._summary.setWordWrap(True)
        description.addWidget(self._summary)
        controls.addLayout(description, 1)
        self._refresh_button = QPushButton("Load installed packages", inventory)
        self._refresh_button.setObjectName("PrimaryAction")
        self._refresh_button.clicked.connect(self.refresh)
        controls.addWidget(self._refresh_button)
        layout.addWidget(inventory)

        self._table = _make_table(tab, ["Source", "Package", "Version"])
        self._table.setAccessibleName("Installed package inventory")
        layout.addWidget(self._table, 1)
        return tab

    @property
    def is_refreshing(self) -> bool:
        return self._installed_worker is not None

    def refresh(self) -> None:
        """Query every available backend in the background (read-only only)."""
        if self._installed_worker is not None:
            return
        self._refresh_button.setEnabled(False)
        self._summary.setText("Loading installed packages\u2026")
        worker = InstalledPackagesWorker(self._backends, self)
        worker.result_ready.connect(self._on_installed_ready)
        worker.failed.connect(self._on_installed_failed)
        worker.finished.connect(self._on_installed_worker_finished)
        self._installed_worker = worker
        worker.start()

    def _on_installed_ready(self, payload: object) -> None:
        if not isinstance(payload, tuple) or len(payload) != 2:
            return
        packages, problems = payload
        self._table.setRowCount(len(packages))
        for row, package in enumerate(packages):
            self._table.setItem(row, 0, QTableWidgetItem(package.backend.value))
            self._table.setItem(row, 1, QTableWidgetItem(package.name))
            self._table.setItem(row, 2, QTableWidgetItem(package.version))

        summary = f"{len(packages)} package(s) from {len(self._backends)} backend(s)"
        if problems:
            summary += " · " + "; ".join(problems)
        self._summary.setText(summary)

    def _on_installed_failed(self, message: str) -> None:
        self._summary.setText(message)

    def _on_installed_worker_finished(self) -> None:
        worker = self.sender()
        if not isinstance(worker, InstalledPackagesWorker):
            return
        if worker is self._installed_worker:
            self._installed_worker = None
            self._refresh_button.setEnabled(True)
            self.refresh_finished.emit()
        worker.deleteLater()
