# Clanker project evidence

## Public rules reviewed January 1, 2027

[Hack Club’s Clanker page](https://clanker.hackclub.com/) lists January 15
as the program end date and four qualifying hours for ChatGPT Plus.
Hackatime counting starts December 14, 2026. Time classified as AI coding
counts at one-third. The public rules also require a personal open-source
project, a public repository with a README and multiple commits, and a
working link people can try without building from source. The program is
for ages 13–18 and asks for a screenshot when shipping.

The December 21, 2026 review in Git history recorded a December 31 end date
and a three-hour threshold. Those figures describe that earlier review.
Check the official page again before taking any submission action.

## Public CachyPilot evidence

- The [public MIT-licensed repository](https://github.com/skidadelpiladel/CachyPilot)
  has a [README](README.md) and multiple commits. The default branch is
  `feature/update-detection`, which also triggers the
  [GitHub Pages workflow](.github/workflows/pages.yml).
- The [download site](https://skidadelpiladel.github.io/CachyPilot/) links
  to a [browser demo](https://skidadelpiladel.github.io/CachyPilot/demo/)
  that loads without signing in. The demo simulates an update check with
  fictional sample data and does not inspect the visitor’s device.
- The public [Beta 1 prerelease](https://github.com/skidadelpiladel/CachyPilot/releases/tag/v0.1.1-beta.1)
  offers a [CachyOS/Arch package](https://github.com/skidadelpiladel/CachyPilot/releases/download/v0.1.1-beta.1/cachypilot-0.1.1beta1-1-any.pkg.tar.zst)
  and its [SHA-256 checksum](https://github.com/skidadelpiladel/CachyPilot/releases/download/v0.1.1-beta.1/cachypilot-0.1.1beta1-1-any.pkg.tar.zst.sha256).
  The public download matched the published checksum.
  CachyPilot checks for updates read-only and simulates update execution.
- [Pinned-source CI run 52956613448](https://github.com/skidadelpiladel/CachyPilot/actions/runs/52956613448)
  exercised the installed package in a disposable Arch environment,
  including unprivileged launch, synthetic update checks, History persistence
  and simulation. See [release readiness](RELEASE_READINESS.md) for the
  tested scope. A physical desktop smoke test for Beta 1 remains pending.
- The download site shows genuine Qt captures with illustrative sample data.
  The repository includes [Dashboard](web/images/dashboard.png),
  [Packages](web/images/packages.png), [Transaction Review](web/images/review.png)
  and [History](web/images/history.png) screenshots.

## Unverified account and submission status

This public evidence does not establish current qualifying credit, any
project-specific threshold, participant or project eligibility, approval,
or whether the project has been submitted or can be resubmitted. The project
owner can verify those details privately with Hack Club before acting.
