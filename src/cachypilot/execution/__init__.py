"""Execution architecture and simulated dry-run backend.

Real package installation/upgrade/removal is intentionally not implemented.
"""

from .models import (
    ExecutionBackend,
    ExecutionEntryResult,
    ExecutionError,
    ExecutionPhase,
    ExecutionProgress,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    InspectionOutcome,
    ProcessInspection,
    ProcessInspector,
    ValidatedExecution,
)
from .processes import (
    CONFLICTING_PROCESS_NAMES,
    NullProcessInspector,
    ProcProcessInspector,
)
from .service import (
    CLOCK_SKEW_TOLERANCE,
    FLATPAK_SCOPES,
    MAX_EXECUTION_RESULT_AGE,
    ExecutionService,
)
from .simulated import SIMULATION_SCENARIOS, SimulatedExecutionBackend

__all__ = [
    "CLOCK_SKEW_TOLERANCE",
    "CONFLICTING_PROCESS_NAMES",
    "FLATPAK_SCOPES",
    "MAX_EXECUTION_RESULT_AGE",
    "SIMULATION_SCENARIOS",
    "ExecutionBackend",
    "ExecutionEntryResult",
    "ExecutionError",
    "ExecutionPhase",
    "ExecutionProgress",
    "ExecutionRequest",
    "ExecutionResult",
    "ExecutionService",
    "ExecutionStatus",
    "InspectionOutcome",
    "NullProcessInspector",
    "ProcProcessInspector",
    "ProcessInspection",
    "ProcessInspector",
    "SimulatedExecutionBackend",
    "ValidatedExecution",
]
