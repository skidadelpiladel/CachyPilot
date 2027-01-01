"""Main window: sidebar navigation, stacked pages and background update checks."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..backends import PackageBackend, discover_backends
from ..config import APP_NAME
from ..database.store import CheckHistoryEntry
from ..updates.manager import SourceStatus, UpdateCheckResult, UpdateManager
from .pages.dashboard import DashboardPage
from .pages.history import HistoryPage
from .pages.packages import PackagesPage
from .widgets.icons import line_icon
from .workers import CheckHistoryWorker, DatabaseMetaWorker, UpdateCheckWorker

SIDEBAR_WIDTH = 64


class MainWindow(QMainWindow):
    """Application shell. All pages are read-only in this milestone."""

    def __init__(
        self,
        backends: Sequence[PackageBackend] | None = None,
        update_manager: UpdateManager | None = None,
        parent=None,
        database=None,
    ) -> None:
        super().__init__(parent)
        self._backends = list(backends) if backends is not None else discover_backends()
        self._update_manager = (
            update_manager if update_manager is not None else UpdateManager(self._backends)
        )
        self._update_worker: UpdateCheckWorker | None = None
        self._history_worker: CheckHistoryWorker | None = None
        self._meta_worker: DatabaseMetaWorker | None = None
        self._pending_source_filter: str | None = None
        self._database = database
        self._history_ready = database is None
        self._database_ready = database is None
        self._check_after_history = False
        self._check_in_progress = False
        self._close_when_done = False

        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1120, 720)

        central = QWidget(self)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_sidebar())

        self._stack = QStackedWidget(central)
        dashboard_scroll = QScrollArea(self._stack)
        dashboard_scroll.setFrameShape(QFrame.Shape.NoFrame)
        dashboard_scroll.setWidgetResizable(True)
        self._dashboard = DashboardPage(self._backends)
        dashboard_scroll.setWidget(self._dashboard)
        self._packages = PackagesPage(self._backends, parent=self._stack)
        self._history = HistoryPage(self._stack)
        self._stack.addWidget(dashboard_scroll)
        self._stack.addWidget(self._packages)
        self._stack.addWidget(self._history)
        layout.addWidget(self._stack, 1)

        self.setCentralWidget(central)
        self._navigation.currentRowChanged.connect(self._stack.setCurrentIndex)
        self._navigation.setCurrentRow(0)
        self._dashboard.check_requested.connect(self.request_update_check)
        self._dashboard.review_requested.connect(self._review_packages)
        self._dashboard.history_requested.connect(self._inspect_check)
        self._packages.check_requested.connect(self.request_update_check)
        self._packages.source_filter_changed.connect(self._save_source_filter)
        self._packages.refresh_finished.connect(self._maybe_finish_close)
        self._dashboard.refresh_finished.connect(self._maybe_finish_close)
        self.statusBar().showMessage("Read-only mode · package changes are not implemented yet.")
        if database is not None:
            self._history_worker = CheckHistoryWorker(database, self)
            self._history_worker.result_ready.connect(self._on_history_loaded)
            self._history_worker.failed.connect(self._on_history_load_failed)
            self._history_worker.finished.connect(self._on_history_worker_finished)
            self._history_worker.start()
        else:
            self._history.set_history_error("Update history is unavailable.")
            self._dashboard.set_history_error("Update history is unavailable.")

    def _review_packages(self) -> None:
        self._navigation.setCurrentRow(1)
        self._packages.show_updates()

    def _inspect_check(self, run_id: str) -> None:
        self._navigation.setCurrentRow(2)
        self._history.select_check(run_id)

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget(self)
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(SIDEBAR_WIDTH)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(8, 18, 8, 14)
        layout.setSpacing(20)
        name = QLabel(sidebar)
        name.setPixmap(line_icon("logo", size=30))
        name.setAccessibleName(APP_NAME)
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._navigation = QListWidget(sidebar)
        self._navigation.setObjectName("Navigation")
        self._navigation.setFrameShape(QListWidget.Shape.NoFrame)
        self._navigation.setIconSize(QSize(20, 20))
        self._navigation.setAccessibleName("Main navigation")
        for label in ("Dashboard", "Packages", "History"):
            item = QListWidgetItem(QIcon(line_icon(label, size=20)), "")
            item.setData(Qt.ItemDataRole.AccessibleTextRole, label)
            item.setToolTip(label)
            item.setSizeHint(QSize(0, 44))
            self._navigation.addItem(item)

        version = QLabel(f"v{__version__}", sidebar)
        version.setObjectName("Hint")

        layout.addWidget(name)
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._navigation, 1)
        layout.addWidget(version)
        return sidebar

    # ------------------------------------------------------------- update checks

    def request_update_check(self) -> None:
        """Start one background update check. Ignored while a check is running."""
        if not self._history_ready:
            self._check_after_history = True
            self.statusBar().showMessage("Update check will start after history loads…")
            return
        worker_busy = self._update_worker is not None
        if self._check_in_progress or worker_busy or self._update_manager.is_checking:
            self.statusBar().showMessage("An update check is already running.", 4000)
            return

        self._check_in_progress = True
        self._dashboard.set_checking(True)
        self._packages.set_checking(True)
        self.statusBar().showMessage("Checking for updates\u2026")

        worker = UpdateCheckWorker(
            self._update_manager,
            self._database if self._database_ready else None,
            self,
        )
        worker.result_ready.connect(self._on_update_check_finished)
        worker.failed.connect(self._on_update_check_failed)
        worker.history_ready.connect(self._show_history)
        worker.history_failed.connect(self._on_history_failure)
        worker.finished.connect(self._on_update_worker_finished)
        self._update_worker = worker
        worker.start()

    def _on_history_loaded(self, payload: object) -> None:
        if not isinstance(payload, tuple) or len(payload) != 2:
            self._on_history_load_failed("Update history is unavailable.")
            return
        entries, source_filter = payload
        self._show_history(entries)
        if isinstance(source_filter, str):
            self._packages.set_source_filter(source_filter)
        self._history_ready = True
        self._database_ready = True

    def _show_history(self, entries: object) -> None:
        if not isinstance(entries, tuple) or not all(
            isinstance(entry, CheckHistoryEntry) for entry in entries
        ):
            self._on_history_failure("Update history is unavailable.")
            return
        self._dashboard.set_history(entries)
        self._history.set_history(entries)

    def _on_history_load_failed(self, message: str) -> None:
        self._dashboard.set_history_error(message)
        self._history.set_history_error(message)
        self._history_ready = True
        self._database_ready = False
        self.statusBar().showMessage(message)

    def _on_history_failure(self, message: str) -> None:
        self._dashboard.set_history_error(message)
        self._history.set_history_error(message)
        self.statusBar().showMessage(message, 6000)

    def _on_history_worker_finished(self) -> None:
        worker = self.sender()
        if worker is self._history_worker:
            self._history_worker = None
        if isinstance(worker, CheckHistoryWorker):
            worker.deleteLater()
        if self._check_after_history:
            self._check_after_history = False
            if not self._close_when_done:
                self.request_update_check()
        self._maybe_finish_close()

    def _save_source_filter(self, source: str) -> None:
        if not self._database_ready or self._database is None:
            return
        if self._meta_worker is not None:
            self._pending_source_filter = source
            return
        self._start_meta_worker(source)

    def _start_meta_worker(self, source: str) -> None:
        if self._database is None:
            return
        worker = DatabaseMetaWorker(self._database, "update_source_filter", source, self)
        worker.failed.connect(self._on_preference_failure)
        worker.finished.connect(lambda current=worker: self._on_meta_worker_finished(current))
        self._meta_worker = worker
        worker.start()

    def _on_preference_failure(self, message: str) -> None:
        self._dashboard.set_history_error(message)
        self.statusBar().showMessage(message, 6000)

    def _on_meta_worker_finished(self, worker: DatabaseMetaWorker) -> None:
        if worker is self._meta_worker:
            self._meta_worker = None
        worker.deleteLater()
        if self._pending_source_filter is not None:
            source = self._pending_source_filter
            self._pending_source_filter = None
            self._start_meta_worker(source)
        self._maybe_finish_close()

    def _on_update_check_finished(self, result: UpdateCheckResult) -> None:
        self._check_in_progress = False
        self._dashboard.set_checking(False)
        self._packages.set_checking(False)
        self._dashboard.set_check_result(result)
        self._packages.set_check_result(result)

        incomplete = [
            status for status in result.statuses if status.status is not SourceStatus.SUCCESS
        ]
        summary = (
            f"Update check finished in {result.duration_seconds:.1f} s: "
            f"{result.total} update(s) available"
        )
        if incomplete:
            summary += f" ({len(incomplete)} source(s) incomplete)"
        self.statusBar().showMessage(summary)

    def _on_update_check_failed(self, message: str) -> None:
        self._check_in_progress = False
        self._dashboard.set_checking(False)
        self._packages.set_checking(False)
        self._dashboard.set_check_error(f"Update check failed: {message}")
        self._packages.set_check_error(f"Update check failed: {message}")
        self.statusBar().showMessage(f"Update check failed: {message}")

    def _on_update_worker_finished(self) -> None:
        worker = self.sender()
        if not isinstance(worker, UpdateCheckWorker):
            return
        if worker is self._update_worker:
            self._update_worker = None
        worker.deleteLater()
        self._maybe_finish_close()

    def _maybe_finish_close(self) -> None:
        update_busy = self._update_worker is not None
        background_busy = (
            self._packages.is_refreshing
            or self._dashboard.is_refreshing_status
            or self._history_worker is not None
            or self._meta_worker is not None
        )
        if self._close_when_done and not update_busy and not background_busy:
            self._close_when_done = False
            self.close()

    def closeEvent(self, event) -> None:
        update_busy = self._update_worker is not None
        background_busy = (
            self._packages.is_refreshing
            or self._dashboard.is_refreshing_status
            or self._history_worker is not None
            or self._meta_worker is not None
        )
        if update_busy or background_busy:
            self._close_when_done = True
            self.statusBar().showMessage("Finishing background work before closing\u2026")
            event.ignore()
            return
        super().closeEvent(event)
