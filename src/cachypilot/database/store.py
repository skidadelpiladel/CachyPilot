"""SQLite metadata and update-check history storage."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from .. import __version__
from ..config import database_path
from ..updates.manager import SourceStatus

# version -> SQL script. Append new versions instead of editing old ones.
MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
    2: """
    CREATE TABLE check_runs (
        run_id TEXT PRIMARY KEY,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        outcome TEXT NOT NULL CHECK(outcome IN (
            'running', 'success', 'partial', 'failed', 'interrupted'
        )),
        total_updates INTEGER NOT NULL DEFAULT 0,
        recommendation TEXT NOT NULL DEFAULT 'normal',
        advisory_coverage TEXT NOT NULL DEFAULT 'unavailable'
    );
    CREATE TABLE check_sources (
        run_id TEXT NOT NULL REFERENCES check_runs(run_id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        status TEXT NOT NULL,
        update_count INTEGER NOT NULL,
        error TEXT,
        reason TEXT,
        PRIMARY KEY(run_id, source)
    );
    CREATE TABLE check_warnings (
        warning_id INTEGER PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES check_runs(run_id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        warning_type TEXT NOT NULL,
        message TEXT NOT NULL
    );
    """,
}

LATEST_VERSION = max(MIGRATIONS)


class CheckOutcome(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class WarningType(StrEnum):
    BACKEND_WARNING = "backend_warning"
    SOURCE_FAILURE = "source_failure"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, slots=True)
class HistoricalSourceResult:
    source: str
    status: SourceStatus
    update_count: int
    error: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.source not in {"pacman", "aur", "flatpak"}:
            raise ValueError("unknown update source")
        if not isinstance(self.status, SourceStatus):
            raise TypeError("status must be SourceStatus")
        if (
            isinstance(self.update_count, bool)
            or not isinstance(self.update_count, int)
            or self.update_count < 0
        ):
            raise ValueError("update_count must be a non-negative integer")
        if self.status is SourceStatus.FAILED and (not self.error or self.update_count):
            raise ValueError("failed source requires an error and zero updates")
        if self.status is SourceStatus.UNAVAILABLE and (not self.reason or self.update_count):
            raise ValueError("unavailable source requires a reason and zero updates")
        if self.status is SourceStatus.SKIPPED and (self.update_count or self.error or self.reason):
            raise ValueError("skipped source cannot have updates, error or reason")
        if self.status is SourceStatus.SUCCESS and (self.error or self.reason):
            raise ValueError("successful source cannot have an error or reason")
        if self.error is not None and not self.error.strip():
            raise ValueError("error must be non-blank when provided")


@dataclass(frozen=True, slots=True)
class HistoricalWarning:
    source: str
    warning_type: WarningType
    message: str

    def __post_init__(self) -> None:
        if self.source not in {"pacman", "aur", "flatpak", "system"}:
            raise ValueError("unknown warning source")
        if not isinstance(self.warning_type, WarningType) or not self.message.strip():
            raise ValueError("warning type and message are required")


@dataclass(frozen=True, slots=True)
class CheckHistoryEntry:
    run_id: str
    started_at: str
    finished_at: str | None
    outcome: CheckOutcome
    total_updates: int
    recommendation: str
    advisory_coverage: str
    sources: tuple[HistoricalSourceResult, ...]
    warnings: tuple[HistoricalWarning, ...]

    def __post_init__(self) -> None:
        if not self.run_id or not self.started_at:
            raise ValueError("run ID and start timestamp are required")
        datetime.fromisoformat(self.started_at)
        if self.finished_at is not None:
            end = datetime.fromisoformat(self.finished_at)
            start = datetime.fromisoformat(self.started_at)
            if end < start:
                raise ValueError("finish timestamp precedes start")
        if not isinstance(self.outcome, CheckOutcome) or self.total_updates < 0:
            raise ValueError("invalid outcome or update total")


class Database:
    """Thin wrapper around a SQLite file with forward-only migrations."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def schema_version(self) -> int:
        with self.session() as connection:
            return int(connection.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> int:
        """Apply pending migrations and return the resulting schema version."""
        with self.session() as connection:
            connection.execute("BEGIN")
            current = int(connection.execute("PRAGMA user_version").fetchone()[0])
            for version in sorted(MIGRATIONS):
                if version <= current:
                    continue
                for statement in MIGRATIONS[version].split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(f"PRAGMA user_version = {int(version)}")
                current = version
        return current

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self.session() as connection:
            row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.session() as connection:
            connection.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def begin_check(self, started_at: datetime) -> str:
        if started_at.tzinfo is None or started_at.utcoffset() is None:
            raise ValueError("started_at must be timezone-aware")
        run_id = str(uuid4())
        with self.session() as connection:
            connection.execute(
                "INSERT INTO check_runs(run_id, started_at, outcome) VALUES (?, ?, ?)",
                (run_id, started_at.isoformat(), CheckOutcome.RUNNING.value),
            )
        return run_id

    def complete_check(self, run_id: str, result, analysis) -> None:
        from ..updates.intelligence import UpdateAnalysis
        from ..updates.manager import UpdateCheckResult

        if not isinstance(result, UpdateCheckResult) or not isinstance(analysis, UpdateAnalysis):
            raise TypeError("check history requires current result and analysis models")
        from ..core.models import BackendKind

        started_at, finished_at = result.started_at, result.finished_at
        if any(
            not isinstance(value, datetime) or value.utcoffset() is None
            for value in (started_at, finished_at)
        ):
            raise ValueError("check result timestamps must be timezone-aware datetimes")
        if finished_at.astimezone(UTC) < started_at.astimezone(UTC):
            raise ValueError("check result finish timestamp precedes its start timestamp")

        by_source = {}
        for status in result.statuses:
            if status.kind.value in by_source:
                raise ValueError("duplicate source result")
            by_source[status.kind.value] = status
        expected = {kind.value for kind in BackendKind}
        if set(by_source) != expected:
            raise ValueError("results must explicitly include pacman, aur and flatpak")
        if analysis.total_updates != result.total:
            raise ValueError("analysis total does not match result")
        states = {key: status.status for key, status in by_source.items()}
        values = set(states.values())
        outcome = (
            CheckOutcome.SUCCESS
            if values == {SourceStatus.SUCCESS} and not any(s.partial for s in by_source.values())
            else CheckOutcome.FAILED
            if values <= {SourceStatus.FAILED, SourceStatus.UNAVAILABLE}
            else CheckOutcome.PARTIAL
        )
        if sum(s.update_count for s in by_source.values()) != result.total:
            raise ValueError("source update counts do not match result total")
        if any(
            status.update_count != result.count_for(status.kind) for status in by_source.values()
        ):
            raise ValueError("source update counts do not match the updates for each source")
        with self.session() as connection:
            cursor = connection.execute(
                "UPDATE check_runs SET finished_at=?, outcome=?, total_updates=?, "
                "recommendation=?, advisory_coverage=? "
                "WHERE run_id=? AND outcome=? AND started_at=?",
                (
                    finished_at.isoformat(),
                    outcome.value,
                    result.total,
                    analysis.recommendation.value,
                    analysis.advisory_coverage.value,
                    run_id,
                    CheckOutcome.RUNNING.value,
                    started_at.isoformat(),
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError(
                    "unknown or already completed check run, or mismatched start timestamp"
                )
            for status in by_source.values():
                state = status.status
                connection.execute(
                    "INSERT INTO check_sources "
                    "(run_id, source, status, update_count, error, reason) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        status.kind.value,
                        state.value,
                        status.update_count,
                        status.error,
                        status.reason,
                    ),
                )
                for message in status.warnings:
                    connection.execute(
                        "INSERT INTO check_warnings "
                        "(run_id, source, warning_type, message) VALUES (?, ?, ?, ?)",
                        (run_id, status.kind.value, WarningType.BACKEND_WARNING.value, message),
                    )

    def list_check_history(self, limit: int = 100) -> tuple[CheckHistoryEntry, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be positive")
        with self.session() as connection:
            runs = connection.execute(
                "SELECT * FROM check_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
            entries = []
            for run in runs:
                sources = connection.execute(
                    "SELECT * FROM check_sources WHERE run_id=? ORDER BY source", (run["run_id"],)
                ).fetchall()
                warnings = connection.execute(
                    "SELECT * FROM check_warnings WHERE run_id=? ORDER BY warning_id",
                    (run["run_id"],),
                ).fetchall()
                entries.append(
                    CheckHistoryEntry(
                        run["run_id"],
                        run["started_at"],
                        run["finished_at"],
                        CheckOutcome(run["outcome"]),
                        run["total_updates"],
                        run["recommendation"],
                        run["advisory_coverage"],
                        tuple(
                            HistoricalSourceResult(
                                row["source"],
                                SourceStatus(row["status"]),
                                row["update_count"],
                                row["error"],
                                row["reason"],
                            )
                            for row in sources
                        ),
                        tuple(
                            HistoricalWarning(
                                row["source"], WarningType(row["warning_type"]), row["message"]
                            )
                            for row in warnings
                        ),
                    )
                )
        return tuple(entries)

    def initialise(self) -> int:
        """Migrate and stamp the application version. Safe to call repeatedly."""
        version = self.migrate()
        self.set_meta("app_version", __version__)
        return version


def open_default_database() -> Database:
    """Open (and migrate) the database under the XDG data directory."""
    database = Database(database_path())
    database.initialise()
    return database
