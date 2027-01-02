"""Read-only browser for recent update checks."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...database.store import CheckHistoryEntry, CheckOutcome
from ...updates.manager import SourceStatus


def history_outcome(entry: CheckHistoryEntry) -> str:
    """Describe the stored record without inferring a process is still running."""
    return "incomplete" if entry.outcome is CheckOutcome.RUNNING else entry.outcome.value


class HistoryPage(QWidget):
    """Show stored checks and the details of the selected check."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._entries: tuple[CheckHistoryEntry, ...] = ()
        self.setObjectName("HistoryPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)

        title = QLabel("Update History", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        self._status = QLabel("Loading update history…", self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._status.setObjectName("Hint")

        self._list = QListWidget(self)
        self._list.setObjectName("HistoryChecks")
        self._list.setAccessibleName("Saved update checks")
        self._list.setAlternatingRowColors(True)
        self._list.currentRowChanged.connect(self._show_check)
        self._list.hide()
        split = QHBoxLayout()
        split.setSpacing(12)
        saved = QFrame(self)
        saved.setObjectName("Panel")
        left = QVBoxLayout(saved)
        left.setContentsMargins(12, 12, 12, 12)
        heading = QLabel("Saved checks", saved)
        heading.setObjectName("PanelHeading")
        left.addWidget(heading)
        left.addWidget(self._status)
        left.addWidget(self._list, 1)
        left.addStretch()
        split.addWidget(saved, 2)

        report = QFrame(self)
        report.setObjectName("Panel")
        right = QVBoxLayout(report)
        right.setContentsMargins(12, 12, 12, 12)
        heading = QLabel("Check report", report)
        heading.setObjectName("PanelHeading")
        right.addWidget(heading)
        split.addWidget(report, 3)
        layout.addLayout(split, 1)

        self._summary = QLabel(self)
        self._summary.setObjectName("HistorySummary")
        self._summary.setWordWrap(True)
        self._summary.setText("Select a saved check to inspect its outcome.")
        right.addWidget(self._summary)

        self._details = QPlainTextEdit(self)
        self._details.setObjectName("HistoryDetails")
        self._details.setAccessibleName("Selected update check details")
        self._details.setReadOnly(True)
        self._details.setTabChangesFocus(True)
        self._details.hide()
        right.addWidget(self._details, 1)
        right.addStretch()

    def set_history(self, entries: tuple[CheckHistoryEntry, ...]) -> None:
        current = self._list.currentRow()
        selected_id = self._entries[current].run_id if current >= 0 else None
        self._list.clear()
        self._entries = entries
        selected_row = 0
        for row, entry in enumerate(entries):
            started = datetime.fromisoformat(entry.started_at).astimezone()
            self._list.addItem(f"{started:%Y-%m-%d %H:%M:%S}\n{history_outcome(entry).title()}")
            if entry.run_id == selected_id:
                selected_row = row

        self._list.setVisible(bool(entries))
        self._details.setVisible(bool(entries))
        self._summary.show()
        self._status.setText(
            f"Saved checks shown: {len(entries)}" if entries else "No saved checks yet."
        )
        if entries:
            self._list.setCurrentRow(selected_row)
        else:
            self._summary.setText("Check for updates on the Dashboard to start your history.")

    def select_check(self, run_id: str) -> None:
        for row, entry in enumerate(self._entries):
            if entry.run_id == run_id:
                self._list.setCurrentRow(row)
                self._list.setFocus()
                return

    def set_history_error(self, message: str) -> None:
        self._status.setText(message)
        if not self._entries:
            self._summary.setText("Check details are unavailable.")

    def _show_check(self, row: int) -> None:
        if row < 0:
            self._summary.clear()
            self._details.clear()
            return
        entry = self._entries[row]
        started = datetime.fromisoformat(entry.started_at).astimezone()
        summary = history_outcome(entry).title()
        if entry.outcome is CheckOutcome.SUCCESS:
            summary = (
                f"Complete · {entry.total_updates} updates"
                if entry.total_updates != 1
                else "Complete · 1 update"
            )
            if row + 1 < len(self._entries):
                previous = self._entries[row + 1]
                if previous.outcome is CheckOutcome.SUCCESS:
                    change = entry.total_updates - previous.total_updates
                    summary += (
                        f"\n{change:+d} vs previous check" if change else "\nSame as previous check"
                    )
        elif entry.outcome is CheckOutcome.PARTIAL:
            summary = f"Partial · {entry.total_updates} observed"
        self._summary.setText(summary)
        lines = [f"Started: {started:%Y-%m-%d %H:%M:%S %Z}", f"Outcome: {history_outcome(entry)}"]
        if entry.outcome is CheckOutcome.RUNNING:
            lines.append("No completed result was saved for this check.")
        if entry.finished_at is not None:
            finished = datetime.fromisoformat(entry.finished_at).astimezone()
            lines.extend(
                (
                    f"Finished: {finished:%Y-%m-%d %H:%M:%S %Z}",
                    "Updates found: "
                    + (
                        str(entry.total_updates)
                        if entry.outcome in (CheckOutcome.SUCCESS, CheckOutcome.PARTIAL)
                        else "N/A"
                    ),
                    f"Recommendation: {entry.recommendation}",
                    f"Advisory coverage: {entry.advisory_coverage}",
                )
            )
        if entry.sources:
            lines.extend(("", "Sources"))
            for source in entry.sources:
                detail = source.error or source.reason
                if source.status is SourceStatus.SUCCESS:
                    detail = f"{source.update_count} update(s)"
                label = f"{source.source}: {source.status.value}"
                lines.append(f"{label} · {detail}" if detail else label)
        if entry.warnings:
            lines.extend(("", "Warnings"))
            lines.extend(f"{warning.source}: {warning.message}" for warning in entry.warnings)
        lines.extend(
            ("", "Checks detect updates only. Package names and versions are not saved in History.")
        )
        self._details.setPlainText("\n".join(lines))
