"""Update detection parsing and backend query behaviour (mocked subprocesses)."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from cachypilot.backends.aur import (
    AurBackend,
    parse_paru_upgrades,
    parse_yay_upgrades,
)
from cachypilot.backends.flatpak import (
    FlatpakBackend,
    normalize_flatpak_ref,
    parse_flatpak_installed,
    parse_flatpak_updates,
)
from cachypilot.backends.pacman import PacmanBackend, parse_checkupdates_output
from cachypilot.core.errors import (
    CommandError,
    UpdateCheckError,
    UpdateParseError,
    UpdateToolUnavailableError,
)
from cachypilot.core.models import BackendKind, Update
from cachypilot.system.shell import CommandResult
from cachypilot.updates import Recommendation, UpdateManager, analyse_updates
from fakes import FakeRunner, make_which

CHECKUPDATES = "/usr/bin/checkupdates"
CHECKUPDATES_OUTPUT = """\
appstream 1.2.3-1.1 -> 1.2.4-1.1
bash 5.3.003-1 -> 5.3.004-1
vlc 3.0.21-4 -> 3.0.22-1
"""


class RaisingRunner:
    """Runner whose invocations always fail before starting a subprocess."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls: list[tuple[str, ...]] = []

    def run(self, argv: Sequence[str], *, timeout: float | None = 30) -> CommandResult:
        self.calls.append(tuple(argv))
        raise self.error


# --------------------------------------------------------------------- pacman


class TestCheckupdatesParsing:
    def test_parses_name_installed_and_available(self) -> None:
        updates = parse_checkupdates_output(CHECKUPDATES_OUTPUT)
        assert updates == [
            Update("appstream", "appstream", "1.2.3-1.1", "1.2.4-1.1", BackendKind.PACMAN),
            Update("bash", "bash", "5.3.003-1", "5.3.004-1", BackendKind.PACMAN),
            Update("vlc", "vlc", "3.0.21-4", "3.0.22-1", BackendKind.PACMAN),
        ]

    def test_empty_output_means_no_updates(self) -> None:
        assert parse_checkupdates_output("") == []
        assert parse_checkupdates_output("\n\n") == []

    def test_ansi_colour_is_stripped(self) -> None:
        output = "\x1b[1;31mbash\x1b[0m 5.3.003-1 -> \x1b[1;32m5.3.004-1\x1b[0m\n"
        assert parse_checkupdates_output(output) == [
            Update("bash", "bash", "5.3.003-1", "5.3.004-1", BackendKind.PACMAN)
        ]

    @pytest.mark.parametrize(
        "output",
        [
            "this is not checkupdates output\n",
            "bash 5.3.003-1\n",
            "bash 5.3.003-1 => 5.3.004-1\n",
            "bash 5.3.003-1 -> 5.3.004-1 extra\n",
        ],
    )
    def test_malformed_output_raises(self, output: str) -> None:
        with pytest.raises(UpdateParseError):
            parse_checkupdates_output(output)


class TestPacmanUpdateDetection:
    def backend(self, runner, available: bool = True) -> PacmanBackend:
        return PacmanBackend(
            runner=runner,
            which=make_which(["checkupdates"] if available else []),
        )

    def test_missing_checkupdates_is_reported_gracefully(self, fake_runner: FakeRunner) -> None:
        backend = PacmanBackend(runner=fake_runner, which=make_which(["pacman"]))
        with pytest.raises(UpdateToolUnavailableError, match="checkupdates"):
            backend.list_updates()
        assert fake_runner.calls == []

    def test_runs_only_checkupdates(self, fake_runner: FakeRunner) -> None:
        fake_runner.add([CHECKUPDATES], stdout=CHECKUPDATES_OUTPUT)
        backend = self.backend(fake_runner)

        updates = backend.list_updates()

        assert len(updates) == 3
        assert fake_runner.calls == [(CHECKUPDATES,)]
        for call in fake_runner.calls:
            for forbidden in ("-Sy", "-Syu", "-S", "-Qu", "--noconfirm"):
                assert forbidden not in call

    def test_exit_code_2_means_no_updates(self, fake_runner: FakeRunner) -> None:
        fake_runner.add([CHECKUPDATES], returncode=2)
        assert self.backend(fake_runner).list_updates() == []

    def test_nonzero_exit_code_is_an_error(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(
            [CHECKUPDATES],
            stderr="Cannot fetch updates",
            returncode=1,
        )
        with pytest.raises(UpdateCheckError, match="Cannot fetch updates"):
            self.backend(fake_runner).list_updates()

    def test_timeout_is_reported(self) -> None:
        runner = RaisingRunner(CommandError("Command timed out after 120 seconds"))
        with pytest.raises(UpdateCheckError, match="timed out"):
            self.backend(runner).list_updates()

    def test_conflicting_versions_for_same_package_are_rejected(
        self, fake_runner: FakeRunner
    ) -> None:
        fake_runner.add([CHECKUPDATES], stdout="bash 1 -> 2\nbash 1 -> 3\n")

        with pytest.raises(UpdateParseError, match=r"conflicting.*bash"):
            self.backend(fake_runner).list_updates()

    def test_malformed_stdout_is_reported(self, fake_runner: FakeRunner) -> None:
        fake_runner.add([CHECKUPDATES], stdout="not a real line\n")
        with pytest.raises(UpdateParseError):
            self.backend(fake_runner).list_updates()


# ------------------------------------------------------------------------ AUR


class TestAurParsing:
    def test_parse_yay_upgrades(self) -> None:
        output = "spotify 1.2.63-1 -> 1.2.64-1\nyay-bin 13.1.0-1 -> 13.2.0-1\n"
        assert parse_yay_upgrades(output) == [
            Update("spotify", "spotify", "1.2.63-1", "1.2.64-1", BackendKind.AUR, "AUR"),
            Update("yay-bin", "yay-bin", "13.1.0-1", "13.2.0-1", BackendKind.AUR, "AUR"),
        ]

    def test_parse_yay_upgrades_empty(self) -> None:
        assert parse_yay_upgrades("") == []

    def test_parse_paru_upgrades_including_ignored_marker(self) -> None:
        output = (
            "spotify 1.2.63-1 -> 1.2.64-1\nlinux-zen-git 6.17.r1-1 -> latest-commit [ignored]\n"
        )
        assert parse_paru_upgrades(output) == [
            Update("spotify", "spotify", "1.2.63-1", "1.2.64-1", BackendKind.AUR, "AUR"),
            Update(
                "linux-zen-git",
                "linux-zen-git",
                "6.17.r1-1",
                "latest-commit",
                BackendKind.AUR,
                "AUR",
                ignored=True,
            ),
        ]

    def test_yay_age_badges_are_accepted(self) -> None:
        # yay v13 appends [Xd]/[XhYm]/[Xm] age badges derived from LastModified.
        output = (
            "spotify 1.2.63-1 -> 1.2.64-1 [2d]\n"
            "some-git 1.0.r1-1 -> 1.0.r2-1 [3h38m]\n"
            "fresh-bin 0.1-1 -> 0.2-1 [45m]\n"
            "brand-new 1-1 -> 2-1 [0m]\n"
        )
        assert [u.available_version for u in parse_yay_upgrades(output)] == [
            "1.2.64-1",
            "1.0.r2-1",
            "0.2-1",
            "2-1",
        ]

    def test_yay_age_badge_with_colour_and_ignored_marker(self) -> None:
        output = (
            "\x1b[1mspotify\x1b[0m \x1b[31m1.2.63-1\x1b[0m -> "
            "\x1b[32m1.2.64-1\x1b[0m \x1b[36m[2d]\x1b[0m\n"
            "ignored-pkg 1-1 -> 2-1 [ignored]\n"
        )
        updates = parse_yay_upgrades(output)
        assert updates[0] == Update(
            "spotify", "spotify", "1.2.63-1", "1.2.64-1", BackendKind.AUR, "AUR"
        )
        assert updates[1].ignored is True

    def test_unusual_arch_version_strings(self) -> None:
        output = (
            "sonarr-bin 4.0.0.1-1 -> 4.0.0.2-1\n"
            "electron 1:38.0.0-1 -> 1:38.1.0-1\n"
            "foo-git 1.0.r10.gabc1234-1 -> 1.0.r11.gdef5678-1 [4d2h]\n"
            "bar 2.0.0~alpha7-3 -> 2.0.0~beta1-1\n"
            "baz 1.2.3+git20250101-1 -> 1.2.3+git20250202-1 [2d]\n"
            "qux-bin 1.0_1-1 -> 1.0_2-1\n"
        )
        updates = parse_yay_upgrades(output)
        assert [u.installed_version for u in updates] == [
            "4.0.0.1-1",
            "1:38.0.0-1",
            "1.0.r10.gabc1234-1",
            "2.0.0~alpha7-3",
            "1.2.3+git20250101-1",
            "1.0_1-1",
        ]
        assert [u.available_version for u in updates] == [
            "4.0.0.2-1",
            "1:38.1.0-1",
            "1.0.r11.gdef5678-1",
            "2.0.0~beta1-1",
            "1.2.3+git20250202-1",
            "1.0_2-1",
        ]

    def test_paru_ignored_and_devel_output(self) -> None:
        output = (
            "spotify 1.2.63-1 -> 1.2.64-1\n"
            "foo-git 1.0.r10-1 -> latest-commit\n"
            "linux-zen-git 6.17.r1-1 -> latest-commit [ignored]\n"
        )
        updates = parse_paru_upgrades(output)
        assert [u.ignored for u in updates] == [False, False, True]
        assert updates[1].available_version == "latest-commit"

    @pytest.mark.parametrize(
        "output",
        [
            "garbage line\n",
            "spotify 1.2.63-1\n",
            "spotify 1.2.63-1 ->\n",
            "spotify 1.2.63-1 -> 1.2.64-1 [bogus]\n",
            "spotify 1.2.63-1 -> 1.2.64-1 [2d\n",
        ],
    )
    def test_malformed_aur_output_raises(self, output: str) -> None:
        with pytest.raises(UpdateParseError):
            parse_yay_upgrades(output)

    def test_malformed_paru_output_raises(self) -> None:
        with pytest.raises(UpdateParseError):
            parse_paru_upgrades("spotify 1.2.63-1 -> 1.2.64-1 rejected\n")

    def test_ansi_is_stripped(self) -> None:
        output = "\x1b[1mspotify\x1b[0m \x1b[33m1.2.63-1\x1b[0m -> \x1b[32m1.2.64-1\x1b[0m\n"
        assert parse_yay_upgrades(output) == [
            Update("spotify", "spotify", "1.2.63-1", "1.2.64-1", BackendKind.AUR, "AUR")
        ]


class TestAurUpdateDetection:
    def test_yay_uses_qua_and_yay_parser(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(
            ["/usr/bin/yay", "-Qua"],
            stdout="spotify 1.2.63-1 -> 1.2.64-1\n",
        )
        backend = AurBackend(runner=fake_runner, which=make_which(["yay"]))

        updates = backend.list_updates()

        assert updates == [
            Update("spotify", "spotify", "1.2.63-1", "1.2.64-1", BackendKind.AUR, "AUR")
        ]
        assert fake_runner.calls == [("/usr/bin/yay", "-Qua")]

    def test_paru_uses_qua_and_paru_parser(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(
            ["/usr/bin/paru", "-Qua"],
            stdout="spotify 1.2.63-1 -> 1.2.64-1 [ignored]\n",
        )
        backend = AurBackend(runner=fake_runner, which=make_which(["paru"]))

        updates = backend.list_updates()

        assert updates == [
            Update(
                "spotify",
                "spotify",
                "1.2.63-1",
                "1.2.64-1",
                BackendKind.AUR,
                "AUR",
                ignored=True,
            )
        ]
        assert fake_runner.calls == [("/usr/bin/paru", "-Qua")]

    @pytest.mark.parametrize("helper", ["yay", "paru"])
    def test_exit_code_1_with_no_output_means_no_updates(
        self, fake_runner: FakeRunner, helper: str
    ) -> None:
        fake_runner.add([f"/usr/bin/{helper}", "-Qua"], returncode=1)
        backend = AurBackend(runner=fake_runner, which=make_which([helper]))
        assert backend.list_updates() == []

    @pytest.mark.parametrize("stdout", ["", "spotify 1.2.63-1 -> 1.2.64-1\n"])
    def test_exit_code_1_with_error_message_is_an_error(
        self, fake_runner: FakeRunner, stdout: str
    ) -> None:
        fake_runner.add(
            ["/usr/bin/yay", "-Qua"],
            stdout=stdout,
            stderr="error: failed to query AUR",
            returncode=1,
        )
        backend = AurBackend(runner=fake_runner, which=make_which(["yay"]))
        with pytest.raises(UpdateCheckError, match="failed to query AUR"):
            backend.list_updates()

    def test_nonzero_exit_code_is_an_error(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(
            ["/usr/bin/paru", "-Qua"],
            stderr="RPC error",
            returncode=2,
        )
        backend = AurBackend(runner=fake_runner, which=make_which(["paru"]))
        with pytest.raises(UpdateCheckError, match="RPC error"):
            backend.list_updates()

    def test_missing_helper_is_reported_gracefully(self, fake_runner: FakeRunner) -> None:
        backend = AurBackend(runner=fake_runner, which=make_which([]))
        with pytest.raises(UpdateToolUnavailableError, match="no AUR helper"):
            backend.list_updates()
        assert fake_runner.calls == []

    def test_timeout_is_reported(self) -> None:
        runner = RaisingRunner(CommandError("Command timed out after 60 seconds"))
        backend = AurBackend(helper="yay", runner=runner, which=make_which(["yay"]))
        with pytest.raises(UpdateCheckError, match="timed out"):
            backend.list_updates()

    def test_never_uses_mutating_helper_flags(self, fake_runner: FakeRunner) -> None:
        fake_runner.add(["/usr/bin/yay", "-Qua"], stdout="spotify 1.2.63-1 -> 1.2.64-1\n")
        AurBackend(runner=fake_runner, which=make_which(["yay"])).list_updates()
        for call in fake_runner.calls:
            for forbidden in ("-S", "-Syu", "-U", "--upgrade", "--noconfirm", "--sudoloop"):
                assert forbidden not in call


# -------------------------------------------------------------------- Flatpak

FLATPAK = "/usr/bin/flatpak"
FLATPAK_UPDATE_COLUMNS = "ref,application,name,version,origin"
FLATPAK_INSTALLED_COLUMNS = "ref,version"


def register_flatpak(
    runner: FakeRunner,
    installation: str,
    *,
    installed: str = "",
    updates: str = "",
    installed_rc: int = 0,
    updates_rc: int = 0,
    installed_err: str = "",
    updates_err: str = "",
) -> None:
    flag = f"--{installation}"
    runner.add(
        [FLATPAK, "list", flag, f"--columns={FLATPAK_INSTALLED_COLUMNS}"],
        stdout=installed,
        stderr=installed_err,
        returncode=installed_rc,
    )
    runner.add(
        [FLATPAK, "remote-ls", flag, "--updates", f"--columns={FLATPAK_UPDATE_COLUMNS}"],
        stdout=updates,
        stderr=updates_err,
        returncode=updates_rc,
    )


class TestFlatpakParsing:
    def test_normalizes_refs(self) -> None:
        assert normalize_flatpak_ref("app/org.gimp.GIMP/x86_64/stable") == (
            "org.gimp.GIMP/x86_64/stable"
        )
        assert normalize_flatpak_ref("runtime/org.kde.Platform/x86_64/6.8") == (
            "org.kde.Platform/x86_64/6.8"
        )
        assert normalize_flatpak_ref("org.gimp.GIMP/x86_64/stable") == (
            "org.gimp.GIMP/x86_64/stable"
        )

    def test_parses_installed_versions(self) -> None:
        output = "org.gimp.GIMP/x86_64/stable\t2.10.38\norg.freedesktop.Platform/x86_64/25.08\t\n"
        assert parse_flatpak_installed(output) == {
            "org.gimp.GIMP/x86_64/stable": "2.10.38",
            "org.freedesktop.Platform/x86_64/25.08": "",
        }

    def test_parses_app_and_runtime_updates(self) -> None:
        output = (
            "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n"
            "runtime/org.freedesktop.Platform/x86_64/25.08\t"
            "org.freedesktop.Platform\tFreedesktop Platform\t1.3\tflathub\n"
        )
        installed = {
            "org.gimp.GIMP/x86_64/stable": "2.10.38",
            "org.freedesktop.Platform/x86_64/25.08": "1.2",
        }

        updates = parse_flatpak_updates(output, installed_versions=installed)

        assert updates == [
            Update(
                "org.gimp.GIMP",
                "GIMP",
                "2.10.38",
                "2.10.40",
                BackendKind.FLATPAK,
                "flathub",
            ),
            Update(
                "org.freedesktop.Platform/x86_64/25.08",
                "Freedesktop Platform",
                "1.2",
                "1.3",
                BackendKind.FLATPAK,
                "flathub",
            ),
        ]

    def test_installed_version_is_optional(self) -> None:
        output = "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n"
        updates = parse_flatpak_updates(output, installed_versions={})
        assert updates[0].installed_version == ""

    def test_empty_output_means_no_updates(self) -> None:
        assert parse_flatpak_updates("", installed_versions={}) == []

    @pytest.mark.parametrize(
        "output",
        [
            "garbage\n",
            "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\n",
            "app/\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n",
            "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t\tflathub\n",
            "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\t\n",
            "app/org.gimp.GIMP/x86_64\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n",
            "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\textra\n",
        ],
    )
    def test_malformed_update_output_raises(self, output: str) -> None:
        with pytest.raises(UpdateParseError):
            parse_flatpak_updates(output, installed_versions={})

    def test_malformed_installed_output_raises(self) -> None:
        with pytest.raises(UpdateParseError):
            parse_flatpak_installed("garbage\n")
        with pytest.raises(UpdateParseError):
            parse_flatpak_installed("a/b/c\td\tv\textra\n")


class TestFlatpakUpdateDetection:
    def backend(self, runner, available: bool = True) -> FlatpakBackend:
        return FlatpakBackend(
            runner=runner,
            which=make_which(["flatpak"] if available else []),
        )

    def test_missing_flatpak_is_reported_gracefully(self, fake_runner: FakeRunner) -> None:
        with pytest.raises(UpdateToolUnavailableError, match="flatpak is not installed"):
            self.backend(fake_runner, available=False).list_updates()
        assert fake_runner.calls == []

    def test_missing_flatpak_clears_stale_warnings(self, fake_runner: FakeRunner) -> None:
        available = make_which(["flatpak"])

        def which(name: str) -> str | None:
            return available(name)

        backend = FlatpakBackend(runner=fake_runner, which=which)
        register_flatpak(fake_runner, "system", installed_rc=1, installed_err="system error")
        register_flatpak(
            fake_runner,
            "user",
            installed="org.videolan.VLC/x86_64/stable\t3.0.20\n",
            updates="app/org.videolan.VLC/x86_64/stable\torg.videolan.VLC\tVLC\t3.0.21\tflathub\n",
        )
        backend.list_updates()
        assert backend.last_warnings

        available = make_which([])
        with pytest.raises(UpdateToolUnavailableError, match="flatpak is not installed"):
            backend.list_updates()
        assert backend.last_warnings == ()

    def test_lists_system_and_user_updates(self, fake_runner: FakeRunner) -> None:
        register_flatpak(
            fake_runner,
            "system",
            installed=(
                "org.gimp.GIMP/x86_64/stable\t2.10.38\norg.freedesktop.Platform/x86_64/25.08\t1.2\n"
            ),
            updates=(
                "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n"
                "runtime/org.freedesktop.Platform/x86_64/25.08\t"
                "org.freedesktop.Platform\tFreedesktop Platform\t1.3\tflathub\n"
            ),
        )
        register_flatpak(
            fake_runner,
            "user",
            installed="org.videolan.VLC/x86_64/stable\t3.0.20\n",
            updates="app/org.videolan.VLC/x86_64/stable\torg.videolan.VLC\tVLC\t3.0.21\tflathub\n",
        )

        updates = self.backend(fake_runner).list_updates()

        assert [(u.package_id, u.installed_version, u.available_version) for u in updates] == [
            ("org.gimp.GIMP", "2.10.38", "2.10.40"),
            ("org.freedesktop.Platform/x86_64/25.08", "1.2", "1.3"),
            ("org.videolan.VLC", "3.0.20", "3.0.21"),
        ]
        assert all(u.source is BackendKind.FLATPAK for u in updates)
        assert all(u.repository == "flathub" for u in updates)
        for call in fake_runner.calls:
            assert "update" not in call
            assert "install" not in call
            assert "--noconfirm" not in call

    def test_no_updates(self, fake_runner: FakeRunner) -> None:
        register_flatpak(fake_runner, "system", installed="org.gimp.GIMP/x86_64/stable\t2.10.38\n")
        register_flatpak(fake_runner, "user")
        assert self.backend(fake_runner).list_updates() == []

    def test_same_app_id_across_system_and_user_is_kept_per_scope(
        self, fake_runner: FakeRunner
    ) -> None:
        register_flatpak(
            fake_runner,
            "system",
            installed="org.gimp.GIMP/x86_64/stable\t2.10.38\n",
            updates="app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n",
        )
        register_flatpak(
            fake_runner,
            "user",
            installed="org.gimp.GIMP/x86_64/stable\t2.10.39\n",
            updates="app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n",
        )

        updates = self.backend(fake_runner).list_updates()

        # Same application ID in different installations is two distinct
        # updates with their own installed versions and scope.
        assert len(updates) == 2
        assert [(u.package_id, u.installed_version, u.installation) for u in updates] == [
            ("org.gimp.GIMP", "2.10.38", "system"),
            ("org.gimp.GIMP", "2.10.39", "user"),
        ]
        assert len({u.key for u in updates}) == 2

    def test_same_runtime_ref_across_installations_is_kept_per_scope(
        self, fake_runner: FakeRunner
    ) -> None:
        ref = "org.freedesktop.Platform/x86_64/25.08"
        update_row = (
            f"runtime/{ref}\torg.freedesktop.Platform\tFreedesktop Platform\t1.3\tflathub\n"
        )
        register_flatpak(
            fake_runner,
            "system",
            installed=f"{ref}\t1.2\n",
            updates=update_row,
        )
        register_flatpak(
            fake_runner,
            "user",
            installed=f"{ref}\t1.2\n",
            updates=update_row,
        )

        updates = self.backend(fake_runner).list_updates()

        assert len(updates) == 2
        assert [(u.package_id, u.installation) for u in updates] == [
            (ref, "system"),
            (ref, "user"),
        ]
        assert all(u.installed_version == "1.2" for u in updates)

    def test_conflicting_versions_for_one_ref_preserve_the_other_installation(
        self, fake_runner: FakeRunner
    ) -> None:
        ref = "org.gimp.GIMP/x86_64/stable"
        row = f"app/{ref}\torg.gimp.GIMP\tGIMP\t"
        register_flatpak(
            fake_runner,
            "system",
            installed=f"{ref}\t2.10.38\n",
            updates=row + "2.10.40\tflathub\n" + row + "3.0.0\tflathub\n",
        )
        register_flatpak(
            fake_runner,
            "user",
            installed=f"{ref}\t2.10.39\n",
            updates=row + "2.10.40\tflathub\n",
        )
        backend = self.backend(fake_runner)

        assert [(u.installation, u.available_version) for u in backend.list_updates()] == [
            ("user", "2.10.40")
        ]
        assert any(
            "conflicting" in warning and "--system" in warning for warning in backend.last_warnings
        )

    def test_duplicate_within_installation_fills_missing_installed_version(
        self, fake_runner: FakeRunner
    ) -> None:
        register_flatpak(
            fake_runner,
            "system",
            installed="org.gimp.GIMP/x86_64/stable\t\n",
            updates=(
                "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n"
                "app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n"
            ),
        )
        register_flatpak(fake_runner, "user")

        updates = self.backend(fake_runner).list_updates()

        assert len(updates) == 1
        assert updates[0].installation == "system"

    def test_system_and_user_updates_carry_installation_scope(
        self, fake_runner: FakeRunner
    ) -> None:
        register_flatpak(
            fake_runner,
            "system",
            installed="org.gimp.GIMP/x86_64/stable\t2.10.38\n",
            updates="app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n",
        )
        register_flatpak(
            fake_runner,
            "user",
            installed="org.videolan.VLC/x86_64/stable\t3.0.20\n",
            updates="app/org.videolan.VLC/x86_64/stable\torg.videolan.VLC\tVLC\t3.0.21\tflathub\n",
        )
        updates = self.backend(fake_runner).list_updates()
        assert [(u.package_id, u.installation) for u in updates] == [
            ("org.gimp.GIMP", "system"),
            ("org.videolan.VLC", "user"),
        ]

    def test_version_matching_is_per_installation(self, fake_runner: FakeRunner) -> None:
        register_flatpak(
            fake_runner,
            "system",
            installed="org.gimp.GIMP/x86_64/stable\t2.10.38\n",
            updates="app/org.gimp.GIMP/x86_64/stable\torg.gimp.GIMP\tGIMP\t2.10.40\tflathub\n",
        )
        register_flatpak(
            fake_runner,
            "user",
            installed="org.videolan.VLC/x86_64/stable\t3.0.20\n",
            updates="app/org.videolan.VLC/x86_64/stable\torg.videolan.VLC\tVLC\t3.0.21\tflathub\n",
        )

        updates = self.backend(fake_runner).list_updates()

        assert [(u.package_id, u.installed_version) for u in updates] == [
            ("org.gimp.GIMP", "2.10.38"),
            ("org.videolan.VLC", "3.0.20"),
        ]

    def test_one_failing_installation_does_not_hide_the_other(
        self, fake_runner: FakeRunner
    ) -> None:
        register_flatpak(fake_runner, "system", installed_rc=1, installed_err="system error")
        register_flatpak(
            fake_runner,
            "user",
            installed="org.videolan.VLC/x86_64/stable\t3.0.20\n",
            updates="app/org.videolan.VLC/x86_64/stable\torg.videolan.VLC\tVLC\t3.0.21\tflathub\n",
        )
        backend = self.backend(fake_runner)
        result = UpdateManager([backend]).check_updates()
        assert [u.package_id for u in result.updates] == ["org.videolan.VLC"]
        analysis = analyse_updates(result)
        assert analysis.recommendation is Recommendation.REVIEW_RECOMMENDED
        assert "flatpak" in analysis.explanation
        assert "may be missing" in analysis.explanation
        # A partial installation failure must remain visible as a warning.
        assert any("flatpak list --system failed" in warning for warning in backend.last_warnings)

    def test_all_installations_failing_raises(self, fake_runner: FakeRunner) -> None:
        register_flatpak(fake_runner, "system", updates_rc=1, updates_err="system boom")
        register_flatpak(fake_runner, "user", installed_rc=1, installed_err="user boom")
        with pytest.raises(UpdateCheckError, match="boom"):
            self.backend(fake_runner).list_updates()

    @pytest.mark.parametrize(
        "output",
        [
            "garbage\n",
            "app/org.gimp.GIMP/x86_64/stable\torg.videolan.VLC\tGIMP\t2.10.40\tflathub\n",
        ],
    )
    def test_malformed_output_is_reported(self, fake_runner: FakeRunner, output: str) -> None:
        register_flatpak(
            fake_runner,
            "system",
            installed="org.gimp.GIMP/x86_64/stable\t2.10.38\n",
            updates=output,
        )
        register_flatpak(fake_runner, "user")
        with pytest.raises(UpdateCheckError, match="unexpected flatpak"):
            self.backend(fake_runner).list_updates()

    def test_timeout_is_reported(self) -> None:
        runner = RaisingRunner(CommandError("Command timed out after 60 seconds"))
        with pytest.raises(UpdateCheckError, match="timed out"):
            self.backend(runner).list_updates()
