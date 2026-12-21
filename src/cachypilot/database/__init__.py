"""SQLite persistence foundation."""

from .store import Database, open_default_database

__all__ = ["Database", "open_default_database"]
