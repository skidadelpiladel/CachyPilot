# Release readiness

## 0.1.1 Beta 1 candidate

- Planned prerelease tag: `v0.1.1-beta.1`.
- App version: `0.1.1`. Arch package version and release: `0.1.1beta1-1`.
- The checked-in PKGBUILD pins frozen application commit
  `6b70906dd5c049ecc9445b61f4828190d58213ba`. The packaging revision can carry
  the prerelease tag without changing that app revision.
- The previously published [0.1.0 prerelease](https://github.com/skidadelpiladel/CachyPilot/releases/tag/v0.1.0)
  supplies `cachypilot-0.1.0-0-any.pkg.tar.zst`, the digest-checked upgrade fixture.
  The reported laptop installation covers that version only.

## Gate before publication

1. Verify ordinary PR checks and the Arch package job. Ordinary CI replaces
   the source pin with the candidate revision to exercise the PR.
2. On the reviewed packaging revision, run **Package and test CachyPilot**
   with **pinned_source** enabled. This path uses the checked-in source pin.
3. Verify both jobs passed. The Arch container checks the source commit,
   archive contents and package version, compares installed application files
   with that source, upgrades from the published 0.1.0 package, and launches
   as an unprivileged user. The installed-code fixture checks synthetic source
   availability, the compact History view and keyboard navigation, persistence
   across a second app process, and simulation without subprocess calls.
   Removal must leave the XDG database in place.
4. Download the **cachypilot-arch-beta** artifact. Verify the SHA-256 checksum
   against the actual `cachypilot-0.1.1beta1-1-any.pkg.tar.zst` file and use
   that exact file and its `.sha256` alongside the beta release notes. The
   workflow uploads both after rechecking the package digest. Publication
   and the Pages download update require a separate step.

The beta still needs its pinned-source CI run and a physical desktop smoke test.
The package targets CachyOS and Arch Linux, with system Python 3.14+ and
PySide6. No AppImage or official repository package is included. Update
execution is simulation-only.
