"""Qt workers that run update checks and simulated executions off the UI thread."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ..backends.base import BackendStatus, Capability
from ..core.errors import BackendError, UpdateCheckInProgressError
from ..core.models import Package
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


class BackendStatusWorker(QThread):
    """Gathers backend availability/version status without blocking the UI."""

    result_ready = Signal(object)

    def __init__(self, backends, parent=None) -> None:
        super().__init__(parent)
        self._backends = tuple(backends)

    def run(self) -> None:
        statuses: list[BackendStatus] = []
        for backend in self._backends:
            try:
                status = backend.status()
                if not isinstance(status, BackendStatus):
                    raise TypeError(
                        f"backend returned {type(status).__name__}, expected BackendStatus"
                    )
                statuses.append(status)
            except Exception as exc:  # isolate unexpected backend failures
                statuses.append(
                    BackendStatus(
                        kind=backend.kind,
                        available=False,
                        executable=None,
                        detail=f"status check failed: {exc}",
                    )
                )
        self.result_ready.emit(tuple(statuses))


class InstalledPackagesWorker(QThread):
    """Runs read-only installed-package queries off the UI thread."""

    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, backends, parent=None) -> None:
        super().__init__(parent)
        self._backends = tuple(backends)

    def run(self) -> None:
        packages = []
        problems: list[str] = []
        try:
            for backend in self._backends:
                try:
                    if not backend.is_available() or not backend.supports(Capability.QUERY):
                        continue
                    found = backend.list_installed()
                    if not isinstance(found, list):
                        raise TypeError(
                            f"backend returned {type(found).__name__}, expected a list of Packages"
                        )
                    staged: list[Package] = []
                    for package in found:
                        if not isinstance(package, Package):
                            raise TypeError(
                                f"backend returned a non-Package item ({type(package).__name__})"
                            )
                        staged.append(package)
                    packages.extend(staged)
                except BackendError as exc:
                    problems.append(str(exc))
                except Exception as exc:  # keep other backends usable
                    problems.append(f"unexpected backend error: {exc}")
        except Exception as exc:  # never let a worker crash the application
            self.failed.emit(f"Loading installed packages failed: {exc}")
        else:
            self.result_ready.emit((tuple(packages), tuple(problems)))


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
