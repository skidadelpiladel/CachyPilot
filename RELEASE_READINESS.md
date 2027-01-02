# Release readiness

## Unreleased Arch candidate

The checked-in `0.1.1beta2-1` recipe pins Midnight Blue application commit
`69097141bc9ad46e3dd28906c3095b75030efa25`. Regular CI substitutes its
tested revision. For a pinned build, set `pinned_source=true` and supply
that full SHA as `expected_source` from the reviewed application revision.
The pin must match, be an ancestor of the workflow revision and have identical
application files, desktop entry and license. The build checkout and installed files are
verified separately. Regular CI artifacts do not establish a pinned release.

Disposable Arch CI upgrades 0.1.0 to the checksum-verified Beta 1 package,
saves a synthetic partial check, then opens that history under the candidate.
A separate XDG directory covers fresh startup, check, relaunch and removal.

## 0.1.1 Beta 1

- Public [prerelease `v0.1.1-beta.1`](https://github.com/skidadelpiladel/CachyPilot/releases/tag/v0.1.1-beta.1),
  excluded from Latest. The tag points to `866c30dda619f19c82bd701ffa3bfb286198ae79`.
- App version: `0.1.1`. Arch package version and release: `0.1.1beta1-1`.
- The tagged PKGBUILD pins frozen application commit
  `6b70906dd5c049ecc9445b61f4828190d58213ba`.
- The previously published [0.1.0 prerelease](https://github.com/skidadelpiladel/CachyPilot/releases/tag/v0.1.0)
  supplies `cachypilot-0.1.0-0-any.pkg.tar.zst`, the digest-checked upgrade fixture.
  The reported laptop installation covers that version only.

## Beta verification

[Pinned-source run 52956613448](https://github.com/skidadelpiladel/CachyPilot/actions/runs/52956613448)
passed both jobs. The Arch container verified the source commit, archive
contents and package version, compared installed application files with that
source, upgraded from the published 0.1.0 package, and launched as an
unprivileged user. The installed-code fixture checked synthetic source
availability, the compact History view and keyboard navigation, persistence
across a second app process, and simulation without subprocess calls.
Removal left the XDG database in place. The published
`cachypilot-0.1.1beta1-1-any.pkg.tar.zst` and its `.sha256` match the
**cachypilot-arch-beta** artifact from that run.

A physical desktop smoke test remains pending for this beta.
The package targets CachyOS and Arch Linux, with system Python 3.14+ and
PySide6. No AppImage or official repository package is included. Update
execution is simulation-only.
