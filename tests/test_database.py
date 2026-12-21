"""Minimal SQLite storage tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from cachypilot.config import cache_dir, config_dir, data_dir, database_path
from cachypilot.database.store import LATEST_VERSION, Database


def test_migrate_creates_schema(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    assert db.schema_version() == 0
    assert db.migrate() == LATEST_VERSION
    assert db.schema_version() == LATEST_VERSION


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
