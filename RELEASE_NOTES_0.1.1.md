# CachyPilot 0.1.1 Beta 1

Draft prerelease notes for `v0.1.1-beta.1`. The desktop app reports version
`0.1.1`; the Arch package version is `0.1.1beta1-1`.

CachyPilot is a native PySide6 desktop app for CachyOS and Arch Linux. It
checks for updates from pacman repositories, the AUR through `paru` or `yay`,
and Flatpak.

## Included

- Read-only update checks with source status, installed and available versions,
  warnings, and separate Flatpak system and user scopes.
- Update-volume guidance, transaction review, and a simulation preview that
  requires explicit confirmation. CachyPilot cannot install, upgrade, or remove
  packages.
- Persistent Update History. The History page shows the latest 50 saved checks
  with outcomes, source details, warnings, and analysis. The Dashboard shows
  the latest five. Checks without a saved result appear as incomplete.
- A visible Check for Updates button on compact windows and keyboard-scrollable
  transaction warnings.
- A native Arch package with a desktop launcher, system Python 3.14+, and PySide6.

## Install after publication

Download `cachypilot-0.1.1beta1-1-any.pkg.tar.zst` and its `.sha256` file from
the same GitHub prerelease. From the download directory, verify the package
before installing it.

```sh
sha256sum -c cachypilot-0.1.1beta1-1-any.pkg.tar.zst.sha256
sudo pacman -U ./cachypilot-0.1.1beta1-1-any.pkg.tar.zst
```

Launch CachyPilot from the desktop application menu or run `cachypilot`.
Uninstall with `sudo pacman -R cachypilot`. User history and preferences stay
in XDG data locations after uninstall.

## Limits and verification

Pacman checks need `pacman-contrib` and `fakeroot`. AUR checks need `paru` or
`yay`, and Flatpak checks need the `flatpak` command. These tools are optional.
Checks are manual, trusted advisory coverage is unavailable, and there is no
AppImage, official repository package, or AUR package.

See [release readiness](RELEASE_READINESS.md) for the pinned build and required
CI evidence. The earlier 0.1.0 laptop smoke test covered that version only.
