"""Dashboard: host identity, package source availability and update summary."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...backends.base import BackendStatus, PackageBackend
from ...core.models import BackendKind
from ...database.store import CheckHistoryEntry
from ...system.info import SystemInfo, detect_system_info
from ...updates import SourceStatus, UpdateCheckResult, analyse_updates
from ..widgets.status_card import StatusCard
from ..workers import BackendStatusWorker
from .history import history_outcome


class DashboardPage(QWidget):
    """Read-only overview of the system, package sources and available updates."""

    check_requested = Signal()
    refresh_finished = Signal()

    def __init__(
        self,
        backends: Sequence[PackageBackend],
        *,
        system_info: SystemInfo | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._backends = list(backends)
        self._system_info = system_info
        self._last_result: UpdateCheckResult | None = None
        self._backend_statuses: dict[BackendKind, BackendStatus] = {}
        self._status_worker: BackendStatusWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(18)

        title = QLabel("Dashboard", self)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        actions = QHBoxLayout()
        self._check_button = QPushButton("Check for Updates", self)
        self._check_button.setObjectName("PrimaryAction")
        self._check_button.clicked.connect(self.check_requested.emit)
        actions.addWidget(self._check_button)
        self._refresh_button = QPushButton("Refresh system info", self)
        self._refresh_button.clicked.connect(self.refresh)
        actions.addWidget(self._refresh_button)
        actions.addStretch(1)

        cards = QGridLayout()
        cards.setSpacing(12)
        self._distro_card = StatusCard("Distribution", parent=self)
        self._kernel_card = StatusCard("Kernel", parent=self)
        self._host_card = StatusCard("Hostname", parent=self)
        self._arch_card = StatusCard("Architecture", parent=self)
        cards.addWidget(self._distro_card, 0, 0)
        cards.addWidget(self._kernel_card, 0, 1)
        cards.addWidget(self._host_card, 1, 0)
        cards.addWidget(self._arch_card, 1, 1)

        updates = QGroupBox("Update overview", self)
        updates.setObjectName("DashboardUpdates")
        updates_layout = QVBoxLayout(updates)
        updates_layout.setSpacing(8)

        self._total_updates_label = QLabel("Updates not checked yet", updates)
        self._total_updates_label.setObjectName("UpdateSummary")
        self._total_updates_label.setWordWrap(True)
        updates_layout.addWidget(self._total_updates_label)
        updates_layout.addLayout(actions)

        self._count_labels: dict[BackendKind, QLabel] = {}
        for kind in BackendKind:
            label = QLabel(self)
            label.setObjectName("UpdateCountRow")
            label.setWordWrap(True)
            self._count_labels[kind] = label
            updates_layout.addWidget(label)
        self._render_update_counts()

        self._last_check_label = QLabel("Last check: never", updates)
        self._last_check_label.setObjectName("Hint")
        self._last_check_label.setWordWrap(True)
        updates_layout.addWidget(self._last_check_label)

        self._intelligence_label = QLabel("Update analysis appears after a check.", updates)
        self._intelligence_label.setObjectName("Hint")
        self._intelligence_label.setWordWrap(True)
        updates_layout.addWidget(self._intelligence_label)

        self._update_error_label = QLabel("", updates)
        self._update_error_label.setObjectName("ErrorText")
        self._update_error_label.setWordWrap(True)
        self._update_error_label.setVisible(False)
        updates_layout.addWidget(self._update_error_label)
        layout.addWidget(updates)

        history = QGroupBox("Recent update checks", self)
        history_layout = QVBoxLayout(history)
        self._history_label = QLabel("Loading update history…", history)
        self._history_label.setObjectName("Hint")
        self._history_label.setWordWrap(True)
        history_layout.addWidget(self._history_label)
        layout.addWidget(history)

        sources = QGroupBox("Package sources", self)
        sources_layout = QVBoxLayout(sources)
        sources_layout.setSpacing(6)
        self._source_labels: dict[BackendKind, QLabel] = {}
        for backend in self._backends:
            label = QLabel(self)
            label.setObjectName("SourceRow")
            label.setWordWrap(True)
            self._source_labels[backend.kind] = label
            sources_layout.addWidget(label)
        layout.addWidget(sources)
        layout.addLayout(cards)
        layout.addStretch(1)

        self.refresh()

    @property
    def is_refreshing_status(self) -> bool:
        return self._status_worker is not None

    def refresh(self) -> None:
        self._system_info = detect_system_info()
        info = self._system_info
        self._distro_card.set_value(info.distro_label)
        self._kernel_card.set_value(info.kernel)
        self._host_card.set_value(info.hostname)
        self._arch_card.set_value(info.architecture)
        self._render_source_labels()
        if not self._backends:
            return
        if self._status_worker is not None:
            return
        self._refresh_button.setEnabled(False)
        worker = BackendStatusWorker(self._backends, self)
        worker.result_ready.connect(self._on_statuses_ready)
        worker.finished.connect(self._on_status_worker_finished)
        self._status_worker = worker
        worker.start()

    def _on_statuses_ready(self, statuses: object) -> None:
        if not isinstance(statuses, tuple):
            return
        self._backend_statuses = {
            status.kind: status for status in statuses if isinstance(status, BackendStatus)
        }
        self._render_source_labels()

    def _on_status_worker_finished(self) -> None:
        worker = self.sender()
        if not isinstance(worker, BackendStatusWorker):
            return
        if worker is self._status_worker:
            self._status_worker = None
            self._refresh_button.setEnabled(True)
            self.refresh_finished.emit()
        worker.deleteLater()

    def _render_source_labels(self) -> None:
        result = self._last_result
        for backend in self._backends:
            label = self._source_labels.get(backend.kind)
            if label is None:
                continue
            status = self._backend_statuses.get(backend.kind)
            if status is None:
                label.setText(f"{backend.kind.value}: checking status\u2026")
                continue
            if status.available:
                version = f" \u2014 {status.version}" if status.version else ""
                detail = f" ({status.detail})" if status.detail else ""
                text = f"{backend.kind.value}: available{version}{detail}"
                check_status = result.status_for(backend.kind) if result else None
                if check_status is not None:
                    if check_status.status is SourceStatus.SUCCESS:
                        text += f" \u2014 {check_status.update_count} update(s)"
                    elif check_status.status is SourceStatus.FAILED:
                        text += f" \u2014 check failed: {check_status.error}"
                    elif check_status.status is SourceStatus.UNAVAILABLE:
                        text += f" \u2014 unavailable: {check_status.reason}"
                    else:
                        text += " \u2014 skipped"
            else:
                detail = f" ({status.detail})" if status.detail else ""
                text = f"{backend.kind.value}: not available{detail}"
                check_status = result.status_for(backend.kind) if result else None
                if check_status is not None:
                    if check_status.status is SourceStatus.UNAVAILABLE:
                        text += f" \u2014 {check_status.reason}"
                    elif check_status.status is SourceStatus.FAILED:
                        text += f" \u2014 {check_status.error}"
            label.setText(text)

    def _render_update_counts(self) -> None:
        result = self._last_result
        for kind, label in self._count_labels.items():
            status = result.status_for(kind) if result else None
            attention = status is not None and status.status in (
                SourceStatus.FAILED,
                SourceStatus.UNAVAILABLE,
            )
            if label.property("sourceAttention") != attention:
                label.setProperty("sourceAttention", attention)
                label.style().unpolish(label)
                label.style().polish(label)
            if status is None:
                label.setText(f"{kind.value}: not checked")
            elif status.status is SourceStatus.SUCCESS:
                label.setText(f"{kind.value}: {result.count_for(kind)} update(s)")
            elif status.status is SourceStatus.UNAVAILABLE:
                label.setText(f"{kind.value}: unavailable \u2014 {status.reason}")
            elif status.status is SourceStatus.SKIPPED:
                label.setText(f"{kind.value}: skipped")
            else:
                label.setText(f"{kind.value}: check failed \u2014 {status.error}")

    def set_checking(self, checking: bool) -> None:
        self._check_button.setEnabled(not checking)
        if checking:
            self._check_button.setText("Checking\u2026")
            self._total_updates_label.setText("Checking for updates\u2026")
            self._update_error_label.setVisible(False)
        else:
            self._check_button.setText("Check for Updates")
            if self._last_result is None:
                self._total_updates_label.setText("Updates not checked yet")

    def set_check_result(self, result: UpdateCheckResult) -> None:
        self._last_result = result
        self._update_error_label.setVisible(False)
        if result.total == 0:
            self._total_updates_label.setText("No updates available")
        else:
            self._total_updates_label.setText(f"{result.total} update(s) available")
        self._render_update_counts()
        self._render_source_labels()
        finished_local = result.finished_at.astimezone()
        self._last_check_label.setText(
            f"Last check: {finished_local.strftime('%Y-%m-%d %H:%M:%S %Z')} "
            f"({result.duration_seconds:.1f} s)"
        )
        analysis = analyse_updates(result)
        self._intelligence_label.setText(
            f"Recommendation: {analysis.recommendation.value.capitalize()}. {analysis.explanation}"
        )

    def set_history(self, entries: tuple[CheckHistoryEntry, ...]) -> None:
        if not entries:
            self._history_label.setText("No completed checks yet.")
            return
        self._history_label.setText(
            "\n".join(
                f"{entry.started_at} — {history_outcome(entry)}"
                + (f": {entry.total_updates} update(s)" if entry.finished_at is not None else "")
                for entry in entries
            )
        )

    def set_history_error(self, message: str) -> None:
        self._history_label.setText(message)

    def set_check_error(self, message: str) -> None:
        self._last_result = None
        self._update_error_label.setText(message)
        self._update_error_label.setVisible(True)
        self._total_updates_label.setText("Update check failed")
        self._last_check_label.setText("Last check failed")
        self._intelligence_label.setText(
            "Update analysis unavailable because the update check failed. "
            "Security advisory data is also unavailable."
        )
        self._render_update_counts()
        self._render_source_labels()
