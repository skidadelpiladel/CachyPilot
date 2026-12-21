# CachyPilot 0.1.1 (draft prerelease notes)

CachyPilot is a native PySide6 desktop application for CachyOS and Arch-based
Linux systems. It helps users inspect and review available updates from
Pacman repositories, AUR helpers, and Flatpak.

## Included

- Read-only update detection across Pacman, AUR (`paru`/`yay`), and Flatpak.
- Unified update listing with source, installed and available versions,
  warnings, and separate Flatpak system/user scope.
- Update-volume analysis and explicit review before creating a non-executable
  transaction plan.
- SQLite Update Check History. Completed checks persist typed success, failed,
  unavailable, and skipped source statuses, reasons, warnings, and analysis
  totals. The dashboard displays the five most recent checks; the database does
  not yet have a dedicated full-history browser.
- An Arch Linux/CachyOS package with a desktop entry and system Python/PySide6
  dependencies.

## Install on CachyOS or Arch Linux

The package is not in an official repository or the AUR. After this prerelease
is published, download `cachypilot-0.1.1-1-any.pkg.tar.zst` from the GitHub
Releases page and install it as a normal user:

```sh
sudo pacman -U ./cachypilot-0.1.1-1-any.pkg.tar.zst
```

Launch `CachyPilot` from the desktop application menu or run `cachypilot` in a
terminal. Remove it with `sudo pacman -R cachypilot`. User configuration,
history, and data remain in XDG locations after removal.

The package target is Arch Linux and CachyOS. Other distributions are not
claimed as supported. Pacman update detection uses `pacman-contrib`; AUR
detection uses `paru` or `yay`; Flatpak detection uses `flatpak`. These tools
are optional. The application itself requires Python 3.14+ and system PySide6.

## Limitations and safety

- **Update execution is simulation-only.** CachyPilot does not install,
  upgrade, or remove system packages or Flatpak applications.
- No AppImage or AUR publication is available.
- No automatic or scheduled checks are performed.
- Only five recent checks are displayed in the UI; full history browsing is
  not implemented.
- No project icon is included.

## Verification

CI run [50816112140](https://github.com/skidadelpiladel/CachyPilot/actions/runs/50816112140)
passed both jobs. Its Arch job built and inspected the 0.1.1 archive, upgraded
from a 0.1.0 package, launched the application as an unprivileged user, and
confirmed the XDG database remained after package removal. It uploaded the
`cachypilot-arch-package` artifact. GitHub's published v0.1.0 asset is
`cachypilot-0.1.0-0-any.pkg.tar.zst`; the workflow now uses that exact package
revision, and the updated workflow rerun is pending. Local Node (1 test),
pytest (369 tests), Ruff, format, lock, and diff checks passed before this
final workflow adjustment.

The prior 0.1.0 CI artifact was reported by the user to install and launch
successfully on one CachyOS laptop. The 0.1.1 package has not been reported as
tested on real hardware; CI does not establish behavior across all hardware,
desktop environments, or Arch-based distributions.
