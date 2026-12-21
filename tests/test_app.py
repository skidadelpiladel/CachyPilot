"""Application bootstrap safety tests."""

from __future__ import annotations

import pytest

from cachypilot import app as app_module
from cachypilot.core.errors import RootExecutionError


def test_create_application_refuses_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "is_running_as_root", lambda: True)
    with pytest.raises(RootExecutionError):
        app_module.create_application([])


def test_main_reports_root_refusal(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(app_module, "is_running_as_root", lambda: True)
    assert app_module.main([]) == 1
    assert "must not run as root" in capsys.readouterr().err
