"""Backend behaviour: availability, read-only queries, mutation refusal."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from cachypilot.backends import (
    AurBackend,
    FlatpakBackend,
    PackageBackend,
    PacmanBackend,
    discover_backends,
)
from cachypilot.backends.base import Capability, parse_name_version_lines
from cachypilot.core.errors import (
    BackendMutationNotSupported,
    BackendQueryError,
    BackendUnavailableError,
    CommandError,
)
from cachypilot.core.models import BackendKind, Package
from fakes import FakeRunner, make_which

PACMAN_QN = """\
bash 5.3.003-1
cachyos-kernel 6.17.0-3
vlc 3.0.21-4
"""

PACMAN_QM = """\
spotify 1.2.63-1
skwd-daemon-bin r93.d5f46c4-1
"""

PACMAN_VERSION_OUTPUT = """\
 .--.                  Pacman v7.1.0 - libalpm v16.0.1
/ _.-' .-.  .-.  .-.   Copyright (C) 2006-2025 Pacman Development Team
\\  '-. '-'  '-'  '-'
 '--'
                       This program may be freely redistributed under
                       the terms of the GNU General Public License.
"""


def pacman(fake_runner: FakeRunner, available: bool = True) -> PacmanBackend:
    return PacmanBackend(
        runner=fake_runner,
        which=make_which(["pacman"] if available else []),
    )


def collect_available(backends: Sequence[PackageBackend]) -> list[Package]:
    """Mirror the Packages page: query available backends, skip missing ones."""
    packages: list[Package] = []
    for backend in backends:
        if not backend.is_available() or not backend.supports(Capability.QUERY):
            continue
        packages.extend(backend.list_installed())
    return packages


class TestPacmanBackend:
    def test_unavailable_backend_reports_status(self, fake_runner: FakeRunner) -> None:
        backend = pacman(fake_runner, available=False)
        assert not backend.is_available()
        status = backend.status()
        assert status.kind is BackendKind.PACMAN
        assert status.available is False
        assert status.executable is None
        assert fake_runner.calls == []

    def test_unavailable_backend_refuses_query(self, fake_runner: FakeRunner) -> None:
        with pytest.raises(BackendUnavailableError):
            pacman(fake_runner, available=False).list_installed()

    def test_list_installed_queries_native_packages_only(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/pacman", "-Qn"], stdout=PACMAN_QN)
        packages = pacman(fake_runner).list_installed()

        assert packages == [
            Package("bash", "5.3.003-1", BackendKind.PACMAN),
            Package("cachyos-kernel", "6.17.0-3", BackendKind.PACMAN),
            Package("vlc", "3.0.21-4", BackendKind.PACMAN),
        ]
        assert fake_runner.calls == [("/usr/bin/pacman", "-Qn")]
        # No sync, install, upgrade or remove flags were ever used.
        for call in fake_runner.calls:
            for flag in ("-S", "-Syu", "-R", "--noconfirm"):
                assert flag not in call[1:]

    def test_foreign_packages_are_not_reported_as_repository(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/pacman", "-Qn"], stdout=PACMAN_QN)
        fake_runner.add(["/usr/bin/pacman", "-Qm"], stdout=PACMAN_QM)

        packages = pacman(fake_runner).list_installed()

        names = {package.name for package in packages}
        assert "bash" in names
        assert "spotify" not in names
        assert "skwd-daemon-bin" not in names
        assert all(package.backend is BackendKind.PACMAN for package in packages)
        assert fake_runner.calls == [("/usr/bin/pacman", "-Qn")]

    def test_query_failure_is_reported(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(
            ["/usr/bin/pacman", "-Qn"],
            stderr="error: could not open database",
            returncode=1,
        )
        with pytest.raises(BackendQueryError, match="could not open database"):
            pacman(fake_runner).list_installed()

    def test_command_launch_failure_is_wrapped_as_query_error(self) -> None:
        class FailingRunner:
            def run(self, argv, *, timeout=30):
                raise CommandError("timed out after 30 seconds")

        backend = PacmanBackend(runner=FailingRunner(), which=make_which(["pacman"]))
        with pytest.raises(BackendQueryError, match="timed out after 30 seconds"):
            backend.list_installed()

    def test_status_includes_version(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/pacman", "--version"], stdout=PACMAN_VERSION_OUTPUT)
        status = pacman(fake_runner).status()
        assert status.available is True
        assert status.version == "Pacman v7.1.0"

    def test_version_never_contains_logo(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/pacman", "--version"], stdout=PACMAN_VERSION_OUTPUT)
        version = pacman(fake_runner).version()
        assert version == "Pacman v7.1.0"
        assert ".--." not in (version or "")
        assert "libalpm" not in (version or "")

    @pytest.mark.parametrize(
        "output",
        ["", "garbage output\nno version here\n", "7.1.0 something\n"],
    )
    def test_version_is_none_when_unparseable(self, fake_runner: FakeRunner, output: str) -> None:
        fake_runner.add(["/usr/bin/pacman", "--version"], stdout=output)
        assert pacman(fake_runner).version() is None

    def test_version_is_none_on_failure(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(
            ["/usr/bin/pacman", "--version"],
            stderr="boom",
            returncode=1,
        )
        assert pacman(fake_runner).version() is None

    def test_only_query_capability_is_advertised(self, fake_runner: FakeRunner) -> None:
        backend = pacman(fake_runner)
        assert backend.capabilities() == frozenset({Capability.QUERY})
        for capability in (Capability.INSTALL, Capability.UPGRADE, Capability.REMOVE):
            assert not backend.supports(capability)

    @pytest.mark.parametrize("operation", ["install", "upgrade", "remove"])
    def test_mutations_are_refused(self, fake_runner: FakeRunner, operation: str) -> None:
        backend = pacman(fake_runner)
        with pytest.raises(BackendMutationNotSupported):
            getattr(backend, operation)("some-package")
        assert fake_runner.calls == []


class TestAurBackend:
    def test_prefers_paru_over_yay(self, fake_runner: FakeRunner) -> None:
        backend = AurBackend(runner=fake_runner, which=make_which(["paru", "yay"]))
        assert backend.executable_name == "paru"
        assert backend.status().detail == "using paru"

    def test_falls_back_to_yay(self, fake_runner: FakeRunner) -> None:
        backend = AurBackend(runner=fake_runner, which=make_which(["yay"]))
        assert backend.executable_name == "yay"

    @pytest.mark.parametrize("helper", ["other-helper", "/opt/bin/yay", ""])
    def test_rejects_unsupported_helper_overrides(
        self, fake_runner: FakeRunner, helper: str
    ) -> None:
        with pytest.raises(ValueError, match="paru or yay"):
            AurBackend(helper=helper, runner=fake_runner, which=make_which([helper, "paru"]))
        assert not fake_runner.calls

    def test_explicit_yay_overrides_auto_detection(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/yay", "-Qm"], stdout="spotify 1.2.63-1\n")
        backend = AurBackend(helper="yay", runner=fake_runner, which=make_which(["paru", "yay"]))

        assert backend.list_installed() == [Package("spotify", "1.2.63-1", BackendKind.AUR)]
        assert fake_runner.calls == [("/usr/bin/yay", "-Qm")]

    def test_missing_helper_is_unavailable_with_explanation(self, fake_runner: FakeRunner) -> None:
        backend = AurBackend(runner=fake_runner, which=make_which([]))
        status = backend.status()
        assert status.available is False
        assert "no AUR helper" in status.detail
        with pytest.raises(BackendUnavailableError):
            backend.list_installed()

    def test_lists_foreign_packages(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/paru", "-Qm"], stdout="spotify 1.2.63-1\n")
        backend = AurBackend(runner=fake_runner, which=make_which(["paru"]))
        assert backend.list_installed() == [Package("spotify", "1.2.63-1", BackendKind.AUR)]
        assert fake_runner.calls == [("/usr/bin/paru", "-Qm")]


class TestSourcePartitioning:
    """pacman owns repository packages, AUR owns foreign packages, Flatpak its apps."""

    def test_repository_and_foreign_packages_have_distinct_sources(
        self, fake_runner: FakeRunner
    ) -> None:
        fake_runner.add(["/usr/bin/pacman", "-Qn"], stdout=PACMAN_QN)
        fake_runner.add(["/usr/bin/paru", "-Qm"], stdout=PACMAN_QM)
        backends = discover_backends(runner=fake_runner, which=make_which(["pacman", "paru"]))

        packages = collect_available(backends)
        by_name = {package.name: package for package in packages}

        assert len(by_name) == len(packages), "packages must not be listed twice"
        for name in ("bash", "cachyos-kernel", "vlc"):
            assert by_name[name].backend is BackendKind.PACMAN
        for name in ("spotify", "skwd-daemon-bin"):
            assert by_name[name].backend is BackendKind.AUR
        assert {package.backend for package in packages} == {
            BackendKind.PACMAN,
            BackendKind.AUR,
        }
        assert fake_runner.calls == [
            ("/usr/bin/pacman", "-Qn"),
            ("/usr/bin/paru", "-Qm"),
        ]

    def test_all_three_sources_combine_without_duplicates(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/pacman", "-Qn"], stdout=PACMAN_QN)
        fake_runner.add(["/usr/bin/yay", "-Qm"], stdout=PACMAN_QM)
        fake_runner.add(
            ["/usr/bin/flatpak", "list", "--app", "--columns=application,version"],
            stdout="org.gimp.GIMP\t2.10.38\n",
        )
        backends = discover_backends(
            runner=fake_runner, which=make_which(["pacman", "yay", "flatpak"])
        )

        packages = collect_available(backends)
        names = [package.name for package in packages]

        assert len(names) == len(set(names))
        sources = {package.name: package.backend for package in packages}
        assert sources["bash"] is BackendKind.PACMAN
        assert sources["spotify"] is BackendKind.AUR
        assert sources["org.gimp.GIMP"] is BackendKind.FLATPAK
        assert set(sources.values()) == {
            BackendKind.PACMAN,
            BackendKind.AUR,
            BackendKind.FLATPAK,
        }

    def test_missing_aur_helper_omits_foreign_packages_without_mislabeling(
        self, fake_runner: FakeRunner
    ) -> None:
        fake_runner.add(["/usr/bin/pacman", "-Qn"], stdout=PACMAN_QN)
        backends = discover_backends(runner=fake_runner, which=make_which(["pacman"]))
        aur = next(backend for backend in backends if backend.kind is BackendKind.AUR)
        assert not aur.is_available()
        assert "no AUR helper" in aur.status().detail

        packages = collect_available(backends)

        assert [package.name for package in packages] == [
            "bash",
            "cachyos-kernel",
            "vlc",
        ]
        assert all(package.backend is BackendKind.PACMAN for package in packages)
        assert fake_runner.calls == [("/usr/bin/pacman", "-Qn")]

    def test_missing_aur_helper_does_not_fall_back_to_pacman_full_list(
        self, fake_runner: FakeRunner
    ) -> None:
        # Even if something could answer "pacman -Q", no code path asks for it.
        fake_runner.add(["/usr/bin/pacman", "-Q"], stdout=PACMAN_QN + PACMAN_QM)
        fake_runner.add(["/usr/bin/pacman", "-Qn"], stdout=PACMAN_QN)
        backends = discover_backends(runner=fake_runner, which=make_which(["pacman"]))

        collect_available(backends)

        assert ("/usr/bin/pacman", "-Q") not in fake_runner.calls


class TestFlatpakBackend:
    def test_lists_installed_apps(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(
            ["/usr/bin/flatpak", "list", "--app", "--columns=application,version"],
            stdout="org.gimp.GIMP\t2.10.38\n\norg.videolan.VLC\t3.0.21\n",
        )
        backend = FlatpakBackend(runner=fake_runner, which=make_which(["flatpak"]))
        packages = backend.list_installed()
        assert [(p.name, p.version) for p in packages] == [
            ("org.gimp.GIMP", "2.10.38"),
            ("org.videolan.VLC", "3.0.21"),
        ]
        assert all(p.backend is BackendKind.FLATPAK for p in packages)

    def test_query_only(self, fake_runner: FakeRunner) -> None:
        backend = FlatpakBackend(runner=fake_runner, which=make_which(["flatpak"]))
        assert backend.capabilities() == frozenset({Capability.QUERY})


class TestDiscovery:
    def test_discovers_all_supported_backends(self, fake_runner: FakeRunner) -> None:
        backends = discover_backends(runner=fake_runner, which=make_which([]))
        assert [b.kind for b in backends] == [
            BackendKind.PACMAN,
            BackendKind.AUR,
            BackendKind.FLATPAK,
        ]
        assert not any(b.is_available() for b in backends)

    def test_all_backends_are_query_only(self, fake_runner: FakeRunner) -> None:
        backends = discover_backends(
            runner=fake_runner, which=make_which(["pacman", "paru", "flatpak"])
        )
        for backend in backends:
            assert backend.capabilities() == frozenset({Capability.QUERY})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", []),
        ("\n\n", []),
        ("single-token\n", []),
        (
            "pkg 1.0\nbroken\nother 2.0\n",
            [
                Package("pkg", "1.0", BackendKind.PACMAN),
                Package("other", "2.0", BackendKind.PACMAN),
            ],
        ),
    ],
)
def test_parse_name_version_lines(text: str, expected: list[Package]) -> None:
    assert parse_name_version_lines(text, BackendKind.PACMAN) == expected
