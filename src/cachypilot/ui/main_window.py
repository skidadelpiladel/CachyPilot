"""Main window: sidebar navigation, stacked pages and background update checks."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..backends import PackageBackend, discover_backends
from ..config import APP_NAME, APP_TAGLINE
from ..updates.manager import UpdateCheckResult, UpdateManager
from .pages.dashboard import DashboardPage
from .pages.packages import PackagesPage
from .workers import UpdateCheckWorker

SIDEBAR_WIDTH = 210


class MainWindow(QMainWindow):
    """Application shell. All pages are read-only in this milestone."""

    def __init__(
        self,
        backends: Sequence[PackageBackend] | None = None,
        update_manager: UpdateManager | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._backends = list(backends) if backends is not None else discover_backends()
        self._update_manager = (
            update_manager if update_manager is not None else UpdateManager(self._backends)
        )
        self._update_worker: UpdateCheckWorker | None = None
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
        self._dashboard = DashboardPage(self._backends, parent=self._stack)
        self._packages = PackagesPage(self._backends, parent=self._stack)
        self._stack.addWidget(self._dashboard)
        self._stack.addWidget(self._packages)
        layout.addWidget(self._stack, 1)

        self.setCentralWidget(central)
        self._navigation.currentRowChanged.connect(self._stack.setCurrentIndex)
        self._navigation.setCurrentRow(0)
        self._dashboard.check_requested.connect(self.request_update_check)
        self._packages.check_requested.connect(self.request_update_check)
        self._packages.refresh_finished.connect(self._maybe_finish_close)
        self._dashboard.refresh_finished.connect(self._maybe_finish_close)
        self.statusBar().showMessage(
            "Read-only mode \u2014 package changes are not implemented yet."
        )

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget(self)
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(SIDEBAR_WIDTH)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 20, 16, 16)
        layout.setSpacing(10)

        name = QLabel(APP_NAME, sidebar)
        name.setObjectName("AppName")
        tagline = QLabel(APP_TAGLINE, sidebar)
        tagline.setObjectName("AppTagline")
        tagline.setWordWrap(True)

        self._navigation = QListWidget(sidebar)
        self._navigation.setObjectName("Navigation")
        self._navigation.setFrameShape(QListWidget.Shape.NoFrame)
        self._navigation.setIconSize(QSize(18, 18))
        for label in ("Dashboard", "Packages"):
            item = QListWidgetItem(label)
            item.setSizeHint(QSize(0, 36))
            self._navigation.addItem(item)

        version = QLabel(f"v{__version__}", sidebar)
        version.setObjectName("Hint")

        layout.addWidget(name)
        layout.addWidget(tagline)
        layout.addSpacing(8)
        layout.addWidget(self._navigation, 1)
        layout.addWidget(version)
        return sidebar

    # ------------------------------------------------------------- update checks

    def request_update_check(self) -> None:
        """Start one background update check. Ignored while a check is running."""
        worker_busy = self._update_worker is not None and self._update_worker.isRunning()
        if self._check_in_progress or worker_busy or self._update_manager.is_checking:
            self.statusBar().showMessage("An update check is already running.", 4000)
            return

        self._check_in_progress = True
        self._dashboard.set_checking(True)
        self._packages.set_checking(True)
        self.statusBar().showMessage("Checking for updates\u2026")

        worker = UpdateCheckWorker(self._update_manager, self)
        worker.result_ready.connect(self._on_update_check_finished)
        worker.failed.connect(self._on_update_check_failed)
        worker.finished.connect(self._on_update_worker_finished)
        self._update_worker = worker
        worker.start()

    def _on_update_check_finished(self, result: UpdateCheckResult) -> None:
        self._check_in_progress = False
        self._dashboard.set_checking(False)
        self._packages.set_checking(False)
        self._dashboard.set_check_result(result)
        self._packages.set_check_result(result)

        failed = [status for status in result.statuses if not status.ok]
        summary = (
            f"Update check finished in {result.duration_seconds:.1f} s: "
            f"{result.total} update(s) available"
        )
        if failed:
            summary += f" ({len(failed)} source(s) failed)"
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
        background_busy = self._packages.is_refreshing or self._dashboard.is_refreshing_status
        if self._close_when_done and not update_busy and not background_busy:
            self._close_when_done = False
            self.close()

    def closeEvent(self, event) -> None:
        update_busy = self._update_worker is not None and self._update_worker.isRunning()
        background_busy = self._packages.is_refreshing or self._dashboard.is_refreshing_status
        if update_busy or background_busy:
            self._close_when_done = True
            self.statusBar().showMessage("Finishing background work before closing\u2026")
            event.ignore()
            return
        super().closeEvent(event)
