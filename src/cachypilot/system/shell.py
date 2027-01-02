"""Safe subprocess execution.

Every command in CachyPilot goes through this module. Arguments are always an
argv sequence and ``shell=True`` is never used.
"""

from __future__ import annotations

import locale
import math
import os
import selectors
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Protocol

from ..core.errors import CommandError

DEFAULT_TIMEOUT = 30.0
MAX_OUTPUT_BYTES = 16 * 1024 * 1024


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
    """Runs argv commands with bounded output and no shell."""

    def run(self, argv: Sequence[str], *, timeout: float | None = DEFAULT_TIMEOUT) -> CommandResult:
        normalised = validate_argv(argv)
        if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
            raise ValueError("timeout must be finite and non-negative")
        try:
            with subprocess.Popen(
                list(normalised),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                start_new_session=True,
            ) as process:
                try:
                    returncode, stdout, stderr = _read_output(process, timeout)
                except BaseException:
                    # Queries can invoke helpers of their own. Stop the entire owned group.
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    raise
        except (OSError, subprocess.SubprocessError) as exc:
            raise CommandError(f"failed to run {normalised[0]!r}: {exc}") from exc
        return CommandResult(
            argv=normalised,
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
        )


def _read_output(process: subprocess.Popen[bytes], timeout: float | None) -> tuple[int, str, str]:
    deadline = None if timeout is None else time.monotonic() + timeout
    assert process.stdout is not None and process.stderr is not None
    stdout, stderr = bytearray(), bytearray()
    remaining_bytes = MAX_OUTPUT_BYTES

    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, stdout)
        selector.register(process.stderr, selectors.EVENT_READ, stderr)
        while selector.get_map():
            remaining_time = None if deadline is None else deadline - time.monotonic()
            if remaining_time is not None and remaining_time <= 0:
                raise subprocess.TimeoutExpired(process.args, timeout)
            ready = selector.select(remaining_time)
            if not ready:
                raise subprocess.TimeoutExpired(process.args, timeout)
            for key, _ in ready:
                chunk = os.read(key.fd, min(64 * 1024, remaining_bytes + 1))
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                remaining_bytes -= len(chunk)
                if remaining_bytes < 0:
                    raise CommandError(
                        f"{process.args[0]!r} exceeded the {MAX_OUTPUT_BYTES}-byte output limit"
                    )
                key.data.extend(chunk)

    returncode = process.wait(
        timeout=None if deadline is None else max(0.0, deadline - time.monotonic())
    )
    encoding = "utf-8" if sys.flags.utf8_mode else locale.getencoding()
    return (
        returncode,
        stdout.decode(encoding, errors="replace").replace("\r\n", "\n").replace("\r", "\n"),
        stderr.decode(encoding, errors="replace").replace("\r\n", "\n").replace("\r", "\n"),
    )


def run_command(
    argv: Sequence[str],
    *,
    timeout: float | None = DEFAULT_TIMEOUT,
    runner: CommandRunner | None = None,
) -> CommandResult:
    """Convenience wrapper using the real subprocess runner by default."""
    return (runner or SubprocessCommandRunner()).run(argv, timeout=timeout)
