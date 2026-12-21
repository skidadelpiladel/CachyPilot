# Release readiness

## Verified

- Native update detection and review run on CachyOS/Arch-family Linux.
- Package execution remains simulation-only; no install, upgrade, or removal
  operation is implemented by the application.
- `packaging/arch/PKGBUILD` builds an Arch package with system Python and
  PySide6 dependencies, an executable, and a desktop entry.
- Local package archive inspection confirmed launcher, desktop entry, license,
  and Python module paths.
- CI is configured to build the package and test install, upgrade, launch, and
  removal in an ephemeral Arch Linux container. Those CI checks are not
  considered passed until a workflow run succeeds.

## Not verified

- No stable release, official repository package, or AUR package exists.
- Host installation/removal has not been performed or claimed.
- AppImage is unsupported and no AppImage artifact has been built.
- Desktop integration has not been tested across other Arch-based systems.

## Requirements and limits

- Supported packaging target: Arch Linux/CachyOS, `any` architecture Python
  source package, Python 3.14+, and system PySide6.
- Pacman update detection uses `pacman-contrib`; AUR detection uses `paru` or
  `yay`; Flatpak detection uses `flatpak`. These are optional runtime tools.
- A graphical session and working Qt platform plugins are required to use the
  desktop UI. The package does not bundle Qt or the Python runtime.
- The application must run as a normal user. User configuration, data, and
  history stay in XDG locations and package removal leaves them in place.
