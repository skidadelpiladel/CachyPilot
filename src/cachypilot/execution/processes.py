"""Read-only detection of conflicting package-manager activity.

The inspector never runs a command. It reads process information from ``/proc``
and checks the standard pacman database lock path, which makes it usable by an
unprivileged process. Inspection failures are reported explicitly rather than
being treated as "no conflicts". This is a best-effort snapshot only and is
not sufficient as the atomic locking/conflict check for a future privileged
executor.
"""

from __future__ import annotations

import os
from pathlib import Path

from .models import ProcessInspection

CONFLICTING_PROCESS_NAMES: frozenset[str] = frozenset(
    {
        "pacman",
        "yay",
        "paru",
        "flatpak",
        "flatpak-system-helper",
        "packagekitd",
        "pamac-daemon",
    }
)
# Linux truncates comm to 15 characters. Map the truncated form back to the
# full name so long process names are not silently missed when cmdline and exe
# are unavailable.
COMM_MAX_LENGTH = 15
_TRUNCATED_COMM_NAMES: dict[str, str] = {
    name[:COMM_MAX_LENGTH]: name
    for name in CONFLICTING_PROCESS_NAMES
    if len(name) > COMM_MAX_LENGTH
}
DEFAULT_LOCK_FILES: tuple[Path, ...] = (Path("/var/lib/pacman/db.lck"),)


class ProcProcessInspector:
    """Inspect ``/proc`` for active package managers and pacman's db lock."""

    def __init__(
        self,
        *,
        proc_root: Path = Path("/proc"),
        lock_files: tuple[Path, ...] = DEFAULT_LOCK_FILES,
    ) -> None:
        self._proc_root = proc_root
        self._lock_files = lock_files

    @staticmethod
    def _match_name(candidate: str, *, allow_truncated_comm: bool = False) -> str:
        if candidate in CONFLICTING_PROCESS_NAMES:
            return candidate
        if allow_truncated_comm:
            return _TRUNCATED_COMM_NAMES.get(candidate, "")
        return ""

    @staticmethod
    def _process_state(entry: Path) -> tuple[str, str | None]:
        """Return ``(state, problem)`` for a Linux process entry.

        A missing entry has disappeared and yields ``("", None)``. Other read
        errors are reported explicitly so inspection is not silently partial.
        """
        try:
            text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return "", None
        except OSError as exc:
            return "", f"cannot read process state for process {entry.name}: {exc}"
        end = text.rfind(")")
        if end == -1 or end + 2 >= len(text):
            return "", f"malformed process state for process {entry.name}"
        return text[end + 2], None

    def _inspect_process(self, entry: Path) -> tuple[str | None, str | None]:
        """Inspect one ``/proc/<pid>`` entry.

        Returns ``(conflicting_name, problem)``. A disappearing entry yields
        neither; unreadable process metadata yields an explicit problem.
        """
        state, problem = self._process_state(entry)
        if state in {"Z", "X", "x"}:
            # Zombie/dead entries cannot hold an active package transaction.
            return None, None

        raw = b""
        try:
            raw = (entry / "cmdline").read_bytes()
        except FileNotFoundError:
            raw = b""
        except OSError as exc:
            cmdline_problem = f"cannot read cmdline for process {entry.name}: {exc}"
            problem = f"{problem}; {cmdline_problem}" if problem else cmdline_problem

        if raw:
            argv0 = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
            matched = self._match_name(os.path.basename(argv0))
            if matched:
                return matched, problem

        try:
            exe = os.readlink(entry / "exe")
        except OSError:
            # Reading another user's /proc/<pid>/exe commonly fails in an
            # unprivileged inspector; treat it as best-effort fallback rather
            # than making every scan incomplete.
            exe = ""
        if exe:
            matched = self._match_name(os.path.basename(exe))
            if matched:
                return matched, problem

        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
        except FileNotFoundError:
            comm = ""
        except OSError as exc:
            comm_problem = f"cannot read comm for process {entry.name}: {exc}"
            problem = f"{problem}; {comm_problem}" if problem else comm_problem
            comm = ""
        if comm:
            matched = self._match_name(comm, allow_truncated_comm=True)
            if matched:
                return matched, problem

        return None, problem

    def inspect(self) -> ProcessInspection:
        """Return an explicit inspection result.

        Information from ``/proc`` is read best-effort and lock files are never
        modified or removed. A present pacman lock is reported as a conflict
        because it may indicate either an active transaction or a stale lock.
        """
        try:
            entries = list(self._proc_root.iterdir())
        except OSError as exc:
            return ProcessInspection(
                problems=(f"cannot inspect process directory {self._proc_root}: {exc}",)
            )

        own_pid = str(os.getpid())
        conflicts: list[str] = []
        problems: list[str] = []

        for entry in entries:
            if not entry.name.isdigit() or entry.name == own_pid:
                continue
            try:
                name, problem = self._inspect_process(entry)
            except OSError as exc:
                problems.append(f"cannot inspect process {entry.name}: {exc}")
                continue
            if name and name not in conflicts:
                conflicts.append(name)
            if problem:
                problems.append(problem)

        for lock_file in self._lock_files:
            try:
                lock_file.stat()
            except FileNotFoundError:
                continue
            except OSError as exc:
                problems.append(f"cannot inspect lock path {lock_file}: {exc}")
                continue
            label = f"pacman database lock present ({lock_file}; active or stale)"
            if label not in conflicts:
                conflicts.append(label)

        return ProcessInspection(conflicts=tuple(conflicts), problems=tuple(problems))


class NullProcessInspector:
    """Inspector that reports a complete, conflict-free scan for isolated tests."""

    def inspect(self) -> ProcessInspection:
        return ProcessInspection()
