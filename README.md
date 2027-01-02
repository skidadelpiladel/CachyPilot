# CachyPilot

A native PySide6 desktop update manager for CachyOS and Arch-based systems,
built around one job: **showing which software updates are available without
changing anything**.

The application is **read-only**. It inspects the system, lists installed
packages, and checks pacman, AUR helpers and Flatpak for available updates. It
cannot install, upgrade or remove anything, and it never runs privileged
commands.

## Supported package sources

| Source | Used for | External tool |
| --- | --- | --- |
| pacman | Native repository package listing and update checks | `pacman`, `checkupdates` (pacman-contrib), `fakeroot` |
| AUR | Foreign package listing and update checks | an installed AUR helper: `paru` or `yay` |
| Flatpak | Installed apps and app/runtime updates | `flatpak` (optional) |

Backends are detected individually. Missing tools are reported in the
dashboard instead of crashing or hiding the other sources.

## Requirements

Development:

- Linux (developed on CachyOS)
- Python 3.14
- [uv](https://docs.astral.sh/uv/)
- PySide6, pytest and Ruff, installed into the project virtual environment by
  `uv sync`

Runtime tools (only the ones you want to check):

- **Pacman updates:** `checkupdates` from `pacman-contrib`, plus `fakeroot`
  (required by `checkupdates`). Both are normally installed on CachyOS.
- **AUR updates:** `paru` or `yay`. Without one, the AUR source is reported as
  unavailable and no foreign packages are relabelled as repository packages.
- **Flatpak updates:** `flatpak`, with configured remotes (for example
  Flathub).

No new Python dependencies are needed for update detection.

## Arch package

The default branch builds an **unreleased** `0.1.1beta2-1` candidate.
The public download below is still Beta 1.

`packaging/arch/PKGBUILD` installs the Python package under `/usr/lib/cachypilot`,
provides `/usr/bin/cachypilot` and a desktop entry, and depends on system Python
3.14+ and PySide6. Install `base-devel` and `git`, clone this repository, then
run `cd packaging/arch && makepkg -si` as a normal user. Review the PKGBUILD
before building. Uninstall with `sudo pacman -R cachypilot`.
Removal does not remove per-user XDG configuration, data, or cache. Detection
tools are optional dependencies. The package targets Arch Linux and CachyOS;
it is not a universal Linux package. No official repository or AUR package
exists. The public [Beta 1 prerelease](https://github.com/skidadelpiladel/CachyPilot/releases/tag/v0.1.1-beta.1)
is `v0.1.1-beta.1`. The desktop app
reports `0.1.1`, and the Arch package version is `0.1.1beta1-1`. Beta 1 has no launcher icon.
The unreleased candidate installs a Midnight Blue icon in the hicolor theme
and uses the same mark for the application window and sidebar.

Download the [Arch package](https://github.com/skidadelpiladel/CachyPilot/releases/download/v0.1.1-beta.1/cachypilot-0.1.1beta1-1-any.pkg.tar.zst)
and [SHA-256 checksum](https://github.com/skidadelpiladel/CachyPilot/releases/download/v0.1.1-beta.1/cachypilot-0.1.1beta1-1-any.pkg.tar.zst.sha256).
In the download directory, run
`sha256sum -c cachypilot-0.1.1beta1-1-any.pkg.tar.zst.sha256` before installing
with `sudo pacman -U ./cachypilot-0.1.1beta1-1-any.pkg.tar.zst`. This installs
CachyPilot itself. Its update execution feature is simulation-only.

AppImage is not supported yet. PySide6 requires Qt libraries and platform
plugins (including the xcb/Wayland integration selected at runtime); those
must be bundled and tested across supported distributions. A future build
should use linuxdeploy with its Qt plugin in a pinned, reproducible Linux build
environment, verify plugin loading and host-library compatibility, and test
the produced artifact before claiming support. No AppImage has been built.
See [release readiness](RELEASE_READINESS.md) for verified and outstanding
packaging checks. The packaging workflow builds and tests in an ephemeral Arch
Linux container and uploads the package with its checksum. Publication is a
separate step. See the [published beta release notes](https://github.com/skidadelpiladel/CachyPilot/releases/tag/v0.1.1-beta.1).

## Browser demonstration

The [download site](https://skidadelpiladel.github.io/CachyPilot/) lives in
`web/`. Its interactive demo uses fictional update data and has no system
access. Packages filters three sample rows from the 16 fictional updates.
History shows the latest completed simulation until the page reloads.
To preview both pages locally, run
`python -m http.server 8000 --directory web` and open `http://localhost:8000`.
Run `node --test --test-concurrency=1 web/sample-data.test.js web/demo/app.test.js`
to check static links, simulated checks, filters and history. GitHub Actions publishes changes to `web/` merged into
`feature/update-detection`.

## How update detection works

Clicking **Check for Updates** (Dashboard or Packages page) runs one check in a
background thread. `UpdateManager` asks every backend in turn, records a
per-source status, isolates failures, removes duplicates, and returns one
unified result with a timestamp and duration. Only one check can run at a
time. A request made while startup history is loading starts automatically
when that work finishes, even if history is unavailable.

### Pacman: `checkupdates`

- `PacmanBackend.list_updates()` runs `checkupdates` with no arguments.
- `checkupdates` downloads fresh sync databases into a temporary directory
  (`/tmp/checkup-db-$UID`) and queries them there. It never modifies the system
  package databases, never runs a system-wide `pacman -Sy`, and never performs
  a partial upgrade.
- Output lines are parsed as `name installed -> available`.
- Exit code `0` with lines means updates; exit code `2` (or empty output) means
  no updates; any other exit code is reported as an error.
- `pacman -Qu` is **not** used as a fallback because it reads potentially stale
  local sync databases. If `checkupdates` is missing, the error says so.

### AUR: `yay -Qua` and `paru -Qua`

- The installed helper is detected (`paru` preferred over `yay`).
  Explicit backend overrides accept only those two helper names.
- The backend runs only `<helper> -Qua`, the documented non-mutating AUR
  upgrade query. It never builds, installs, upgrades or syncs.
- `yay` and `paru` have separate output parsers:
  - `yay` prints `name installed -> available` and may append an age badge
    such as ` [2d]` or ` [3h38m]` (yay v13); older versions may include
    ` [ignored]`.
  - `paru` prints the same base line and may annotate ignored packages with
    ` [ignored]` and report `latest-commit` for development packages.
  - Version strings with Arch epochs (`1:`), `~`, `+`, `_`, dots and release
    suffixes are preserved verbatim.
  - Packages missing from the AUR (deleted/orphaned) are skipped by the
    helpers themselves; unmaintained-but-present AUR packages are reported
    normally when their version is newer. Ignored packages reported by paru
    carry an `ignored` flag used to warn during transaction review.
- Exit code `1` with no output means no AUR updates. Errors on stderr, other
  exit codes, timeouts and malformed lines are reported per backend.
- AUR updates are labelled `aur`, separately from repository updates labelled
  `pacman`.

### Flatpak: `flatpak list` and `flatpak remote-ls --updates`

- For both the system and the user installation, the backend reads installed
  refs and versions with `flatpak list` and available updates with
  `flatpak remote-ls --updates`. It never runs `flatpak update` or `install`.
- Applications and runtimes are included. Updates carry the application ID
  (or the runtime ref, which is branch-specific), display name, installed
  version where one can be matched, available version, and remote origin.
- Installed versions are matched per installation by normalised ref
  (`org.example.App/x86_64/stable`), so system and user installations cannot
  cross-contaminate versions.
- Updates are keyed by `(source, package_id, installation)`. The same
  application ID or runtime ref installed for both system and user is kept as
  two separate updates with its own installed version and `system`/`user`
  scope; duplicate rows within one installation are collapsed.
- If one installation (for example a missing user installation) fails, the
  other still contributes results, and the failure is preserved as a warning
  on the backend status/result instead of being silently suppressed. If no
  updates can be read at all, the failure is reported as an error.
- The "Installed Packages" tab still lists only installed apps via
  `flatpak list --app`.

### Unified model and UI

- Every update is an `Update(package_id, name, installed_version,
  available_version, source, repository, ignored, installation)`.
  Identity is `(source, package_id, installation)`; display names are never
  used as keys and Flatpak system/user installations remain separate.
  Duplicates are removed only when all identity fields match.
- **Dashboard:** total updates, per-source counts, backend availability,
  versions and errors, last check timestamp and duration, and a **Check for
  Updates** button.
- **Packages:** an **Available Updates** tab with source filtering and
  installed/available version columns, an empty "all packages are up to date"
  state, and per-source error messages; plus the existing **Installed
  Packages** tab.
- Checks run in a `QThread` worker. Buttons are disabled while running and
  the window stays responsive. A second request while a check is active is
  ignored.

### Update Intelligence

- The dashboard analyses total detected updates across pacman, AUR and Flatpak.
  At 100 updates it recommends review; at 200 it calls out the large-batch
  threshold. These thresholds are configurable through the pure analysis API,
  and large volume alone is explicitly not evidence of danger.
  A failed or partially successful source also prompts review because the
  detected count may be incomplete.
- The dashboard suggests reviewing a non-ignored pacman `mesa` update if
  graphics feel slow. Performance benefits are unknown. Failed or partial
  checks show retry guidance instead.
- Security advisory coverage is currently unavailable: no trusted advisory
  provider is integrated. This is shown as unknown, never as “no advisories.”
  High-priority and urgent recommendations require verified, traceable advisory
  evidence and are not generated from package names.
- Analysis is informational only and preserves explicit confirmation and
  simulation-only execution safeguards.

### Update review and transaction planning

- In **Available Updates**, each package row has a checkbox. Selecting any
  pacman update selects **all** available pacman updates as an atomic
  full-system upgrade; unchecking one clears the pacman group. AUR and Flatpak
  updates can be selected individually, including the same Flatpak ID in the
  system and user installations as separate scopes. Selection is keyed by
  `(source, package_id, installation)`, so duplicates cannot accumulate, and
  it is cleared whenever a new check result arrives or a check fails.
- **Review Selected…** opens a detailed transaction review dialog showing
  every selected package's source, name, installed version, available version
  and remote, plus per-source information and warnings. The dialog never runs
  commands.
- Creating a plan requires ticking the explicit confirmation checkbox. A
  validated `TransactionPlan` is then created and displayed; it is a
  descriptive, non-executable object with no execution method or command path.
- Validation blocks empty selections, unknown/stale selection keys,
  conflicting selection of the same package ID from multiple sources, partial
  pacman selections, check results older than 15 minutes, malformed
  clocks/timestamps or non-positive maximum age, inconsistent result
  timestamps, invalid/missing Flatpak installation scopes, and selected sources
  whose backend is unavailable or whose check failed. Warnings cover
  full-system pacman scope, AUR build/dependency caveats, ignored AUR packages,
  Flatpak scoping, missing/unselected repository updates and incomplete or
  unavailable sources.

## Execution architecture (simulated only)

**Real package installation, upgrade and removal are not implemented.** The
execution layer exists to enforce safety boundaries for a future executor and
currently runs only a dry-run simulation.

### Layer separation

- **GUI** (`cachypilot.ui`) review and execution dialogs never construct or
  invoke commands. Update detection and installed-package queries still go
  through the read-only backend layer, while the execution preview can only
  submit an `ExecutionRequest` to `ExecutionService` and display structured
  progress/results.
- **Update detection** (`cachypilot.updates`, `cachypilot.backends`) remains
  read-only and separate.
- **Transaction planning** (`cachypilot.transactions`) remains pure and
  produces immutable, non-executable `TransactionPlan` objects.
- **Execution** (`cachypilot.execution`) owns the execution contracts,
  validation, conflict checking, cancellation, structured errors/progress,
  logging and orchestration. It imports no shell/subprocess command runner and
  has no concrete package-manager execution backend.
- `ExecutionBackend` is a narrow interface. `ExecutionService` accepts only
  `SimulatedExecutionBackend` (an explicit approved-type allowlist), and also
  checks the simulated marker. A real executor cannot be plugged in
  accidentally before it is explicitly designed and reviewed.
- Backend results are validated against the validated plan: entry identity,
  totals, completed counts, entry statuses, simulated marker and terminal
  status/error consistency must all agree. Malformed or contradictory results
  become structured `failed` results instead of apparent success.

### Core types

- `ExecutionRequest`: immutable request containing the `TransactionPlan`, the
  matching `UpdateCheckResult`, backend availability references, a separate
  explicit `confirmed` flag, an optional clock reference and an optional
  stricter freshness limit (it cannot exceed the service maximum).
- `ExecutionStatus`: `pending`, `running`, `succeeded`, `failed`, `cancelled`.
- `ExecutionPhase`: validating, conflict-check, downloading, preparing,
  applying, verifying, completed.
- `ExecutionProgress`: immutable, timestamped progress event with status,
  phase, completed/total counts, current package/source, percentage, optional
  structured error and a `simulated` marker.
- `ExecutionResult`: final status, per-entry outcomes, timing, structured
  error, messages and orchestration log.
- `ValidatedExecution`: a request that passed all pre-execution checks.

### Pre-execution safety validation

Before a backend is invoked, `ExecutionService.prepare()` first validates
request/plan structure (backend instances, `Update` plan entries, warning
strings and boolean full-system flag), then requires and checks:

1. **Explicit confirmation at execution time** (`confirmed=True`), separate
   from the earlier plan-creation confirmation.
2. **A fresh update check**: the service owns a 15-minute maximum result age;
   callers can request a stricter limit but cannot increase it. Result, plan,
   request and service-clock timestamps must be timezone-aware datetimes and
   internally consistent, cannot be in the future beyond a 30-second clock-skew
   tolerance, and the plan cannot predate its result.
3. **Transaction revalidation**: the plan must reference the same update-check
   finish time, every entry must still exist with identical package ID,
   versions, source, repository and installation scope, and the selection is
   re-run through `validate_selection` (unknown/conflicting selections,
   invalid scopes, unavailable/failed sources and stale results are rejected).
4. **Pacman full-system semantics**: a pacman plan must be marked
   `full_system_upgrade` and include every available pacman update from the
   result; partial pacman transactions are rejected. A full-system flag
   without pacman entries is rejected.
5. **Flatpak scope**: every Flatpak entry must declare `system` or `user`, and
   non-Flatpak entries must not carry a Flatpak scope. This is enforced during
   planning and rechecked before execution as defense in depth.
6. **Explicit conflict inspection**: read-only inspection of `/proc` command
   lines, executable paths and `comm` names for `pacman`, `yay`, `paru`,
   `flatpak`, `flatpak-system-helper`, `packagekitd`, `pamac-daemon`, plus the
   `/var/lib/pacman/db.lck` lock path. Long names are matched against Linux's
   15-character truncated `comm`; zombies are ignored. Executable-path and
   `comm` reads are best-effort fallbacks when `cmdline` is unavailable; an
   unreadable `/proc/<pid>/exe` for another user's process is expected for an
   unprivileged inspector and is not treated as a failure on its own. The
   inspection returns an explicit outcome: clear, conflicts present, or
   incomplete. A missing or unreadable `/proc` path, unreadable process
   `stat`/`cmdline`/`comm`, or an unreadable lock path makes inspection
   incomplete and blocks execution rather than being treated as
   "no conflicts". A present pacman lock is reported conservatively
   because it may be an active transaction or a stale lock; CachyPilot never
   deletes it. Inspection is a snapshot and is not atomic with execution.
7. **Process-wide in-process execution lock**: one non-blocking lock is shared
   by every `ExecutionService` instance in the current application process, so
   overlapping requests from separate instances are rejected and the lock is
   released on every success, failure, cancellation and validation/error path.
   This lock does **not** coordinate separate CachyPilot processes or a future
   privileged helper.
8. **Stale/changed package protection**: any installed/available version,
   source, repository or scope change between plan creation and execution is
   rejected as a stale transaction rather than silently executed.

### Simulation framework and GUI preview

- `SimulatedExecutionBackend` accepts only a `ValidatedExecution`. It emits
  realistic structured progress events for every selected package
  (download/prepare/apply/verify), marks every event `simulated=True`, and
  supports simulated success, failure at the final apply step, and
  cancellation.
- It never imports the shell layer, never invokes a package manager, never
  requires root and never modifies the system.
- Cancellation is cooperative via a `threading.Event`. Cancellation state is
  armed before validation begins, so a request during validation, conflict
  inspection, backend execution or finalization is not lost. Cancellation is
  checked immediately before reporting success; once accepted before the
  terminal outcome, cancellation takes precedence over both success and
  backend failure (including backend exceptions). Repeated cancellation is
  safe and cancellation state is cleaned up on every terminal path.
- Backend exceptions are converted into a structured `failed` result with an
  error code instead of crashing the caller; orchestration and backend log
  lines are retained. Malformed or contradictory backend results are converted
  into `failed` results with `invalid_backend_result`.
- After a plan is created, **Preview Simulated Execution…** opens a dialog
  prominently labelled **SIMULATION ONLY**. It requires a separate confirmation
  checkbox for each run, shows progress and a log, offers success/failure/
  cancellation scenarios, and runs in a `QThread` so the GUI stays responsive.
  There is no command input and no real execution option.

### Privilege architecture (proposed, not implemented)

| Mechanism | Assessment |
| --- | --- |
| **PackageKit** | Broad distro abstraction, but does not provide complete AUR support, does not map cleanly to Arch full-system pacman semantics, and adds a daemon/plugin surface. Not chosen as the primary mechanism. |
| **Polkit with a narrowly scoped helper** | Best fit: the GUI stays unprivileged; a small, signed, D-Bus-activated root helper exposes only fixed operations (for example one full-system pacman transaction and scoped Flatpak updates) with a dedicated polkit action/policy, strict request schema, one-at-a-time locking and no arbitrary argv. AUR builds must stay unprivileged in a user build directory and only the final install step may be delegated. Chosen for any future real execution. |
| **Native package-manager authorization** | pacman has no built-in per-operation authorization; yay/paru commonly invoke `sudo` internally. Relying on sudoers entries or embedded credentials would expose broad command paths and be harder to audit. Not chosen. |

Security implications of the chosen direction: a privileged helper is
security-sensitive and must be minimal, constrained to validated transaction
descriptors, authenticate via polkit, refuse concurrent/unexpected input, and
never accept raw command lines. The GUI will never run as root and no
unrestricted root helper is implemented in this milestone. The current Python
process inspector is **not** sufficient for future real execution: a
privileged helper must acquire cross-process/exclusive locking and repeat
package-manager conflict checks atomically on the privileged side.

## Current capabilities

- Terminal banner and thin `main.py` launcher.
- System detection from `uname` and `/etc/os-release`, with `/usr/lib/os-release` as a fallback when the default file is missing.
- Backend discovery for pacman, AUR (`paru`/`yay`) and Flatpak.
- Installed package listing with accurate source labels:
  - pacman native/repository packages: `pacman -Qn`
  - AUR helpers' foreign packages: `-Qm`
  - Flatpak apps: `flatpak list --app --columns=application,version`
- Unified read-only update detection across all three sources.
- GUI update summary, available updates table, filtering, partial-failure
  reporting and background checking.
- Update selection, detailed read-only transaction review, explicit
  confirmation, stale/unavailable-source validation and validated
  non-executable transaction plans.
- Execution architecture with `ExecutionService`, separate
  `ExecutionRequest`/`ExecutionResult`/`ExecutionProgress`/`ExecutionStatus`,
  explicit process-inspection outcomes, process-wide in-process execution
  locking, cancellation lifecycle, structured errors and logging.
- Simulated dry-run execution backend and clearly labelled GUI execution
  preview (success, failure and cancellation scenarios). **No real package
  operations are implemented.**
- SQLite metadata and Update History storage with forward migrations. History
  records check timestamps, analysis snapshots, warnings, and explicit
  `success`, `failed`, `unavailable`, and `skipped` source statuses. Completion
  is transactional and records are immutable after completion. Startup loads
  recent history asynchronously; completed checks are persisted in the update
  worker. The History page shows the latest 50 saved checks with per-source
  outcomes, warnings and analysis. The dashboard shows the latest eight checks,
  plotting only successful totals. Select a date with a click or Tab and Space
  to see the saved source counts and warnings. Package names and versions are
  available for the current result in Packages and are not saved in History.
  Saved checks without a completed result appear as incomplete.
  History compares the selected count with the preceding saved check only
  when both checks succeeded.
  Database errors are surfaced without discarding update results.
- Refuses to start the GUI as root.

## Not implemented yet

- Installing, upgrading or removing packages, or applying updates in any form.
  Transaction plans are never executed; only the simulated dry-run backend is
  implemented and it never touches the system.
- Any privileged or authenticated operation (`sudo`, `pkexec`), privileged
  helper or polkit policy.
- Repository synchronisation or system upgrades (`pacman -Sy`, `pacman -Syu`).
- AUR builds or `paru`/`yay` sysupgrade operations.
- Flatpak installation, uninstallation or updates.
- Browsing checks beyond the latest 50 saved entries.
- Automatic or scheduled background checks; checks only run when requested.
- Service management (out of scope; CachyPilot focuses on software updates).

The backend interface still defines `install()`, `upgrade()` and `remove()`
only so they fail loudly with `BackendMutationNotSupported`. No mutating code
path exists.

## Safety model

- `shell=True` is never used. Every command is an argv list executed through
  `cachypilot.system.shell` with an explicit timeout; `stdin` is not shared
  with the terminal. The runner caps combined standard output and standard
  error at 16 MiB. Exceeding the cap or timing out stops the query's process
  group and reports a command failure.
- The GUI refuses to run with an effective UID of 0
  (`cachypilot.app.create_application`).
- No command is run with `sudo`, `pkexec`, or automatic confirmation flags
  such as `--noconfirm`.
- Update checks use only read-only query commands. `checkupdates` touches only
  its temporary database directory; the system pacman databases and Flatpak
  installations are not modified.
- Package signatures are never bypassed.
- Transaction planning (`cachypilot.transactions`) is pure: it imports no shell
  or command runner, never calls backend mutation/query methods, and produces a
  non-executable plan only after explicit confirmation.
- Execution (`cachypilot.execution`) is isolated from the GUI and only accepts
  the approved simulated backend type; real execution backends are refused.
  Service-owned freshness, timestamp consistency, conflict-inspection outcomes,
  stale/version-change checks, pacman full-system, Flatpak scope and returned
  result validation run before/around the backend call. Its process-wide lock
  only coordinates instances within one CachyPilot process.
- The simulated backend never invokes subprocesses, needs no privileges and
  marks all progress/results as simulated; the GUI preview is hard-wired to it
  and clearly labelled **SIMULATION ONLY**.
- Package removal is not implemented and is rejected by design.
- System inspection (`cachypilot.system`), package backends
  (`cachypilot.backends`), update aggregation (`cachypilot.updates`),
  transaction planning (`cachypilot.transactions`) and the UI are separate
  modules.

## Known limitations

- **Network use:** `checkupdates` downloads sync databases, `yay`/`paru -Qua`
  query the AUR RPC endpoint, and `flatpak remote-ls --updates` uses remote
  metadata. Offline checks may fail or show stale availability, and failures
  are reported per backend.
- **`checkupdates` requirements:** needs `fakeroot`; without `pacman-contrib`
  there is no repository update detection and the UI explains this.
- **No stale fallback:** `pacman -Qu` is deliberately not substituted for
  `checkupdates`.
- **AUR helper output:** formats are documented per helper, but helper
  versions may add notices or change formatting. Unrecognised non-empty output
  is reported as a parse error instead of being silently dropped. Current yay
  versions omit ignored packages from `-Qua` output entirely, so ignored AUR
  updates are only surfaced when the helper reports them (paru adds
  ` [ignored]`). Deleted AUR packages are also omitted by the helpers.
- **AUR ignored marker:** paru's `[ignored]` text is matched literally in the
  default locale; localised helper messages are not parsed.
- **AUR checks are informational:** `-Qua` reports AUR RPC versions; it does
  not verify builds or run `-Sy`.
- **Flatpak versions and scopes:** installed versions are matched per
  installation by normalised ref; when a ref cannot be matched, the installed
  version is shown as unavailable (`—`). Same-ID apps or runtime refs installed
  for both system and user are listed separately with `system`/`user` scope and
  their own installed versions. A failure in one installation does not hide
  the other installation's updates, but is preserved as a warning on the
  source status and in review warnings. Real Flatpak update execution is not
  implemented.
- **Pacman repository names:** `checkupdates` output does not include the
  repository, so repository is left blank for pacman updates.
- **Transaction planning scope:** plans are informational snapshots of the
  selected updates with no dependency resolution, download size, signing
  checks or command generation. They are not persisted, become stale after 15
  minutes, and must be reviewed against a fresh check before any future
  execution feature could use them. Pacman plans are always full-system
  upgrades; AUR and Flatpak can be planned individually with warnings.
- **Backend availability during review/execution validation:** only executable
  presence is checked; no network or package database probe is re-run at
  confirmation time, so a fresh check is still required before real work.
- **Execution layering:** the execution CLI/D-Bus wrapper, polkit policy,
  privileged helper and real pacman/AUR/Flatpak executors are not implemented.
  Only the simulated backend exists. The execution layer has no persistence or
  crash-recovery journal yet; those are prerequisites for real execution.
- **Process conflict detection:** `/proc` matching (cmdline, executable and
  truncated `comm`) and the pacman lock path are best-effort snapshots and can
  race with a process starting immediately afterwards. Missing/unreadable
  `/proc` directories or `stat`/`cmdline`/`comm` metadata, and unreadable lock
  metadata, are reported as an incomplete inspection and block execution;
  unreadable `/proc/<pid>/exe` symlinks are best-effort because unprivileged
  inspection of other users' processes commonly fails there. A present pacman
  lock may be active or stale and is never deleted automatically. This Python
  inspector is not sufficient for future real execution; a future privileged
  helper must repeat locking and conflict checks atomically on the privileged
  side.
- **AUR execution prerequisites:** future AUR execution needs unprivileged
  source review/builds, dependency resolution against the full-system pacman
  transaction and handling of ignored packages; none of that is implemented.
- Closing the application forgets the current package selection and simulated
  preview results. Completed check history and the source filter persist in
  SQLite. Selection checkboxes live in
  the package-name cell; no keyboard shortcut is provided for selection.
- **Background command duration:** update checks, backend status/version
  checks and installed-package loads run off the UI thread. Closing the window
  while one is running waits for the background command to finish (bounded by
  its timeout) before exiting.

## Running

```bash
uv venv --python 3.14
uv sync

uv run python main.py          # banner, then the GUI
uv run python main.py --info   # banner only
uv run python main.py --version
```

Or, once the environment is synced:

```bash
uv run cachypilot
uv run python -m cachypilot
```

Run the tests, linter and lock check:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv lock --check
```

## License

CachyPilot is released under the MIT License. See [LICENSE](LICENSE).

## Project structure

```
main.py                        # thin launcher: banner + GUI, --info/--version/--help
src/cachypilot/
  __init__.py                  # version
  __main__.py                  # python -m cachypilot
  app.py                       # QApplication bootstrap, root refusal, stylesheet
  cli.py                       # terminal banner
  config.py                    # app identity and XDG paths
  core/
    models.py                  # BackendKind, Package, Update
    errors.py                  # exception hierarchy
  system/
    info.py                    # uname and /etc/os-release detection
    shell.py                   # argv-only subprocess runner
  backends/
    base.py                    # PackageBackend contract, parsing helpers
    pacman.py                  # pacman -Qn, checkupdates
    aur.py                     # paru/yay -Qm, paru/yay -Qua parsers
    flatpak.py                 # flatpak list, remote-ls --updates
  updates/
    manager.py                 # UpdateManager, result and status models
  transactions/
    planner.py                 # selection validation + non-executable plans
  execution/
    models.py                  # requests, results, progress, errors, statuses
    processes.py               # read-only conflicting-process detection
    service.py                 # validation, locking, cancellation, orchestration
    simulated.py               # simulated dry-run execution backend
  database/
    store.py                   # SQLite migrations and key/value metadata
  ui/
    main_window.py             # sidebar, pages, background check orchestration
    workers.py                 # QThread status, package, update and execution workers
    dialogs/transaction_review.py  # detailed review + explicit confirmation
    dialogs/execution_preview.py   # clearly labelled simulated execution preview
    pages/dashboard.py         # system, source status and update summary
    pages/packages.py          # available updates + installed packages tabs
    widgets/status_card.py
    resources/style.qss
tests/
  test_system_info.py
  test_shell.py
  test_backends.py
  test_database.py
  test_update_detection.py
  test_update_manager.py
  test_transactions.py
  test_execution.py
  test_ui_updates.py
  test_ui_review.py
  fakes.py
  conftest.py
```

## Design notes

- **src/ layout** so the package must be installed to import it.
- **Read-only by construction.** Mutating backend methods exist only to raise,
  and update detection uses dedicated query commands. Transaction planning is
  pure validation and produces non-executable plans. The only execution backend
  is simulated and never invokes subprocesses.
- **The UI never constructs or directly executes commands.** It talks to
  backends through `UpdateManager` for read-only update/installed queries;
  backends talk to `system.shell`; review and simulated-preview dialogs only
  call pure planner validation, availability checks and the simulated
  execution service.
- **Sources partition installed packages.** pacman reports native (`-Qn`)
  packages and the AUR backend reports foreign (`-Qm`) packages; update
  detection labels sources explicitly (`pacman`, `aur`, `flatpak`).
- **Partial failure is normal.** One missing tool or broken backend produces a
  per-source error while other results remain usable; malformed backend update
  lists/items/metadata, wrong update sources, malformed warnings and
  installed-package/status metadata are recorded as per-backend failures
  instead of aborting the check or crashing the UI.
- **SQLite remains small.** Forward-only migrations support metadata and
  asynchronous Update History persistence and retrieval.
