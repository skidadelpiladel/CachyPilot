"""Read-only browser for recent update checks."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QListWidget, QPlainTextEdit, QVBoxLayout, QWidget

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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)

        title = QLabel("Update History", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        self._status = QLabel("Loading update history…", self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        self._list = QListWidget(self)
        self._list.setObjectName("HistoryChecks")
        self._list.setAccessibleName("Saved update checks")
        self._list.setAlternatingRowColors(True)
        self._list.currentRowChanged.connect(self._show_check)
        self._list.hide()
        layout.addWidget(self._list, 2)

        self._details = QPlainTextEdit(self)
        self._details.setObjectName("HistoryDetails")
        self._details.setAccessibleName("Selected update check details")
        self._details.setReadOnly(True)
        self._details.setTabChangesFocus(True)
        self._details.hide()
        layout.addWidget(self._details, 3)

    def set_history(self, entries: tuple[CheckHistoryEntry, ...]) -> None:
        current = self._list.currentRow()
        selected_id = self._entries[current].run_id if current >= 0 else None
        self._list.clear()
        self._entries = entries
        selected_row = 0
        for row, entry in enumerate(entries):
            started = datetime.fromisoformat(entry.started_at).astimezone()
            self._list.addItem(f"{started:%Y-%m-%d %H:%M:%S}  ·  {history_outcome(entry).title()}")
            if entry.run_id == selected_id:
                selected_row = row

        self._list.setVisible(bool(entries))
        self._details.setVisible(bool(entries))
        self._status.setText(
            f"Saved checks shown: {len(entries)}" if entries else "No saved checks yet."
        )
        if entries:
            rows = min(len(entries), 5)
            self._list.setMaximumHeight(
                rows * self._list.sizeHintForRow(0) + 2 * self._list.frameWidth()
            )
            self._list.setCurrentRow(selected_row)

    def set_history_error(self, message: str) -> None:
        self._status.setText(message)

    def _show_check(self, row: int) -> None:
        if row < 0:
            self._details.clear()
            return
        entry = self._entries[row]
        started = datetime.fromisoformat(entry.started_at).astimezone()
        lines = [f"Started: {started:%Y-%m-%d %H:%M:%S %Z}", f"Outcome: {history_outcome(entry)}"]
        if entry.outcome is CheckOutcome.RUNNING:
            lines.append("No completed result was saved for this check.")
        if entry.finished_at is not None:
            finished = datetime.fromisoformat(entry.finished_at).astimezone()
            lines.extend(
                (
                    f"Finished: {finished:%Y-%m-%d %H:%M:%S %Z}",
                    f"Updates found: {entry.total_updates}",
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
        self._details.setPlainText("\n".join(lines))
