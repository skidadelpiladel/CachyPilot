"""Deterministic fakes for backend and command tests."""

from __future__ import annotations

from collections.abc import Sequence

from cachypilot.system.shell import CommandResult


class FakeRunner:
    """Command runner with canned responses that records every argv."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self._responses: dict[tuple[str, ...], CommandResult] = {}

    def add(
        self,
        argv: Sequence[str],
        *,
        stdout: str = "",
        stderr: str = "",
        returncode: int = 0,
    ) -> FakeRunner:
        normalised = tuple(argv)
        self._responses[normalised] = CommandResult(
            argv=normalised,
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
        )
        return self

    def run(self, argv: Sequence[str], *, timeout: float | None = 30) -> CommandResult:
        normalised = tuple(argv)
        self.calls.append(normalised)
        try:
            return self._responses[normalised]
        except KeyError:
            raise AssertionError(f"unexpected command: {normalised}") from None


def make_which(available: Sequence[str]):
    """Build a ``shutil.which`` replacement from a fixed set of executable names."""

    def which(name: str) -> str | None:
        return f"/usr/bin/{name}" if name in available else None

    return which
