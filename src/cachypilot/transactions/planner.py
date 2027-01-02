"""Read-only transaction selection validation and planning.

This module is deliberately pure: it never imports the shell layer and never
runs commands. A :class:`TransactionPlan` is a validated description of what a
future transaction would cover; it cannot execute anything.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..backends.base import PackageBackend
from ..core.errors import (
    ConfirmationRequiredError,
    InvalidSelectionError,
    StaleUpdateResultError,
    TransactionSourceUnavailableError,
)
from ..core.models import BackendKind, Update
from ..updates.manager import UpdateCheckResult

DEFAULT_MAX_RESULT_AGE = timedelta(minutes=15)
CLOCK_SKEW_TOLERANCE = timedelta(seconds=30)
FLATPAK_SCOPES: frozenset[str] = frozenset({"system", "user"})

SelectionKey = tuple[BackendKind, str, str]


def _format_age(delta: timedelta) -> str:
    seconds = int(max(delta.total_seconds(), 0))
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{seconds:02d}s"
    return f"{seconds}s"


def _is_aware_datetime(value: object) -> bool:
    """Return whether ``value`` is a valid timezone-aware datetime."""
    if not isinstance(value, datetime):
        return False
    try:
        offset = value.utcoffset()
    except Exception:
        return False
    return value.tzinfo is not None and offset is not None


def _normalize_keys(
    selected: Iterable[Update | SelectionKey],
) -> tuple[list[SelectionKey], list[str]]:
    """Flatten selection input, dropping duplicates while preserving order."""
    keys: list[SelectionKey] = []
    seen: set[SelectionKey] = set()
    malformed: list[str] = []
    for item in selected:
        if isinstance(item, Update):
            key = item.key
        elif isinstance(item, tuple) and len(item) in (2, 3):
            source, package_id = item[0], item[1]
            installation = item[2] if len(item) == 3 else ""
            try:
                key = (BackendKind(source), str(package_id), str(installation))
            except ValueError:
                malformed.append(repr(item))
                continue
        else:
            malformed.append(repr(item))
            continue
        if key not in seen:
            seen.add(key)
            keys.append(key)
    return keys, malformed


@dataclass(frozen=True, slots=True)
class SelectionValidation:
    """Validation outcome for a proposed update selection."""

    selected: tuple[Update, ...] = ()
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    full_pacman_upgrade: bool = False
    stale: bool = False
    unavailable_sources: tuple[BackendKind, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.errors


@dataclass(frozen=True, slots=True)
class TransactionPlan:
    """A validated, non-executable plan of package updates."""

    entries: tuple[Update, ...]
    warnings: tuple[str, ...]
    created_at: datetime
    result_finished_at: datetime
    full_system_upgrade: bool
    sources: tuple[BackendKind, ...]

    @property
    def total(self) -> int:
        return len(self.entries)

    def entries_for(self, kind: BackendKind) -> tuple[Update, ...]:
        return tuple(entry for entry in self.entries if entry.source is kind)

    def source_counts(self) -> dict[BackendKind, int]:
        return {kind: len(self.entries_for(kind)) for kind in self.sources}

    @property
    def summary(self) -> str:
        parts = [f"{kind.value} ({self.source_counts()[kind]})" for kind in self.sources]
        suffix = " · full-system pacman upgrade" if self.full_system_upgrade else ""
        return f"{self.total} package(s): {', '.join(parts)}{suffix}"


def validate_selection(
    result: UpdateCheckResult,
    selected: Iterable[Update | SelectionKey],
    *,
    backends: Sequence[PackageBackend] | None = None,
    now: datetime | None = None,
    max_age: timedelta = DEFAULT_MAX_RESULT_AGE,
) -> SelectionValidation:
    """Validate a selection against an update-check result.

    Blocks empty selections, unknown/stale update keys, duplicate or
    conflicting package selection, stale check results, failed or unavailable
    backends for selected sources, and partial pacman selections.
    """
    reference = now if now is not None else datetime.now(UTC)
    errors: list[str] = []
    warnings: list[str] = []
    unavailable_sources: list[BackendKind] = []

    input_errors: list[str] = []
    if not _is_aware_datetime(reference):
        input_errors.append("Current time must be a timezone-aware datetime.")
    if not isinstance(max_age, timedelta):
        input_errors.append("Maximum result age must be a timedelta.")
    elif max_age <= timedelta(0):
        input_errors.append("Maximum result age must be positive.")
    if not _is_aware_datetime(result.started_at) or not _is_aware_datetime(result.finished_at):
        input_errors.append("Update result timestamps must be timezone-aware datetimes.")
    elif result.finished_at < result.started_at:
        input_errors.append(
            "Update result timestamps are inconsistent: finished_at precedes started_at."
        )
    errors.extend(input_errors)

    keys, malformed = _normalize_keys(selected)
    if malformed:
        errors.append("Selection contains invalid update identifiers.")

    stale = False
    if not input_errors:
        stale = result.age(now=reference) > max_age
        if stale:
            errors.append(
                "Update results are stale "
                f"({_format_age(result.age(now=reference))} old, limit {_format_age(max_age)}); "
                "run Check for Updates again before creating a plan."
            )
        if result.finished_at > reference + CLOCK_SKEW_TOLERANCE:
            stale = True
            errors.append(
                "Update result timestamp is in the future; "
                "run Check for Updates again before creating a plan."
            )

    by_key = {update.key: update for update in result.updates}
    if len(by_key) != len(result.updates):
        errors.append(
            "Update result contains duplicate package entries; run Check for Updates again."
        )
    requested = set(keys)
    unknown = [key for key in keys if key not in by_key]
    for source, package_id, installation in unknown:
        scope = f" [{installation}]" if installation else ""
        errors.append(
            f"Selected update {source.value}:{package_id}{scope} is not in the current "
            "update result; run Check for Updates again."
        )

    selected_updates = tuple(update for update in result.updates if update.key in requested)
    if not keys:
        errors.append("Select at least one update to review a transaction plan.")

    # Flatpak entries must have an explicit, known installation scope; other
    # sources must not carry a Flatpak scope.
    for update in selected_updates:
        if update.source is BackendKind.FLATPAK:
            if update.installation not in FLATPAK_SCOPES:
                errors.append(
                    f"Flatpak update '{update.name}' must declare a valid installation scope "
                    "(system or user)."
                )
        elif update.installation:
            errors.append(
                f"Update '{update.name}' from {update.source.value} must not declare a "
                "Flatpak installation scope."
            )

    # Conflicting selections: same package identifier from different sources.
    sources_by_package: dict[str, set[BackendKind]] = {}
    for update in selected_updates:
        sources_by_package.setdefault(update.package_id, set()).add(update.source)
    for package_id, sources in sources_by_package.items():
        if len(sources) > 1:
            names = ", ".join(sorted(source.value for source in sources))
            errors.append(
                f"Conflicting selection: package '{package_id}' is selected from multiple "
                f"sources ({names})."
            )

    statuses = {status.kind: status for status in result.statuses}
    backends_by_kind = (
        {backend.kind: backend for backend in backends} if backends is not None else {}
    )

    selected_sources = sorted({update.source for update in selected_updates}, key=lambda k: k.value)
    for source in selected_sources:
        status = statuses.get(source)
        if status is None:
            message = f"No update-check result is available for source {source.value}."
            errors.append(message)
            if source not in unavailable_sources:
                unavailable_sources.append(source)
        elif not status.ok:
            message = (
                f"Update check for source {source.value} failed"
                f"{f': {status.error}' if status.error else '.'}"
            )
            errors.append(message)
            if source not in unavailable_sources:
                unavailable_sources.append(source)
        if backends is not None:
            backend = backends_by_kind.get(source)
            if backend is None:
                message = f"No {source.value} backend is configured."
                errors.append(message)
                if source not in unavailable_sources:
                    unavailable_sources.append(source)
            elif not backend.is_available():
                message = (
                    f"The {source.value} backend is currently unavailable; restore it and "
                    "run Check for Updates again."
                )
                errors.append(message)
                if source not in unavailable_sources:
                    unavailable_sources.append(source)

    # Warnings for incomplete or unavailable sources, even when not selected.
    warned_sources: set[BackendKind] = set()
    for status in result.statuses:
        if not status.ok:
            error = status.error or "unknown error"
            warnings.append(
                f"Source {status.kind.value} could not be checked ({error}); "
                "its updates may be missing from this plan."
            )
            warned_sources.add(status.kind)
        for warning in status.warnings:
            warnings.append(f"Source {status.kind.value}: {warning}")
    if backends is not None:
        for kind in BackendKind:
            if kind in warned_sources:
                continue
            backend = backends_by_kind.get(kind)
            if backend is None:
                warnings.append(
                    f"Source {kind.value} is not configured; its updates are not included."
                )
            elif not backend.is_available():
                warnings.append(
                    f"Source {kind.value} is currently unavailable; its updates are not included."
                )

    all_pacman = [update for update in result.updates if update.source is BackendKind.PACMAN]
    selected_pacman = [update for update in selected_updates if update.source is BackendKind.PACMAN]
    pacman_partial = bool(selected_pacman) and len(selected_pacman) < len(all_pacman)
    full_pacman_upgrade = bool(selected_pacman) and not pacman_partial
    if pacman_partial:
        errors.append(
            "Pacman updates must be planned as a full-system upgrade: select all "
            f"{len(all_pacman)} repository update(s) or none. Partial pacman upgrades are "
            "not supported."
        )
    elif full_pacman_upgrade:
        warnings.append(
            "Pacman updates are planned as a full-system upgrade "
            f"({len(all_pacman)} repository package(s)); all available repository updates "
            "are included."
        )
    elif all_pacman and selected_updates:
        warnings.append(
            "Repository (pacman) updates are available but not selected; excluding them can "
            "leave a partially upgraded system."
        )

    selected_aur = [update for update in selected_updates if update.source is BackendKind.AUR]
    if selected_aur:
        warnings.append(
            "AUR packages are built from source; this plan does not download, build or "
            "validate PKGBUILDs. AUR updates may also depend on matching repository updates."
        )
        for update in selected_aur:
            if update.ignored:
                warnings.append(
                    f"AUR package '{update.name}' is marked ignored by the AUR helper; "
                    "it may be skipped unless unignored."
                )

    selected_flatpak = [
        update for update in selected_updates if update.source is BackendKind.FLATPAK
    ]
    if selected_flatpak:
        warnings.append(
            "Flatpak updates are installed per system/user installation and are independent "
            "of pacman; runtimes are included when selected."
        )

    return SelectionValidation(
        selected=selected_updates,
        errors=tuple(errors),
        warnings=tuple(dict.fromkeys(warnings)),
        full_pacman_upgrade=full_pacman_upgrade,
        stale=stale,
        unavailable_sources=tuple(unavailable_sources),
    )


def create_transaction_plan(
    result: UpdateCheckResult,
    selected: Iterable[Update | SelectionKey],
    *,
    confirmed: bool = False,
    backends: Sequence[PackageBackend] | None = None,
    now: datetime | None = None,
    max_age: timedelta = DEFAULT_MAX_RESULT_AGE,
) -> TransactionPlan:
    """Create a validated, non-executable transaction plan.

    Requires explicit confirmation and never runs any command or backend
    mutation. Raises a :class:`TransactionError` subclass when validation fails.
    """
    if confirmed is not True:
        raise ConfirmationRequiredError(
            "Explicit confirmation is required before creating a transaction plan."
        )

    validation = validate_selection(
        result,
        selected,
        backends=backends,
        now=now,
        max_age=max_age,
    )
    if validation.errors:
        if validation.stale:
            stale_message = next(
                (
                    error
                    for error in validation.errors
                    if error.startswith("Update results are stale")
                ),
                validation.errors[0],
            )
            raise StaleUpdateResultError(stale_message)
        if validation.unavailable_sources:
            raise TransactionSourceUnavailableError(" ".join(validation.errors))
        raise InvalidSelectionError(" ".join(validation.errors))

    reference = now if now is not None else datetime.now(UTC)
    selected_source_set = {entry.source for entry in validation.selected}
    sources = tuple(kind for kind in BackendKind if kind in selected_source_set)
    return TransactionPlan(
        entries=validation.selected,
        warnings=validation.warnings,
        created_at=reference,
        result_finished_at=result.finished_at,
        full_system_upgrade=validation.full_pacman_upgrade,
        sources=sources,
    )
