"""Exception hierarchy for CachyPilot."""

from __future__ import annotations


class CachyPilotError(Exception):
    """Base class for all CachyPilot errors."""


class CommandError(CachyPilotError):
    """A subprocess invocation could not be executed."""


class BackendError(CachyPilotError):
    """Base class for package backend errors."""


class BackendUnavailableError(BackendError):
    """The backend executable is not installed."""


class BackendQueryError(BackendError):
    """A read-only backend query failed."""


class BackendMutationNotSupported(BackendError):
    """A caller attempted a mutating operation that CachyPilot does not implement."""


class UpdateCheckError(BackendError):
    """An update check for one backend failed."""


class UpdateToolUnavailableError(UpdateCheckError):
    """The external tool required for an update check is not installed."""


class UpdateParseError(UpdateCheckError):
    """An update tool produced output CachyPilot could not understand."""


class UpdateCheckInProgressError(CachyPilotError):
    """A second update check was requested while one is already running."""


class TransactionError(CachyPilotError):
    """Base class for transaction selection and planning errors."""


class InvalidSelectionError(TransactionError):
    """The selected update set is empty, partial or conflicting."""


class StaleUpdateResultError(TransactionError):
    """The update check result is too old to build a transaction plan from."""


class TransactionSourceUnavailableError(TransactionError):
    """A selected update comes from a source that is unavailable or failed."""


class ConfirmationRequiredError(TransactionError):
    """A transaction plan was requested without explicit confirmation."""


class RootExecutionError(CachyPilotError):
    """The GUI was started as root."""


class ExecutionError(CachyPilotError):
    """Base class for execution-layer errors."""


class InvalidExecutionRequestError(ExecutionError, TransactionError):
    """An execution request is malformed or internally inconsistent."""


class StaleTransactionError(ExecutionError, TransactionError):
    """The plan or update result no longer matches fresh, current data."""


class ConcurrentPackageManagerError(ExecutionError):
    """Another package-manager process or execution is already active."""


class ProcessInspectionError(ExecutionError):
    """Package-manager conflict inspection could not be completed safely."""


class ExecutionBackendError(ExecutionError):
    """An execution backend failed in a structured way."""
