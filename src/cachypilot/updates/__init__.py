"""Unified update detection."""

from .intelligence import AdvisoryCoverage, Recommendation, UpdateAnalysis, analyse_updates
from .manager import BackendCheckStatus, UpdateCheckResult, UpdateManager

__all__ = [
    "AdvisoryCoverage",
    "BackendCheckStatus",
    "Recommendation",
    "UpdateAnalysis",
    "UpdateCheckResult",
    "UpdateManager",
    "analyse_updates",
]
