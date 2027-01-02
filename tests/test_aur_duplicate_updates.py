"""Conflicting duplicate rows from supported AUR helpers."""

import pytest

from cachypilot.backends.aur import AurBackend
from cachypilot.core.errors import UpdateParseError
from fakes import FakeRunner, make_which


@pytest.mark.parametrize("helper", ["paru", "yay"])
@pytest.mark.parametrize("duplicate", ["sample 1 -> 3", "sample 1 -> 2 [ignored]"])
def test_conflicting_duplicate_is_rejected(helper: str, duplicate: str) -> None:
    runner = FakeRunner()
    runner.add([f"/usr/bin/{helper}", "-Qua"], stdout=f"sample 1 -> 2\n{duplicate}\n")
    backend = AurBackend(runner=runner, which=make_which([helper]))

    with pytest.raises(UpdateParseError, match=f"conflicting {helper} rows for 'sample'"):
        backend.list_updates()


@pytest.mark.parametrize("helper", ["paru", "yay"])
def test_identical_duplicate_is_counted_once(helper: str) -> None:
    runner = FakeRunner()
    runner.add([f"/usr/bin/{helper}", "-Qua"], stdout="sample 1 -> 2\nsample 1 -> 2\n")
    backend = AurBackend(runner=runner, which=make_which([helper]))

    assert [update.package_id for update in backend.list_updates()] == ["sample"]
