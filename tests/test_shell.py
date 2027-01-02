"""Tests for the safe subprocess wrapper."""

from __future__ import annotations

import inspect
import os
import signal
import subprocess
import sys
from contextlib import ExitStack
from typing import Any
from unittest.mock import Mock, patch

import pytest

from cachypilot.core.errors import CommandError
from cachypilot.system import shell
from cachypilot.system.shell import (
    CommandResult,
    SubprocessCommandRunner,
    validate_argv,
)


def test_validate_argv_rejects_strings_and_empty_sequences() -> None:
    with pytest.raises(TypeError):
        validate_argv("pacman -Q")
    with pytest.raises(ValueError):
        validate_argv([])
    with pytest.raises(TypeError):
        validate_argv(["pacman", 1])  # type: ignore[list-item]


def test_validate_argv_returns_tuple() -> None:
    assert validate_argv(["echo", "hi"]) == ("echo", "hi")


def test_validate_argv_rejects_nul_bytes() -> None:
    with pytest.raises(ValueError, match="NUL"):
        validate_argv(["echo", "bad\x00arg"])
    with pytest.raises(ValueError, match="NUL"):
        validate_argv(["/usr/bin/pacman\x00"])


def test_real_runner_captures_stdout() -> None:
    result = SubprocessCommandRunner().run([sys.executable, "-c", "print('hello')"], timeout=30)
    assert result.ok
    assert result.stdout.strip() == "hello"
    assert result.argv[0] == sys.executable


def test_real_runner_reports_failure_without_raising() -> None:
    result = SubprocessCommandRunner().run(
        [sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(3)"],
        timeout=30,
    )
    assert result.returncode == 3
    assert "boom" in result.stderr


def test_real_runner_tolerates_non_utf8_output() -> None:
    result = SubprocessCommandRunner().run(
        [
            sys.executable,
            "-c",
            (
                "import sys; sys.stdout.buffer.write(b'ok\\xff\\xfe\\n'); "
                "sys.stderr.buffer.write(b'\\xff')"
            ),
        ],
        timeout=30,
    )
    assert result.ok
    assert result.stdout.startswith("ok")
    assert "\ufffd" in result.stdout
    assert "\ufffd" in result.stderr


def test_real_runner_raises_for_missing_executable() -> None:
    with pytest.raises(CommandError):
        SubprocessCommandRunner().run(["/nonexistent/cachypilot-binary"])


def test_real_runner_reaps_query_that_exceeds_output_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shell, "MAX_OUTPUT_BYTES", 8)
    children: list[subprocess.Popen[bytes]] = []
    launch = subprocess.Popen

    def track_child(argv: list[str], **options: Any) -> subprocess.Popen[bytes]:
        child = launch(argv, **options)
        children.append(child)
        return child

    monkeypatch.setattr(shell.subprocess, "Popen", track_child)
    child_code = "import os, time; os.write(1, b'123456789'); time.sleep(5)"

    with pytest.raises(CommandError, match="8-byte output limit"):
        SubprocessCommandRunner().run([sys.executable, "-c", child_code], timeout=3)

    (child,) = children
    assert child.returncode == -signal.SIGKILL


def test_command_result_ok_property() -> None:
    assert CommandResult(("a",), 0, "", "").ok
    assert not CommandResult(("a",), 1, "", "err").ok


@pytest.mark.parametrize(
    ("stdout", "stderr", "timeout", "error"),
    [
        (b"ok\r\n", b"warn", 30, None),
        (b"abcd", b"efghi", 30, "8-byte output limit"),
        (b"abcdefghi", b"", 30, "8-byte output limit"),
        (b"", b"abcdefghi", 30, "8-byte output limit"),
        (b"", b"", 0, "timed out"),
    ],
)
def test_query_output_and_timeout_limits(
    monkeypatch: pytest.MonkeyPatch,
    stdout: bytes,
    stderr: bytes,
    timeout: float,
    error: str | None,
) -> None:
    monkeypatch.setattr(shell, "MAX_OUTPUT_BYTES", 8)
    with ExitStack() as stack:
        streams = []
        for payload in (stdout, stderr):
            read_fd, write_fd = os.pipe()
            streams.append(stack.enter_context(os.fdopen(read_fd, "rb")))
            with os.fdopen(write_fd, "wb") as writer:
                writer.write(payload)

        launch = stack.enter_context(patch.object(shell.subprocess, "Popen"))
        kill_group = stack.enter_context(patch.object(shell.os, "killpg"))
        process = Mock(stdout=streams[0], stderr=streams[1], args=["query-fixture"], pid=123)
        process.wait.return_value = 0
        launch.return_value.__enter__.return_value = process

        if error is None:
            result = SubprocessCommandRunner().run(process.args, timeout=timeout)
            assert result.stdout == "ok\n"
            assert result.stderr == "warn"
            process.wait.assert_called_once()
            kill_group.assert_not_called()
        else:
            with pytest.raises(CommandError, match=error):
                SubprocessCommandRunner().run(process.args, timeout=timeout)
            kill_group.assert_called_once_with(process.pid, signal.SIGKILL)
        launch.return_value.__exit__.assert_called_once()
        launch.assert_called_once_with(
            process.args,
            stdin=shell.subprocess.DEVNULL,
            stdout=shell.subprocess.PIPE,
            stderr=shell.subprocess.PIPE,
            shell=False,
            start_new_session=True,
        )


def test_shell_module_never_uses_shell_true() -> None:
    import ast

    import cachypilot.system.shell as shell_module

    tree = ast.parse(inspect.getsource(shell_module))
    shell_keywords = [
        keyword
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "shell"
    ]
    assert shell_keywords, "subprocess should pass shell=False explicitly"
    for keyword in shell_keywords:
        assert isinstance(keyword.value, ast.Constant)
        assert keyword.value.value is False


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), -1.0])
def test_invalid_timeout_is_rejected_before_spawn(
    monkeypatch: pytest.MonkeyPatch, timeout: float
) -> None:
    def unexpected_popen(*args: object, **kwargs: object) -> None:
        pytest.fail("invalid timeout reached subprocess.Popen")

    monkeypatch.setattr("cachypilot.system.shell.subprocess.Popen", unexpected_popen)
    with pytest.raises(ValueError, match="timeout must be finite and non-negative"):
        SubprocessCommandRunner().run(["test-command"], timeout=timeout)
