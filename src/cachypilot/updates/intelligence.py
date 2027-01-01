"""Evidence-aware update volume recommendations."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..core.models import BackendKind
from .manager import SourceStatus, UpdateCheckResult


class Recommendation(StrEnum):
    NORMAL = "normal"
    REVIEW_RECOMMENDED = "review recommended"
    HIGH_PRIORITY = "high priority"
    URGENT = "urgent"


class AdvisoryCoverage(StrEnum):
    UNAVAILABLE = "unavailable"
    CHECKED_NO_ADVISORIES = "checked; no advisories found"
    FINDINGS = "verified advisories found"


@dataclass(frozen=True, slots=True)
class UpdateAnalysis:
    recommendation: Recommendation
    explanation: str
    total_updates: int
    advisory_coverage: AdvisoryCoverage
    evidence: tuple[str, ...] = ()


def analyse_updates(
    result: UpdateCheckResult,
    *,
    review_threshold: int = 100,
    large_batch_threshold: int = 200,
    advisory_coverage: AdvisoryCoverage = AdvisoryCoverage.UNAVAILABLE,
) -> UpdateAnalysis:
    """Analyse volume; advisory-based levels require future verified evidence."""
    if (
        isinstance(review_threshold, bool)
        or isinstance(large_batch_threshold, bool)
        or not isinstance(review_threshold, int)
        or not isinstance(large_batch_threshold, int)
        or review_threshold < 1
        or large_batch_threshold <= review_threshold
    ):
        raise ValueError(
            "thresholds must be positive integers and large threshold must exceed review threshold"
        )
    if not isinstance(result, UpdateCheckResult):
        raise TypeError("result must be an UpdateCheckResult")
    if not isinstance(advisory_coverage, AdvisoryCoverage):
        raise TypeError("advisory_coverage must be an AdvisoryCoverage")

    total = result.total
    if total >= review_threshold:
        recommendation = Recommendation.REVIEW_RECOMMENDED
        if total >= large_batch_threshold:
            explanation = (
                f"{total} updates are available across package sources, meeting the "
                f"{large_batch_threshold}-update large-batch threshold. Review the batch; "
                "large volume alone does not indicate danger."
            )
        else:
            explanation = (
                f"{total} updates are available across package sources, meeting the "
                f"{review_threshold}-update review threshold. Large volume alone does not "
                "indicate danger."
            )
    else:
        recommendation = Recommendation.NORMAL
        explanation = (
            f"{total} updates are available; this is below the "
            f"{review_threshold}-update review threshold."
        )
    incomplete_sources = [
        status.kind.value
        for status in result.statuses
        if status.status is SourceStatus.FAILED or status.partial
    ]
    if incomplete_sources:
        recommendation = Recommendation.REVIEW_RECOMMENDED
        explanation += (
            f" Source checks were incomplete ({', '.join(incomplete_sources)}), "
            "so updates may be missing. Retry the check."
        )
    elif any(
        update.source is BackendKind.PACMAN and update.package_id == "mesa" and not update.ignored
        for update in result.updates
    ):
        explanation += (
            " If graphics feel sluggish, review the mesa update in Packages. "
            "Performance benefits are unknown."
        )
    if advisory_coverage is AdvisoryCoverage.UNAVAILABLE:
        explanation += " Security advisory data is unavailable, so security status is unknown."
    elif advisory_coverage is AdvisoryCoverage.CHECKED_NO_ADVISORIES:
        explanation += " The configured advisory check found no matching advisories."
    return UpdateAnalysis(recommendation, explanation, total, advisory_coverage)
