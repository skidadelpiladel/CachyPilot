from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from cachypilot.core.models import BackendKind, Update
from cachypilot.updates import (
    AdvisoryCoverage,
    BackendCheckStatus,
    Recommendation,
    SourceStatus,
    UpdateCheckResult,
    analyse_updates,
)


def result(total: int, failed: bool = False) -> UpdateCheckResult:
    updates = tuple(Update(str(n), str(n), "1", "2", BackendKind.PACMAN) for n in range(total))
    status = BackendCheckStatus(
        BackendKind.PACMAN,
        SourceStatus.FAILED if failed else SourceStatus.SUCCESS,
        total if not failed else 0,
        "failed" if failed else None,
    )
    now = datetime.now(UTC)
    return UpdateCheckResult(updates, (status,), now, now)


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, Recommendation.NORMAL),
        (99, Recommendation.NORMAL),
        (100, Recommendation.REVIEW_RECOMMENDED),
        (199, Recommendation.REVIEW_RECOMMENDED),
        (200, Recommendation.REVIEW_RECOMMENDED),
    ],
)
def test_volume_threshold_boundaries(count: int, expected: Recommendation) -> None:
    analysis = analyse_updates(result(count))
    assert analysis.recommendation is expected
    assert analysis.total_updates == count
    assert "does not indicate danger" in analysis.explanation if count >= 100 else True


def test_200_threshold_is_explained_as_large_batch() -> None:
    analysis = analyse_updates(result(200))
    assert "200-update large-batch threshold" in analysis.explanation
    assert "Review the batch" in analysis.explanation


def test_failed_sources_do_not_remove_known_updates_or_claim_safety() -> None:
    analysis = analyse_updates(result(100, failed=True))
    assert analysis.recommendation is Recommendation.REVIEW_RECOMMENDED
    assert analysis.advisory_coverage is AdvisoryCoverage.UNAVAILABLE
    assert "unknown" in analysis.explanation


def test_small_batch_from_partial_check_needs_review() -> None:
    check = result(1)
    failed = BackendCheckStatus(BackendKind.AUR, SourceStatus.FAILED, 0, error="timeout")
    analysis = analyse_updates(replace(check, statuses=(*check.statuses, failed)))

    assert analysis.recommendation is Recommendation.REVIEW_RECOMMENDED
    assert analysis.total_updates == 1
    assert "aur" in analysis.explanation
    assert "may be missing" in analysis.explanation


def test_benign_warning_does_not_change_volume_recommendation() -> None:
    check = result(1)
    status = replace(check.statuses[0], warnings=("Optional metadata omitted",))
    analysis = analyse_updates(replace(check, statuses=(status,)))

    assert analysis.recommendation is Recommendation.NORMAL


def test_advisory_absence_is_distinct_from_unavailable() -> None:
    absent = analyse_updates(result(0), advisory_coverage=AdvisoryCoverage.CHECKED_NO_ADVISORIES)
    unavailable = analyse_updates(result(0))
    assert absent.advisory_coverage is not unavailable.advisory_coverage
    assert "found no matching advisories" in absent.explanation


@pytest.mark.parametrize(
    "kwargs",
    [
        {"review_threshold": 0},
        {"large_batch_threshold": 100},
        {"review_threshold": True},
        {"review_threshold": "100"},
    ],
)
def test_invalid_thresholds_fail_closed(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        analyse_updates(result(0), **kwargs)


def test_invalid_result_and_coverage_are_rejected() -> None:
    with pytest.raises(TypeError):
        analyse_updates(object())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        analyse_updates(result(0), advisory_coverage="unknown")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("package_id", "source", "ignored", "expected"),
    [
        ("mesa", BackendKind.PACMAN, False, True),
        ("mesa-utils", BackendKind.PACMAN, False, False),
        ("mesa", BackendKind.AUR, False, False),
        ("mesa", BackendKind.PACMAN, True, False),
    ],
)
def test_graphics_tip_requires_exact_active_pacman_update(
    package_id: str, source: BackendKind, ignored: bool, expected: bool
) -> None:
    check = result(1)
    update = Update(package_id, "mesa", "1", "2", source, ignored=ignored)
    status = BackendCheckStatus(source, SourceStatus.SUCCESS, 1)
    analysis = analyse_updates(replace(check, updates=(update,), statuses=(status,)))

    assert ("mesa" in analysis.explanation) is expected
    if expected:
        assert "Performance benefits are unknown" in analysis.explanation
    assert analysis.recommendation is Recommendation.NORMAL
    assert "security status is unknown" in analysis.explanation


@pytest.mark.parametrize("partial", [False, True])
def test_retry_takes_precedence_over_graphics_tip(partial: bool) -> None:
    check = result(1)
    update = Update("mesa", "mesa", "1", "2", BackendKind.PACMAN)
    other = (
        BackendCheckStatus(BackendKind.FLATPAK, SourceStatus.SUCCESS, 0, partial=True)
        if partial
        else BackendCheckStatus(BackendKind.AUR, SourceStatus.FAILED, 0, error="timeout")
    )
    analysis = analyse_updates(replace(check, updates=(update,), statuses=(*check.statuses, other)))
    assert "Retry" in analysis.explanation
    assert "mesa" not in analysis.explanation
    assert analysis.recommendation is Recommendation.REVIEW_RECOMMENDED
