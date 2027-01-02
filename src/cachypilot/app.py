"""Qt application bootstrap."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from . import __version__
from .config import APP_NAME, database_path, resource_path
from .core.errors import RootExecutionError
from .database import Database
from .system.info import is_running_as_root


def _load_stylesheet(app: QApplication) -> None:
    stylesheet = resource_path("style.qss")
    try:
        app.setStyleSheet(stylesheet.read_text(encoding="utf-8"))
    except OSError:
        app.setStyleSheet("")


def create_application(argv: Sequence[str] | None = None) -> QApplication:
    """Create the QApplication, refusing to run as root."""
    if is_running_as_root():
        raise RootExecutionError(
            "CachyPilot must not run as root. Start it as your normal user; "
            "privileged package actions will be explicitly requested when implemented."
        )

    app = QApplication([sys.argv[0], *(argv or [])])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName("cachypilot")
    app.setWindowIcon(QIcon(str(resource_path("cachypilot.png"))))
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    _load_stylesheet(app)
    return app


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point used by ``cachypilot``, ``python -m cachypilot`` and ``main.py``."""
    try:
        app = create_application(argv)
    except RootExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    database = Database(database_path())

    from .ui.main_window import MainWindow

    window = MainWindow(database=database)
    window.show()
    return app.exec()
