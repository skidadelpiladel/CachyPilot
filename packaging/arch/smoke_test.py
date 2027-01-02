"""Exercise the installed beta offscreen with synthetic package sources."""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import cachypilot
from cachypilot.app import create_application
from cachypilot.backends import discover_backends
from cachypilot.config import database_path
from cachypilot.core.models import BackendKind
from cachypilot.database import Database
from cachypilot.execution import (
    ExecutionRequest,
    ExecutionService,
    ExecutionStatus,
    NullProcessInspector,
    SimulatedExecutionBackend,
)
from cachypilot.system.shell import CommandResult
from cachypilot.ui.main_window import MainWindow
from cachypilot.updates import SourceStatus


class FixtureRunner:
    def __init__(self) -> None:
        self.queries: list[tuple[str, ...]] = []

    def run(self, argv: Sequence[str], *, timeout: float | None = 30) -> CommandResult:
        command = tuple(argv)
        self.queries.append(command)
        responses = {
            ("/fixture/pacman", "--version"): (0, "Pacman v7.1.0"),
            ("/fixture/checkupdates",): (0, "demo-package 1.0-1 -> 1.1-1\n"),
        }
        code, output = responses[command]
        return CommandResult(command, code, output, "")


def wait_for(ready: Callable[[], bool], label: str) -> None:
    deadline = monotonic() + 5
    while not ready() and monotonic() < deadline:
        QTest.qWait(10)
    assert ready(), f"Timed out waiting for {label}"


def smoke(phase: str, package_root: Path) -> None:
    assert Path(cachypilot.__file__).resolve().parent == package_root.resolve()
    app = create_application([])
    assert app.applicationVersion() == "0.1.1"
    assert app.styleSheet(), "Missing installed stylesheet"
    runner = FixtureRunner()
    paths = {name: f"/fixture/{name}" for name in ("pacman", "checkupdates")}
    backends = discover_backends(runner=runner, which=paths.get)
    database = Database(database_path())

    with patch("cachypilot.system.shell.subprocess.Popen") as launch:
        launch.side_effect = AssertionError("The synthetic check must never launch a subprocess")
        window = MainWindow(backends=backends, database=database)
        if phase == "relaunch":  # The upgrade starts with an unbranded Beta 1 check.
            assert app.desktopFileName() == "cachypilot"
            assert not app.windowIcon().pixmap(32, 32).isNull()
            assert not window.windowIcon().pixmap(32, 32).isNull()
        window.resize(800, 540)
        window.show()
        wait_for(
            lambda: window._history_worker is None and not window._dashboard.is_refreshing_status,
            "startup workers",
        )

        if phase == "check":
            assert not database.list_check_history()
            window._dashboard._check_button.click()
            wait_for(lambda: window._update_worker is None, "synthetic update check")
            result = window._dashboard._last_result
            assert result is not None and result.total == 1
            flatpak = result.status_for(BackendKind.FLATPAK)
            assert flatpak is not None and flatpak.status is SourceStatus.UNAVAILABLE
            assert runner.queries.count(("/fixture/checkupdates",)) == 1

            window._packages._select_all_button.click()
            review = window._packages._create_review_dialog()
            assert not review._create_button.isEnabled()
            review._confirm_checkbox.click()
            review._create_button.click()
            assert review.plan is not None
            queries = tuple(runner.queries)
            service = ExecutionService(
                SimulatedExecutionBackend(delay=0), process_inspector=NullProcessInspector()
            )
            request = ExecutionRequest.create(review.plan, result, backends, confirmed=True)
            simulation = service.execute(request)
            assert simulation.simulated and simulation.status is ExecutionStatus.SUCCEEDED
            assert tuple(runner.queries) == queries
            review.close()
        else:
            assert phase == "relaunch"
            assert ("/fixture/checkupdates",) not in runner.queries

        QTest.keyClick(window._navigation, Qt.Key.Key_Down)
        QTest.keyClick(window._navigation, Qt.Key.Key_Down)
        assert window._stack.currentWidget() is window._history
        assert window.height() == 540
        assert window._history._list.count() == 1
        details = window._history._details.toPlainText()
        assert "Outcome: partial" in details and "Updates found: 1" in details
        assert "flatpak: unavailable" in details
        assert database.get_meta("app_version") == "0.1.1"
        launch.assert_not_called()
        window.close()
        app.processEvents()


if __name__ == "__main__":
    smoke(sys.argv[1], Path("/usr/lib/cachypilot/cachypilot"))
