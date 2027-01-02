"""Tests for host inspection and the startup banner."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cachypilot import __version__
from cachypilot.cli import format_banner
from cachypilot.system.info import (
    SystemInfo,
    detect_system_info,
    is_running_as_root,
    parse_os_release,
)

OS_RELEASE = """\
NAME="CachyOS Linux"
PRETTY_NAME="CachyOS"
ID=cachyos
ID_LIKE=arch
VERSION_ID="rolling"
"""


def fake_uname(release: str = "6.17.0-3-cachyos", machine: str = "x86_64") -> os.uname_result:
    return os.uname_result(("Linux", "cachybox", release, "#1 SMP PREEMPT_DYNAMIC", machine))


def write_os_release(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "os-release"
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_os_release_strips_quotes_and_comments() -> None:
    values = parse_os_release('# a comment\nNAME="CachyOS Linux"\nID=cachyos\n\n')
    assert values["NAME"] == "CachyOS Linux"
    assert values["ID"] == "cachyos"
    assert "# a comment" not in values


def test_detect_system_info_reads_kernel_and_distro(tmp_path: Path) -> None:
    info = detect_system_info(
        os_release_path=write_os_release(tmp_path, OS_RELEASE),
        uname=fake_uname(),
    )
    assert info.kernel == "6.17.0-3-cachyos"
    assert info.hostname == "cachybox"
    assert info.architecture == "x86_64"
    assert info.distro_name == "CachyOS"
    assert info.distro_id == "cachyos"
    assert info.distro_version == "rolling"
    assert info.distro_label == "CachyOS rolling"


def test_detect_system_info_falls_back_when_os_release_missing(tmp_path: Path) -> None:
    info = detect_system_info(
        os_release_path=tmp_path / "does-not-exist",
        uname=fake_uname(machine="aarch64"),
    )
    assert info.distro_name == "Unknown"
    assert info.distro_label == "Unknown"
    assert info.architecture == "aarch64"


def test_detect_system_info_falls_back_when_os_release_is_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "os-release"
    path.write_bytes(b"NAME=\xff\xfe\n")
    info = detect_system_info(os_release_path=path, uname=fake_uname())
    assert info.distro_name == "Unknown"
    assert info.distro_label == "Unknown"
    assert info.distro_id == ""


def test_detect_system_info_without_a_version_uses_name_only(tmp_path: Path) -> None:
    info = detect_system_info(
        os_release_path=write_os_release(tmp_path, 'NAME="Arch Linux"\nID=arch\n'),
        uname=fake_uname(),
    )
    assert info.distro_label == "Arch Linux"


@pytest.mark.parametrize(("euid", "expected"), [(0, True), (1000, False)])
def test_is_running_as_root(euid: int, expected: bool) -> None:
    assert is_running_as_root(lambda: euid) is expected


def test_banner_contains_identity_and_version() -> None:
    info = SystemInfo(
        kernel="6.17.0",
        hostname="cachybox",
        architecture="x86_64",
        distro_name="CachyOS",
        distro_version="rolling",
    )
    banner = format_banner(info)
    assert "CachyPilot".center(24) in banner
    assert f"Version: {__version__}" in banner
    assert "Kernel: 6.17.0" in banner
    assert "Hostname: cachybox" in banner
    assert "Architecture: x86_64" in banner


@pytest.mark.parametrize(
    ("etc_error", "expected", "expected_reads"),
    [
        (FileNotFoundError, "CachyOS", ["/etc/os-release", "/usr/lib/os-release"]),
        (PermissionError, "Unknown", ["/etc/os-release"]),
        (None, "Local distro", ["/etc/os-release"]),
    ],
)
def test_system_os_release_lookup(
    monkeypatch: pytest.MonkeyPatch,
    etc_error: type[OSError] | None,
    expected: str,
    expected_reads: list[str],
) -> None:
    reads: list[str] = []

    def read_text(path: Path, *, encoding: str) -> str:
        assert encoding == "utf-8"
        reads.append(str(path))
        if path == Path("/etc/os-release"):
            if etc_error is not None:
                raise etc_error
            return 'PRETTY_NAME="Local distro"\n'
        assert path == Path("/usr/lib/os-release")
        return OS_RELEASE

    monkeypatch.setattr(Path, "read_text", read_text)
    info = detect_system_info(uname=fake_uname())

    assert info.distro_name == expected
    assert reads == expected_reads
