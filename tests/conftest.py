"""Shared test fixtures."""

from __future__ import annotations

import pytest

from fakes import FakeRunner, make_which


@pytest.fixture
def fake_runner() -> FakeRunner:
    return FakeRunner()


@pytest.fixture
def which_factory():
    return make_which
