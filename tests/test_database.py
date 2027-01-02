"""Minimal SQLite storage tests."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cachypilot.config import cache_dir, config_dir, data_dir, database_path
from cachypilot.core.models import BackendKind, Update
from cachypilot.database.store import LATEST_VERSION, Database
from cachypilot.updates import (
    AdvisoryCoverage,
    BackendCheckStatus,
    Recommendation,
    SourceStatus,
    UpdateAnalysis,
    UpdateCheckResult,
    analyse_updates,
)


def _history_result(statuses, count: int = 0) -> tuple[UpdateCheckResult, UpdateAnalysis]:
    now = datetime.now(UTC)
    updates = ()
    result = UpdateCheckResult(updates, tuple(statuses), now, now + timedelta(seconds=1))
    return result, UpdateAnalysis(
        Recommendation.NORMAL, "test", count, AdvisoryCoverage.UNAVAILABLE
    )


def _statuses(*, failed=(), unavailable=(), skipped=(), updates=0):
    values = []
    for kind in BackendKind:
        if kind in failed:
            values.append(BackendCheckStatus(kind, SourceStatus.FAILED, 0, error="failure"))
        elif kind in unavailable:
            values.append(
                BackendCheckStatus(kind, SourceStatus.UNAVAILABLE, 0, reason="not installed")
            )
        elif kind in skipped:
            values.append(BackendCheckStatus(kind, SourceStatus.SKIPPED, 0))
        else:
            values.append(BackendCheckStatus(kind, SourceStatus.SUCCESS, updates))
    return values


def test_history_persists_source_statuses_and_outcomes(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    db.migrate()
    statuses = _statuses(
        failed={BackendKind.PACMAN}, unavailable={BackendKind.AUR}, skipped={BackendKind.FLATPAK}
    )
    result, analysis = _history_result(statuses)
    run_id = db.begin_check(result.started_at)
    db.complete_check(run_id, result, analysis)
    entry = db.list_check_history()[0]
    assert entry.outcome.value == "partial"
    assert {source.status for source in entry.sources} == {
        SourceStatus.FAILED,
        SourceStatus.UNAVAILABLE,
        SourceStatus.SKIPPED,
    }
    aur = next(source for source in entry.sources if source.source == "aur")
    assert aur.reason == "not installed" and aur.error is None


def test_history_records_partial_successful_source(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    db.migrate()
    update = Update(
        "org.example.App", "Example", "1", "2", BackendKind.FLATPAK, installation="user"
    )
    warning = "flatpak list --system failed: metadata unavailable"
    statuses = tuple(
        BackendCheckStatus(kind, SourceStatus.SUCCESS, 1, warnings=(warning,), partial=True)
        if kind is BackendKind.FLATPAK
        else BackendCheckStatus(kind, SourceStatus.SUCCESS, 0)
        for kind in BackendKind
    )
    now = datetime.now(UTC)
    result = UpdateCheckResult((update,), statuses, now, now)
    run_id = db.begin_check(result.started_at)
    db.complete_check(run_id, result, analyse_updates(result))

    entry = db.list_check_history()[0]
    assert entry.outcome.value == "partial"
    assert entry.total_updates == 1
    assert entry.recommendation == Recommendation.REVIEW_RECOMMENDED.value
    assert [saved.message for saved in entry.warnings] == [warning]
    flatpak = next(source for source in entry.sources if source.source == "flatpak")
    assert flatpak.status is SourceStatus.SUCCESS
    assert flatpak.update_count == 1


@pytest.mark.parametrize(
    ("status_kind", "expected_outcome"),
    [
        ("failed", "failed"),
        ("unavailable", "failed"),
        ("skipped", "partial"),
    ],
)
def test_history_derives_outcome_for_uniform_non_success_statuses(
    tmp_path: Path, status_kind: str, expected_outcome: str
) -> None:
    db = Database(tmp_path / f"{status_kind}.db")
    db.migrate()
    kinds = set(BackendKind)
    statuses = _statuses(**{status_kind: kinds})
    result, analysis = _history_result(statuses)
    run_id = db.begin_check(result.started_at)
    db.complete_check(run_id, result, analysis)
    assert db.list_check_history()[0].outcome.value == expected_outcome


@pytest.mark.parametrize("updates", [0, 2])
def test_history_persists_success_counts(tmp_path: Path, updates: int) -> None:
    db = Database(tmp_path / "history.db")
    db.migrate()
    result, analysis = _history_result(_statuses(updates=updates), updates * 3)
    if updates:
        analysis = UpdateAnalysis(Recommendation.NORMAL, "test", 0, AdvisoryCoverage.UNAVAILABLE)
        result = UpdateCheckResult((), tuple(_statuses()), result.started_at, result.finished_at)
    run_id = db.begin_check(result.started_at)
    db.complete_check(run_id, result, analysis)
    assert db.list_check_history()[0].outcome.value == "success"


def test_history_rejects_missing_duplicate_and_mismatched_results(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    db.migrate()
    result, analysis = _history_result(_statuses()[:-1])
    run_id = db.begin_check(result.started_at)
    with pytest.raises(ValueError, match="explicitly include"):
        db.complete_check(run_id, result, analysis)
    statuses = _statuses()
    result, analysis = _history_result([*statuses, statuses[0]])
    with pytest.raises(ValueError, match="duplicate"):
        db.complete_check(run_id, result, analysis)
    now = datetime.now(UTC)
    updates = tuple(
        Update(str(index), str(index), "1", "2", kind)
        for index, kind in enumerate((BackendKind.PACMAN, BackendKind.AUR))
    )
    result = UpdateCheckResult(updates, tuple(_statuses()), now, now + timedelta(seconds=1))
    analysis = UpdateAnalysis(Recommendation.NORMAL, "test", 2, AdvisoryCoverage.UNAVAILABLE)
    run_id = db.begin_check(now)
    with pytest.raises(ValueError, match="total"):
        db.complete_check(run_id, result, analysis)
    assert db.list_check_history()[0].outcome.value == "running"


@pytest.mark.parametrize("mismatch", ["wrong run", "backwards finish", "naive finish"])
def test_history_rejects_invalid_timestamps_without_completing_run(
    tmp_path: Path, mismatch: str
) -> None:
    db = Database(tmp_path / "history.db")
    db.migrate()
    result, analysis = _history_result(_statuses())
    run_id = db.begin_check(result.started_at)
    if mismatch == "wrong run":
        invalid = replace(result, started_at=result.started_at - timedelta(minutes=1))
    elif mismatch == "backwards finish":
        invalid = replace(result, finished_at=result.started_at - timedelta(seconds=1))
    else:
        invalid = replace(result, finished_at=result.finished_at.replace(tzinfo=None))

    with pytest.raises(ValueError, match="timestamp"):
        db.complete_check(run_id, invalid, analysis)

    entry = db.list_check_history()[0]
    assert entry.outcome.value == "running"
    assert entry.finished_at is None
    assert not entry.sources
    db.complete_check(run_id, result, analysis)
    assert db.list_check_history()[0].outcome.value == "success"


def test_history_rejects_swapped_counts_with_matching_total(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    db.migrate()
    result, analysis = _history_result(_statuses(), count=3)
    updates = (
        Update("bash", "bash", "1", "2", BackendKind.PACMAN),
        Update("editor", "editor", "1", "2", BackendKind.PACMAN),
        Update("theme", "theme", "1", "2", BackendKind.AUR),
    )
    swapped_counts = {BackendKind.PACMAN: 1, BackendKind.AUR: 2, BackendKind.FLATPAK: 0}
    swapped = replace(
        result,
        updates=updates,
        statuses=tuple(
            replace(status, update_count=swapped_counts[status.kind]) for status in result.statuses
        ),
    )
    run_id = db.begin_check(result.started_at)

    with pytest.raises(ValueError, match="updates for each source"):
        db.complete_check(run_id, swapped, analysis)

    entry = db.list_check_history()[0]
    assert entry.outcome.value == "running"
    assert not entry.sources
    corrected = replace(
        swapped,
        statuses=tuple(
            replace(status, update_count=swapped.count_for(status.kind))
            for status in swapped.statuses
        ),
    )
    db.complete_check(run_id, corrected, analysis)
    saved = db.list_check_history()[0]
    assert saved.outcome.value == "success"
    assert {source.source: source.update_count for source in saved.sources} == {
        "pacman": 2,
        "aur": 1,
        "flatpak": 0,
    }


def test_history_completion_is_one_time_and_atomic(tmp_path: Path) -> None:
    db = Database(tmp_path / "history.db")
    db.migrate()
    result, analysis = _history_result(_statuses())
    run_id = db.begin_check(result.started_at)
    with db.session() as connection:
        connection.execute(
            "CREATE TRIGGER fail_history_source BEFORE INSERT ON check_sources "
            "BEGIN SELECT RAISE(FAIL, 'forced'); END"
        )
    with pytest.raises(Exception, match="forced"):
        db.complete_check(run_id, result, analysis)
    assert db.list_check_history()[0].outcome.value == "running"
    with db.session() as connection:
        connection.execute("DROP TRIGGER fail_history_source")
    db.complete_check(run_id, result, analysis)
    with pytest.raises(ValueError, match="already completed"):
        db.complete_check(run_id, result, analysis)


def test_migrate_creates_schema(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    assert db.schema_version() == 0
    assert db.migrate() == LATEST_VERSION
    assert db.schema_version() == LATEST_VERSION
    with db.session() as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {"meta", "check_runs", "check_sources", "check_warnings"} <= tables


def test_existing_version_one_database_migrates_to_version_two(tmp_path: Path) -> None:
    path = tmp_path / "existing.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("INSERT INTO meta VALUES ('preserved', 'yes')")
        connection.execute("PRAGMA user_version = 1")

    db = Database(path)
    assert db.migrate() == 2
    assert db.schema_version() == 2
    assert db.get_meta("preserved") == "yes"


def test_migrate_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.migrate()
    db.set_meta("note", "kept")
    db.migrate()
    assert db.get_meta("note") == "kept"


def test_migrate_rolls_back_all_changes_when_a_migration_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "test.db")
    monkeypatch.setattr(
        "cachypilot.database.store.MIGRATIONS",
        {1: "CREATE TABLE first_table (value TEXT);", 2: "INVALID SQL;"},
    )

    with pytest.raises(sqlite3.OperationalError, match='near "INVALID"'):
        db.migrate()

    assert db.schema_version() == 0
    with db.session() as connection:
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'first_table'"
            ).fetchone()
            is None
        )


def test_meta_roundtrip_and_default(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.migrate()
    assert db.get_meta("missing") is None
    assert db.get_meta("missing", default="fallback") == "fallback"

    db.set_meta("backend", "pacman")
    assert db.get_meta("backend") == "pacman"

    db.set_meta("backend", "flatpak")
    assert db.get_meta("backend") == "flatpak"


def test_initialise_creates_parent_directories(tmp_path: Path) -> None:
    db = Database(tmp_path / "nested" / "dir" / "test.db")
    db.initialise()
    assert db.path.exists()
    assert db.get_meta("app_version")


def test_xdg_paths_respect_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    assert config_dir() == tmp_path / "config" / "cachypilot"
    assert data_dir() == tmp_path / "data" / "cachypilot"
    assert cache_dir() == tmp_path / "cache" / "cachypilot"
    assert database_path() == tmp_path / "data" / "cachypilot" / "cachypilot.db"
