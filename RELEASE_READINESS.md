# Release readiness

## 0.1.1 draft status

- Version metadata is advanced from 0.1.0 to 0.1.1 to include the
  Update Check History lifecycle integration.
- PKGBUILD source is pinned to the versioned application commit
  `bd73af73b6828294091296259ec979003671e1ea`.
- Workflow run `50816112140` passed both the checks and Arch package jobs. It
  built/inspected the 0.1.1 package, upgraded from 0.1.0, launched it as a
  normal user, and verified XDG history survives package removal. Artifact
  `cachypilot-arch-package` is available from that run.
- Final workflow run `50817168742` passed both jobs using the exact published
  `0.1.0-0` package for the upgrade test and uploaded one 0.1.1 package
  artifact. GitHub Pages build `50817168484` passed as well.
- The 0.1.1 package is not published as a GitHub Release; no 0.1.1 release or
  tag was created.
- GitHub confirms the published 0.1.0 prerelease asset is
  `cachypilot-0.1.0-0-any.pkg.tar.zst`; the final workflow used that exact
  package revision in its upgrade test.
- No manual 0.1.1 hardware test has been reported. The prior laptop result
  only covers the 0.1.0 artifact.
- The package is for Arch Linux/CachyOS only; it is not a universal Linux
  binary. The landing-page download link leads to GitHub Releases, where the
  package becomes available only after a release is published.
- Do not treat the previous 0.1.0 laptop test as verification of 0.1.1.

## Verified

- Native update detection and review run on CachyOS/Arch-family Linux.
- Package execution remains simulation-only; no install, upgrade, or removal
  operation is implemented by the application.
- `packaging/arch/PKGBUILD` builds an Arch package with system Python and
  PySide6 dependencies, an executable, and a desktop entry.
- Local package archive inspection confirmed launcher, desktop entry, license,
  and Python module paths.
- CI is configured to build the package and test install, upgrade, launch, and
  removal in an ephemeral Arch Linux container; workflow run `50779797584`
  passed both the checks and Arch package jobs.
- A user manually downloaded that run's package artifact, installed it on a
  CachyOS laptop, launched the application successfully, confirmed it worked,
  and removed it afterward.
- The 0.1.0 laptop result is limited to that reported installation and launch;
  it does not cover the 0.1.1 build, reboot persistence, all features, other
  hardware, or other Arch-based distributions.

## Not verified

- No stable release, official repository package, or AUR package exists.
- The manual laptop test did not cover reboot persistence, every application
  feature, other hardware, or every supported environment.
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
- Update execution is simulation-only. The application does not install,
  upgrade, or remove packages. Package installation instructions install the
  CachyPilot application itself and do not change this boundary.
