"""Main window: sidebar navigation plus a stacked page area."""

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
from .pages.dashboard import DashboardPage
from .pages.packages import PackagesPage

SIDEBAR_WIDTH = 210


class MainWindow(QMainWindow):
    """Application shell. All pages are read-only in this foundation."""

    def __init__(
        self,
        backends: Sequence[PackageBackend] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._backends = list(backends) if backends is not None else discover_backends()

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
