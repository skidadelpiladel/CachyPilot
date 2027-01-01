"""Transaction review dialog: explicit confirmation and read-only plan creation."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...backends.base import PackageBackend
from ...core.errors import TransactionError
from ...core.models import BackendKind, Update
from ...execution import ProcessInspector
from ...transactions import (
    DEFAULT_MAX_RESULT_AGE,
    SelectionValidation,
    TransactionPlan,
    create_transaction_plan,
    validate_selection,
)
from ...updates.manager import UpdateCheckResult
from .execution_preview import ExecutionPreviewDialog

REVIEW_COLUMNS = ["Source", "Package", "Installed", "Available", "Remote"]


def _make_review_table(parent: QWidget) -> QTableWidget:
    table = QTableWidget(0, len(REVIEW_COLUMNS), parent)
    table.setHorizontalHeaderLabels(REVIEW_COLUMNS)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(27)
    header = table.horizontalHeader()
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    for column in range(2, len(REVIEW_COLUMNS)):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
    return table


class TransactionReviewDialog(QDialog):
    """Shows selected updates, warnings and creates a non-executed plan.

    Creating a plan is disabled until the user ticks the explicit confirmation
    checkbox. No backend command is ever run from this dialog.
    """

    plan_created = Signal(object)

    def __init__(
        self,
        result: UpdateCheckResult,
        selected: Iterable[tuple[BackendKind, str] | Update],
        backends: Sequence[PackageBackend],
        parent: QWidget | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        max_age: timedelta = DEFAULT_MAX_RESULT_AGE,
        process_inspector: ProcessInspector | None = None,
        simulation_delay: float = 0.01,
    ) -> None:
        super().__init__(parent)
        self._result = result
        self._selected = tuple(selected)
        self._backends = list(backends)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._max_age = max_age
        self._process_inspector = process_inspector
        self._simulation_delay = simulation_delay
        self._validation: SelectionValidation
        self._plan: TransactionPlan | None = None
        self._last_preview_dialog: ExecutionPreviewDialog | None = None

        self.setWindowTitle("Transaction Review")
        self.setModal(True)
        self.resize(900, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel("Transaction review", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        note = QLabel(
            "Review the selected updates. Creating a plan does not change any packages.",
            self,
        )
        note.setObjectName("Hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        self._table = _make_review_table(self)
        layout.addWidget(self._table, 1)

        sources_box = QGroupBox("Package sources", self)
        sources_layout = QVBoxLayout(sources_box)
        self._source_info = QLabel("", sources_box)
        self._source_info.setObjectName("UpdateCountRow")
        self._source_info.setWordWrap(True)
        self._source_info.setTextFormat(Qt.TextFormat.PlainText)
        sources_layout.addWidget(self._source_info)
        layout.addWidget(sources_box)

        self._warnings_box = QGroupBox("Warnings", self)
        warnings_layout = QVBoxLayout(self._warnings_box)
        warnings_layout.setContentsMargins(4, 4, 4, 4)
        self._warnings = QPlainTextEdit(self._warnings_box)
        self._warnings.setObjectName("WarningText")
        self._warnings.setAccessibleName("Transaction warnings")
        self._warnings.setReadOnly(True)
        self._warnings.setTabChangesFocus(True)
        self._warnings.setMinimumHeight(62)
        self._warnings.setMaximumHeight(120)
        warnings_layout.addWidget(self._warnings)
        layout.addWidget(self._warnings_box)

        self._errors_label = QLabel("", self)
        self._errors_label.setObjectName("ErrorText")
        self._errors_label.setWordWrap(True)
        self._errors_label.setVisible(False)
        layout.addWidget(self._errors_label)

        self._plan_label = QLabel("", self)
        self._plan_label.setObjectName("PlanSummary")
        self._plan_label.setWordWrap(True)
        self._plan_label.setVisible(False)
        layout.addWidget(self._plan_label)

        self._confirm_checkbox = QCheckBox(
            "I confirm I want to create this read-only transaction plan. "
            "I understand nothing will be executed.",
            self,
        )
        self._confirm_checkbox.toggled.connect(self._update_buttons)
        layout.addWidget(self._confirm_checkbox)

        buttons = QHBoxLayout()
        self._create_button = QPushButton("Create Transaction Plan", self)
        self._create_button.setObjectName("PrimaryAction")
        self._create_button.setEnabled(False)
        self._create_button.clicked.connect(self._create_plan)
        buttons.addWidget(self._create_button)
        self._preview_button = QPushButton("Preview Simulated Execution\u2026", self)
        self._preview_button.setEnabled(False)
        self._preview_button.setToolTip(
            "Run a dry-run simulation only. No commands are executed and no packages change."
        )
        self._preview_button.clicked.connect(self.open_execution_preview)
        buttons.addWidget(self._preview_button)
        buttons.addStretch(1)
        self._close_button = QPushButton("Close", self)
        self._close_button.clicked.connect(self.reject)
        buttons.addWidget(self._close_button)
        layout.addLayout(buttons)

        self._refresh_validation()

    @property
    def plan(self) -> TransactionPlan | None:
        return self._plan

    @property
    def validation(self) -> SelectionValidation:
        return self._validation

    @property
    def preview_button(self) -> QPushButton:
        return self._preview_button

    def _refresh_validation(self, *, now: datetime | None = None) -> SelectionValidation:
        reference = now if now is not None else self._clock()
        self._validation = validate_selection(
            self._result,
            self._selected,
            backends=self._backends,
            now=reference,
            max_age=self._max_age,
        )
        self._render_entries(self._validation.selected)
        self._render_source_info()
        if self._validation.warnings:
            self._warnings.setPlainText(
                "\n".join(f"\u2022 {warning}" for warning in self._validation.warnings)
            )
            self._warnings_box.setVisible(True)
        else:
            self._warnings.clear()
            self._warnings_box.setVisible(False)
        if self._validation.errors:
            self._errors_label.setText(
                "Cannot create a plan:\n"
                + "\n".join(f"\u2022 {error}" for error in self._validation.errors)
            )
            self._errors_label.setVisible(True)
        else:
            self._errors_label.setText("")
            self._errors_label.setVisible(False)
        self._confirm_checkbox.setEnabled(self._validation.is_valid and self._plan is None)
        self._update_buttons()
        return self._validation

    def _render_entries(self, updates: tuple[Update, ...]) -> None:
        self._table.setRowCount(len(updates))
        for row, update in enumerate(updates):
            self._table.setItem(row, 0, QTableWidgetItem(update.source.value))
            self._table.setItem(row, 1, QTableWidgetItem(update.name))
            self._table.setItem(row, 2, QTableWidgetItem(update.installed_version or "N/A"))
            self._table.setItem(row, 3, QTableWidgetItem(update.available_version or "N/A"))
            remote = update.repository or "N/A"
            if update.installation:
                remote = f"{remote} ({update.installation})"
            self._table.setItem(row, 4, QTableWidgetItem(remote))

    def _render_source_info(self) -> None:
        lines: list[str] = []
        selected_by_source: dict[BackendKind, list[Update]] = {}
        for update in self._validation.selected:
            selected_by_source.setdefault(update.source, []).append(update)
        for kind in BackendKind:
            updates = selected_by_source.get(kind, [])
            if not updates:
                continue
            status = self._result.status_for(kind)
            if kind is BackendKind.PACMAN:
                if self._validation.full_pacman_upgrade:
                    lines.append(
                        f"pacman: {len(updates)} update(s) · full-system upgrade required; "
                        "all available repository updates are included."
                    )
                else:
                    lines.append(f"pacman: {len(updates)} update(s)")
            else:
                details = f"{len(updates)} update(s)"
                if kind is BackendKind.AUR:
                    details += " (AUR helper; builds from source)"
                elif kind is BackendKind.FLATPAK:
                    system_count = sum(1 for item in updates if item.installation == "system")
                    user_count = sum(1 for item in updates if item.installation == "user")
                    scope_parts: list[str] = []
                    if system_count:
                        scope_parts.append(f"system: {system_count}")
                    if user_count:
                        scope_parts.append(f"user: {user_count}")
                    scope_text = f"; {', '.join(scope_parts)}" if scope_parts else ""
                    details += f" (Flatpak app/runtime updates{scope_text})"
                if status is not None and status.ok:
                    details += f" · checked OK ({status.update_count} available)"
                lines.append(f"{kind.value}: {details}")
        if any(update.ignored for update in self._validation.selected):
            ignored_names = ", ".join(
                update.name for update in self._validation.selected if update.ignored
            )
            lines.append(f"Ignored by helper: {ignored_names}")
        self._source_info.setText("\n".join(lines) if lines else "No updates selected.")

    def _update_buttons(self) -> None:
        can_create = (
            self._plan is None and self._validation.is_valid and self._confirm_checkbox.isChecked()
        )
        self._create_button.setEnabled(can_create)

    def _create_plan(self) -> None:
        if self._plan is not None:
            return
        if not self._confirm_checkbox.isChecked():
            return
        reference = self._clock()
        validation = self._refresh_validation(now=reference)
        if not validation.is_valid:
            return
        try:
            plan = create_transaction_plan(
                self._result,
                self._selected,
                confirmed=self._confirm_checkbox.isChecked(),
                backends=self._backends,
                now=reference,
                max_age=self._max_age,
            )
        except TransactionError as exc:
            self._errors_label.setText(f"Cannot create a plan:\n\u2022 {exc}")
            self._errors_label.setVisible(True)
            self._update_buttons()
            return

        self._plan = plan
        self._create_button.setText("Plan Created (not executed)")
        self._create_button.setEnabled(False)
        self._confirm_checkbox.setEnabled(False)
        created_local = plan.created_at.astimezone()
        self._plan_label.setText(
            "Transaction plan created · not executed.\n"
            f"{plan.summary}\n"
            f"Created at {created_local.strftime('%Y-%m-%d %H:%M:%S %Z')}; "
            "no commands were run and no packages were changed."
        )
        self._plan_label.setVisible(True)
        self._preview_button.setEnabled(True)
        self.plan_created.emit(plan)

    def open_execution_preview(self) -> None:
        if self._plan is None:
            return
        dialog = ExecutionPreviewDialog(
            self._plan,
            self._result,
            self._backends,
            parent=self,
            process_inspector=self._process_inspector,
            clock=self._clock,
            delay=self._simulation_delay,
        )
        self._last_preview_dialog = dialog
        dialog.exec()
