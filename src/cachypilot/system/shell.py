"""Safe subprocess execution.

Every command in CachyPilot goes through this module. Arguments are always an
argv sequence and ``shell=True`` is never used.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from ..core.errors import CommandError

DEFAULT_TIMEOUT = 30.0


@dataclass(frozen=True, slots=True)
class CommandResult:
    """Outcome of a finished command."""

    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class CommandRunner(Protocol):
    """Minimal runner interface so tests and the GUI never need real binaries."""

    def run(self, argv: Sequence[str], *, timeout: float | None = DEFAULT_TIMEOUT) -> CommandResult:
        """Execute ``argv`` and return the captured result."""


def validate_argv(argv: Sequence[str]) -> tuple[str, ...]:
    """Normalise ``argv`` and reject anything that could be interpreted by a shell."""
    if isinstance(argv, (str, bytes)):
        raise TypeError("argv must be a sequence of arguments, not a string")
    normalised = tuple(argv)
    if not normalised:
        raise ValueError("argv must not be empty")
    for argument in normalised:
        if not isinstance(argument, str):
            raise TypeError(f"argv entries must be str, got {type(argument).__name__}")
        if "\x00" in argument:
            raise ValueError("argv entries must not contain NUL bytes")
    return normalised


class SubprocessCommandRunner:
    """Runs commands with ``subprocess.run``, never through a shell."""

    def run(self, argv: Sequence[str], *, timeout: float | None = DEFAULT_TIMEOUT) -> CommandResult:
        normalised = validate_argv(argv)
        try:
            completed = subprocess.run(
                list(normalised),
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout,
                check=False,
                shell=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise CommandError(f"failed to run {normalised[0]!r}: {exc}") from exc
        return CommandResult(
            argv=normalised,
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )


def run_command(
    argv: Sequence[str],
    *,
    timeout: float | None = DEFAULT_TIMEOUT,
    runner: CommandRunner | None = None,
) -> CommandResult:
    """Convenience wrapper using the real subprocess runner by default."""
    return (runner or SubprocessCommandRunner()).run(argv, timeout=timeout)
