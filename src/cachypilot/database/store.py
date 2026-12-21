"""Minimal SQLite storage.

The foundation is deliberately small: a versioned schema and a key/value
metadata table. No audit or history tables yet.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .. import __version__
from ..config import database_path

# version -> SQL script. Append new versions instead of editing old ones.
MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
}

LATEST_VERSION = max(MIGRATIONS)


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
