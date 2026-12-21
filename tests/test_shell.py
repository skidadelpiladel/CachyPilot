"""Tests for the safe subprocess wrapper."""

from __future__ import annotations

import inspect
import sys

import pytest

from cachypilot.core.errors import CommandError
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


def test_command_result_ok_property() -> None:
    assert CommandResult(("a",), 0, "", "").ok
    assert not CommandResult(("a",), 1, "", "err").ok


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
    assert shell_keywords, "subprocess.run should pass shell=False explicitly"
    for keyword in shell_keywords:
        assert isinstance(keyword.value, ast.Constant)
        assert keyword.value.value is False
