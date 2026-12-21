"""Unified update detection."""

from .intelligence import AdvisoryCoverage, Recommendation, UpdateAnalysis, analyse_updates
from .manager import BackendCheckStatus, SourceStatus, UpdateCheckResult, UpdateManager

__all__ = [
    "AdvisoryCoverage",
    "BackendCheckStatus",
    "Recommendation",
    "SourceStatus",
    "UpdateAnalysis",
    "UpdateCheckResult",
    "UpdateManager",
    "analyse_updates",
]
