# CachyPilot 0.1.0 (draft prerelease notes)

CachyPilot is a native PySide6 desktop application for CachyOS and Arch-based
Linux systems. It helps users inspect and review available updates from
Pacman repositories, AUR helpers, and Flatpak.

## Included

- Read-only update detection for Pacman, AUR (`paru`/`yay`), and Flatpak.
- Unified package listing with source, version, warning, and Flatpak scope
  information.
- Update volume analysis and explicit review/confirmation before creating a
  non-executable transaction plan.
- Per-source statuses and a SQLite Update History persistence foundation.
- Arch package metadata, desktop entry, and CI coverage for build and package
  lifecycle tests.

## Install on CachyOS or Arch Linux

The package is not in an official repository or the AUR. From a checkout, with
`base-devel`, `git`, Python 3.14+, and system PySide6 available, run:

```sh
cd packaging/arch
makepkg -si
```

Remove it with `sudo pacman -R cachypilot`. Per-user configuration, data, and
history in XDG directories are not removed by package removal. Optional runtime
tools are `pacman-contrib`, `paru` or `yay`, and `flatpak`.

## Limitations

- **Update execution is simulation-only.** CachyPilot does not install,
  upgrade, or remove packages.
- The supported packaging target is Arch Linux/CachyOS. Other distributions
  and desktop environments are not verified.
- No AppImage or AUR publication is available.
- History storage exists, but history browsing is not integrated into the UI.
- No project icon is included.

## Testing

- CI run `50779797584` passed Node/native/lint/format/lock checks and Arch
  build, install, upgrade, launch, removal, and archive inspection.
- A user manually installed the CI artifact on a CachyOS laptop, launched it,
  confirmed it worked, and removed it. Reboot persistence and exhaustive
  feature/platform coverage were not tested.
