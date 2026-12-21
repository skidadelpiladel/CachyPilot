"""Qt workers that run update checks and simulated executions off the UI thread."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ..core.errors import UpdateCheckInProgressError
from ..updates.manager import UpdateManager


class UpdateCheckWorker(QThread):
    """Runs :meth:`UpdateManager.check_updates` in a background thread."""

    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, manager: UpdateManager, parent=None) -> None:
        super().__init__(parent)
        self._manager = manager

    def run(self) -> None:
        try:
            result = self._manager.check_updates()
        except UpdateCheckInProgressError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # never let a worker crash the application
            self.failed.emit(f"Update check failed: {exc}")
        else:
            self.result_ready.emit(result)


class ExecutionWorker(QThread):
    """Runs an :class:`ExecutionService` request off the UI thread."""

    progress = Signal(object)
    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, service, request, parent=None) -> None:
        super().__init__(parent)
        self._service = service
        self._request = request

    def run(self) -> None:
        try:
            result = self._service.execute(
                self._request,
                progress=self.progress.emit,
            )
        except Exception as exc:  # report validation/conflict errors to the UI
            self.failed.emit(str(exc))
        else:
            self.result_ready.emit(result)
