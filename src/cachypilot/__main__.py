"""Allow ``python -m cachypilot`` to start the application."""

from __future__ import annotations

from .app import main

if __name__ == "__main__":
    raise SystemExit(main())
