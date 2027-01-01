"""Application directories honor the XDG absolute-path requirement."""

from pathlib import Path

import pytest

from cachypilot.config import cache_dir, config_dir, data_dir, database_path


@pytest.mark.parametrize("value", ["relative/path", "~/custom", ""])
def test_invalid_xdg_paths_use_home_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(name, value)

    assert config_dir() == tmp_path / ".config/cachypilot"
    assert data_dir() == tmp_path / ".local/share/cachypilot"
    assert cache_dir() == tmp_path / ".cache/cachypilot"
    assert database_path() == tmp_path / ".local/share/cachypilot/cachypilot.db"
