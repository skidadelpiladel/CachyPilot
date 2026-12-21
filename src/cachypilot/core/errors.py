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


class RootExecutionError(CachyPilotError):
    """The GUI was started as root."""
