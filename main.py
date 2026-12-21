"""CachyPilot launcher.

Prints the familiar terminal banner, then starts the Qt application.

    python main.py            # banner, then GUI
    python main.py --info     # banner only
    python main.py --version  # version string only
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from cachypilot import __version__  # noqa: E402
from cachypilot.app import main as run_gui  # noqa: E402
from cachypilot.cli import print_banner  # noqa: E402

USAGE = f"""CachyPilot {__version__} - System Maintenance Manager

Usage: python main.py [--info | --version | --help]

  (no option)  Print the system banner, then start the desktop application
  --info       Print the system banner and exit
  --version    Print the version and exit
  --help       Show this message and exit

CachyPilot is read-only today: it inspects the system and lists installed
packages. It does not install, upgrade or remove anything.
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if "--help" in args or "-h" in args:
        print(USAGE, end="")
        return 0
    if "--version" in args:
        print(f"CachyPilot {__version__}")
        return 0

    print_banner()
    if "--info" in args:
        return 0
    return run_gui([])


if __name__ == "__main__":
    raise SystemExit(main())
