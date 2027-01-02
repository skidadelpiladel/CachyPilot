"""Dashboard: host identity, package source availability and update summary."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...backends.base import BackendStatus, PackageBackend
from ...core.models import BackendKind
from ...database.store import CheckHistoryEntry, CheckOutcome
from ...system.info import SystemInfo, detect_system_info
from ...updates import SourceStatus, UpdateCheckResult, analyse_updates
from ..widgets.activity import SOURCE_COLORS, ActivityChart, share_ring, source_shares
from ..widgets.icons import line_icon
from ..widgets.status_card import StatusCard
from ..workers import BackendStatusWorker
from .history import history_outcome


def _label(text: str, role: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(role)
    return label


def _heading(text: str, icon: str, color: str, role: str = "PanelHeading") -> QHBoxLayout:
    row = QHBoxLayout()
    symbol = QLabel()
    symbol.setPixmap(line_icon(icon, color))
    row.addWidget(symbol)
    row.addWidget(_label(text, role), 1)
    return row


class DashboardPage(QWidget):
    """Read-only overview of the system, package sources and available updates."""

    history_requested = Signal(str)
    review_requested = Signal()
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

        self.setObjectName("Dashboard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 8)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        heading.addWidget(_label("CachyPilot", "AppName"))
        heading.addWidget(_label("  /   Dashboard", "Breadcrumb"))
        heading.addStretch()
        self._refresh_button = QPushButton("Refresh system info")
        self._refresh_button.clicked.connect(self.refresh)
        self._check_button = QPushButton("Check for Updates")
        self._check_button.setObjectName("PrimaryAction")
        self._check_button.clicked.connect(self.check_requested.emit)
        heading.addWidget(self._refresh_button)
        heading.addWidget(self._check_button)
        layout.addLayout(heading)
        QWidget.setTabOrder(self._check_button, self._refresh_button)

        self._update_error_label = _label("", "ErrorText")
        self._update_error_label.setWordWrap(True)
        self._update_error_label.hide()
        layout.addWidget(self._update_error_label)

        strip = QHBoxLayout()
        strip.setSpacing(12)
        self._metrics: dict[BackendKind, QLabel] = {}
        self._badges: dict[BackendKind, QLabel] = {}
        for source in (None, *SOURCE_COLORS):
            card = QFrame()
            card.setObjectName("SourceCard" if source else "DashboardUpdates")
            column = QVBoxLayout(card)
            column.setContentsMargins(12, 12, 12, 10)
            title = source.value if source else "total"
            name = {
                "pacman": "Pacman",
                "aur": "AUR",
                "flatpak": "Flatpak",
                "total": "Total updates",
            }[title]
            color = SOURCE_COLORS[source] if source else "#101b36"
            column.addLayout(_heading(name, title, color, "MetricHeading"))
            row = QHBoxLayout()
            metric = _label("N/A", "SourceMetric")
            metric.setAccessibleName(f"{name} count")
            row.addWidget(metric, 1)
            if source:
                self._metrics[source] = metric
                badge = _label("Not checked", "Badge")
                self._badges[source] = badge
                row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
            else:
                self._total = metric
                self._ring = QLabel()
                row.addWidget(self._ring)
            column.addLayout(row)
            strip.addWidget(card, 1)
        layout.addLayout(strip, 2)

        panels = QHBoxLayout()
        panels.setSpacing(12)
        history = QFrame()
        history.setObjectName("Panel")
        activity = QVBoxLayout(history)
        activity.setContentsMargins(14, 14, 14, 12)
        activity.addLayout(_heading("Update activity", "activity", "#92b7ff"))
        self._activity_status = _label("Loading update history…", "Hint")
        self._activity_status.setWordWrap(True)
        activity.addWidget(self._activity_status)
        self._chart = ActivityChart(history)
        self._chart.selected.connect(self.history_requested.emit)
        self._chart.hide()
        activity.addWidget(self._chart, 1)
        self._single = QPushButton("View saved check")
        self._single.hide()
        self._single.clicked.connect(
            lambda: self.history_requested.emit(self._chart.entries[0].run_id)
        )
        activity.addWidget(self._single, 0, Qt.AlignmentFlag.AlignLeft)
        activity.addStretch(0)
        panels.addWidget(history, 5)

        analysis = QFrame()
        analysis.setObjectName("Panel")
        content = QVBoxLayout(analysis)
        content.setContentsMargins(14, 14, 14, 12)
        content.addLayout(_heading("What needs attention", "attention", "#ffc77b"))
        content.setSpacing(5)
        self._recommendation = _label("Start with a check", "MetricHeading")
        content.addWidget(self._recommendation)
        self._intelligence_label = _label(
            "Check for updates to see suggestions based on the packages found.", "Guidance"
        )
        self._intelligence_label.setWordWrap(True)
        content.addWidget(self._intelligence_label, 1, Qt.AlignmentFlag.AlignTop)
        self._review_button = QPushButton("Review packages   →")
        self._review_button.setObjectName("ReviewPackages")
        self._review_button.hide()
        self._review_button.setToolTip("See current package names, sources and versions")
        self._review_button.clicked.connect(self.review_requested.emit)
        content.addWidget(self._review_button, 0, Qt.AlignmentFlag.AlignLeft)
        panels.addWidget(analysis, 3)
        layout.addLayout(panels, 5)

        system = QFrame()
        system.setObjectName("Panel")
        cards = QHBoxLayout(system)
        cards.setContentsMargins(14, 4, 4, 4)
        monitor = QLabel()
        monitor.setPixmap(line_icon("system", size=22))
        cards.addWidget(monitor)
        self._distro_card = StatusCard("System")
        self._kernel_card = StatusCard("Kernel")
        self._host_card = StatusCard("Host")
        self._arch_card = StatusCard("Architecture")
        for field in (self._distro_card, self._kernel_card, self._host_card, self._arch_card):
            cards.addWidget(field, 1)
        layout.addWidget(system, 1)

        footer = QHBoxLayout()
        footer.addWidget(_label("Read-only mode", "Hint"))
        self._last_check_label = _label("Last check: never", "Hint")
        footer.addWidget(self._last_check_label, 1)
        toggle = QPushButton("Check details")
        toggle.setObjectName("DetailsToggle")
        toggle.setCheckable(True)
        footer.addWidget(toggle)
        layout.addLayout(footer)
        details = QFrame()
        details.setObjectName("Panel")
        details.hide()
        toggle.toggled.connect(details.setVisible)
        detail_rows = QVBoxLayout(details)
        self._total_updates_label = _label("Updates not checked yet", "MetricHeading")
        detail_rows.addWidget(self._total_updates_label)
        self._count_labels = {kind: _label("", "UpdateCountRow") for kind in BackendKind}
        self._source_labels = {b.kind: _label("", "SourceRow") for b in self._backends}
        self._history_label = _label("Loading update history…", "Hint")
        for label in (
            *self._count_labels.values(),
            *self._source_labels.values(),
            self._history_label,
        ):
            label.setWordWrap(True)
            detail_rows.addWidget(label)
        layout.addWidget(details)
        self._render_update_counts()
        self.refresh()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        spacious = event.size().width() >= 940
        self.layout().setContentsMargins(*((24, 20, 24, 14) if spacious else (16, 10, 16, 8)))
        self.layout().setSpacing(16 if spacious else 10)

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
                version = f" · {status.version}" if status.version else ""
                detail = f" ({status.detail})" if status.detail else ""
                text = f"{backend.kind.value}: available{version}{detail}"
                check_status = result.status_for(backend.kind) if result else None
                if check_status is not None:
                    if check_status.status is SourceStatus.SUCCESS:
                        text += f" · {check_status.update_count} update(s)"
                    elif check_status.status is SourceStatus.FAILED:
                        text += f" · check failed: {check_status.error}"
                    elif check_status.status is SourceStatus.UNAVAILABLE:
                        text += f" · unavailable: {check_status.reason}"
                    else:
                        text += " · skipped"
            else:
                detail = f" ({status.detail})" if status.detail else ""
                text = f"{backend.kind.value}: not available{detail}"
                check_status = result.status_for(backend.kind) if result else None
                if check_status is not None:
                    if check_status.status is SourceStatus.UNAVAILABLE:
                        text += f" · {check_status.reason}"
                    elif check_status.status is SourceStatus.FAILED:
                        text += f" · {check_status.error}"
            label.setText(text)

    def _render_update_counts(self) -> None:
        result = self._last_result
        counts = source_shares(result)
        self._ring.setVisible(bool(counts))
        if counts:
            self._ring.setPixmap(share_ring(counts))
            shares = ", ".join(f"{k.value} {n / result.total:.1%}" for k, n in counts.items())
            self._ring.setToolTip(f"Share of detected updates: {shares}")
            self._ring.setAccessibleName(self._ring.toolTip())
        known = result and any(status.ok for status in result.statuses)
        self._total.setText(str(result.total) if known else "N/A")
        self._total.setToolTip("Updates detected across responding sources, not installations")
        for kind, label in self._count_labels.items():
            status = result.status_for(kind) if result else None
            metric = self._metrics[kind]
            success = status is not None and status.status is SourceStatus.SUCCESS
            metric.setText(str(status.update_count) if success else "N/A")
            metric.setObjectName(
                "SourceMetric" if success and status.update_count < 1000 else "SmallMetric"
            )
            metric.style().unpolish(metric)
            metric.style().polish(metric)
            partial = getattr(status, "partial", False)
            badge = self._badges[kind]
            if status is None:
                badge.setText("Not checked")
            elif partial:
                badge.setText("Partial")
            elif success:
                badge.setText("● Checked")
            else:
                badge.setText(status.status.value.title())
            badge.setProperty("checkedSource", success and not partial)
            badge.style().unpolish(badge)
            badge.style().polish(badge)
            attention = partial or (
                status is not None
                and status.status in (SourceStatus.FAILED, SourceStatus.UNAVAILABLE)
            )
            if label.property("sourceAttention") != attention:
                label.setProperty("sourceAttention", attention)
                label.style().unpolish(label)
                label.style().polish(label)
            if status is None:
                label.setText(f"{kind.value}: not checked")
            elif status.status is SourceStatus.SUCCESS:
                suffix = " (partial)" if partial else ""
                label.setText(f"{kind.value}: {result.count_for(kind)} update(s){suffix}")
            elif status.status is SourceStatus.UNAVAILABLE:
                label.setText(f"{kind.value}: unavailable · {status.reason}")
            elif status.status is SourceStatus.SKIPPED:
                label.setText(f"{kind.value}: skipped")
            else:
                label.setText(f"{kind.value}: check failed · {status.error}")

            badge.setToolTip(f"<p>{escape(label.text())}</p>")
            badge.setAccessibleDescription(label.text())

    def set_checking(self, checking: bool) -> None:
        self._review_button.setEnabled(not checking)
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
        incomplete = any(not s.ok or getattr(s, "partial", False) for s in result.statuses)
        if result.total == 0 and incomplete:
            self._total_updates_label.setText("No updates found (check incomplete)")
        elif result.total == 0:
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
        self._recommendation.setText(
            "Check incomplete" if incomplete else analysis.recommendation.value.capitalize()
        )
        self._intelligence_label.setText(analysis.explanation)
        self._review_button.setVisible(bool(result.total))

    def set_history(self, entries: tuple[CheckHistoryEntry, ...]) -> None:
        entries = entries[:8]
        self._single.setVisible(len(entries) == 1)
        self._chart.set_entries(entries)
        self._chart.setAccessibleDescription("")
        if not entries:
            self._history_label.setText("No completed checks yet.")
            self._activity_status.setText("No saved checks yet. Run a check to start your history.")
            return
        self._history_label.setText(
            "\n".join(
                f"{entry.started_at} · {history_outcome(entry)}"
                + (
                    f": {entry.total_updates} update(s)"
                    if entry.outcome in (CheckOutcome.SUCCESS, CheckOutcome.PARTIAL)
                    else ""
                )
                for entry in entries
            )
        )

        self._chart.setAccessibleDescription(self._history_label.text())
        self._activity_status.setText(
            "Updates found, not installed   ·   Select a check for details"
            if len(entries) > 1
            else self._history_label.text()
        )

    def set_history_error(self, message: str) -> None:
        self._single.hide()
        self._chart.set_entries(())
        self._chart.setAccessibleDescription("")
        self._activity_status.setText(message)
        self._history_label.setText(message)

    def set_check_error(self, message: str) -> None:
        self._last_result = None
        self._review_button.hide()
        self._update_error_label.setText(message)
        self._update_error_label.setVisible(True)
        self._total_updates_label.setText("Update check failed")
        self._last_check_label.setText("Last check failed")
        self._recommendation.setText("Check failed")
        self._intelligence_label.setText(
            "Update analysis unavailable because the update check failed. "
            "Security advisory data is also unavailable."
        )
        self._render_update_counts()
        self._render_source_labels()
