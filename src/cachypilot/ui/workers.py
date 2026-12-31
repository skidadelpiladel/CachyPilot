"""Qt workers that run update checks and simulated executions off the UI thread."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ..backends.base import BackendStatus, Capability
from ..core.errors import BackendError, UpdateCheckInProgressError
from ..core.models import BackendKind, Package
from ..database.store import Database
from ..updates.intelligence import analyse_updates
from ..updates.manager import UpdateCheckResult, UpdateManager

HISTORY_LIMIT = 50


def _validate_installed_package(backend_kind: BackendKind, package: object) -> Package:
    """Validate one installed-package record before it reaches the UI."""
    if not isinstance(package, Package):
        raise TypeError(f"backend returned a non-Package item ({type(package).__name__})")
    for field_name in ("name", "version"):
        value = getattr(package, field_name)
        if not isinstance(value, str) or not value.strip():
            raise TypeError(f"Package.{field_name} must be a non-blank string")
    if not isinstance(package.backend, BackendKind):
        raise TypeError("Package.backend is not a BackendKind")
    if package.backend is not backend_kind:
        raise TypeError(
            f"Package backend {package.backend.value!r} does not match backend kind "
            f"{backend_kind.value!r}"
        )
    return package


def _validate_backend_status(backend_kind: BackendKind, status: object) -> BackendStatus:
    """Validate a backend availability snapshot before the dashboard uses it."""
    if not isinstance(status, BackendStatus):
        raise TypeError(f"backend returned {type(status).__name__}, expected BackendStatus")
    if not isinstance(status.kind, BackendKind):
        raise TypeError("BackendStatus.kind is not a BackendKind")
    if status.kind is not backend_kind:
        raise TypeError(
            f"BackendStatus kind {status.kind.value!r} does not match backend kind "
            f"{backend_kind.value!r}"
        )
    if not isinstance(status.available, bool):
        raise TypeError("BackendStatus.available must be a bool")
    for field_name in ("executable", "version"):
        value = getattr(status, field_name)
        if value is not None and not isinstance(value, str):
            raise TypeError(f"BackendStatus.{field_name} must be a string or None")
    if not isinstance(status.detail, str):
        raise TypeError("BackendStatus.detail must be a string")
    return status


class UpdateCheckWorker(QThread):
    """Runs :meth:`UpdateManager.check_updates` in a background thread."""

    result_ready = Signal(object)
    failed = Signal(str)
    history_ready = Signal(object)
    history_failed = Signal(str)

    def __init__(
        self, manager: UpdateManager, database: Database | None = None, parent=None
    ) -> None:
        super().__init__(parent)
        self._manager = manager
        self._database = database

    def run(self) -> None:
        try:
            result = self._manager.check_updates()
            if not isinstance(result, UpdateCheckResult):
                raise TypeError(
                    f"update manager returned {type(result).__name__}, expected UpdateCheckResult"
                )
            if self._database is not None:
                try:
                    self._database.initialise()
                    analysis = analyse_updates(result)
                    run_id = self._database.begin_check(result.started_at)
                    self._database.complete_check(run_id, result, analysis)
                    self.history_ready.emit(self._database.list_check_history(limit=HISTORY_LIMIT))
                except Exception as exc:
                    self.history_failed.emit(f"Update history could not be saved: {exc}")
        except UpdateCheckInProgressError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # never let a worker crash the application
            self.failed.emit(f"Update check failed: {exc}")
        else:
            self.result_ready.emit(result)


class CheckHistoryWorker(QThread):
    """Initialises SQLite and loads recent history without blocking the UI."""

    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, database: Database, parent=None) -> None:
        super().__init__(parent)
        self._database = database

    def run(self) -> None:
        try:
            self._database.initialise()
            entries = self._database.list_check_history(limit=HISTORY_LIMIT)
            source_filter = self._database.get_meta("update_source_filter", "") or ""
        except Exception as exc:
            self.failed.emit(f"Update history could not be loaded: {exc}")
        else:
            self.result_ready.emit((entries, source_filter))


class DatabaseMetaWorker(QThread):
    """Writes a small preference without blocking the GUI thread."""

    failed = Signal(str)

    def __init__(self, database: Database, key: str, value: str, parent=None) -> None:
        super().__init__(parent)
        self._database = database
        self._key = key
        self._value = value

    def run(self) -> None:
        try:
            self._database.set_meta(self._key, self._value)
        except Exception as exc:
            self.failed.emit(f"Could not save application preference: {exc}")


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
                status = _validate_backend_status(backend.kind, backend.status())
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
                        staged.append(_validate_installed_package(backend.kind, package))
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
