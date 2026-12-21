# AGENTS.md — CachyPilot development instructions

Read this file first in every new development session. Also read `README.md`,
`CLANKER_COMPLIANCE.md` and `DEVELOPMENT_LOG.md` before changing code. Inspect
the actual repository and Git state; do not trust previous summaries alone.

## Project summary

CachyPilot is a native PySide6 desktop application for CachyOS/Arch-based Linux
that detects, reviews and plans software updates from pacman repositories, AUR
helpers (`paru`/`yay`) and Flatpak. **Real package execution is not implemented.**
The only execution backend is `SimulatedExecutionBackend`.

Architecture:

- `src/cachypilot/core/`: plain domain models and exception hierarchy. No Qt,
  subprocess or I/O.
- `src/cachypilot/system/`: read-only system inspection and the single argv-only
  subprocess runner (`shell.py`, always `shell=False`).
- `src/cachypilot/backends/`: read-only pacman, AUR and Flatpak query backends.
  Mutating methods must fail loudly (`BackendMutationNotSupported`).
- `src/cachypilot/updates/`: `UpdateManager` aggregation, per-source status,
  warnings, deduplication by `(source, package_id, installation)`.
  Evidence-aware update-volume analysis lives here; advisory-based priority
  requires a trusted provider and must never be inferred from package names.
- `src/cachypilot/transactions/`: pure validation and non-executable
  `TransactionPlan` creation. No shell imports or command execution.
- `src/cachypilot/execution/`: execution contracts, freshness/plan validation,
  explicit process-inspection outcomes, shared in-process lock, cancellation
  lifecycle and the simulated-only backend. Must stay isolated from shell and
  package-manager mutation code.
- `src/cachypilot/ui/`: PySide6 pages, dialogs and `QThread` workers. UI code
  never constructs or invokes commands directly.
- `src/cachypilot/database/`: versioned SQLite metadata and Update History
  store. History completion consumes typed manager source statuses, validates
  expected sources and writes run, source, warning, and analysis snapshots in
  one transaction. Keep completed records immutable; migration 2 follows the
  existing metadata migration 1.
- `web/`: separate static browser demonstration. Keep sample data isolated
  from presentation code, preserve static-host compatibility, and never add
  system command or filesystem access to browser code.
- `packaging/arch/`: distribution packaging. Use system Python and PySide6,
  keep user XDG data outside package-owned paths, and do not claim AppImage or
  repository availability without a built and tested artifact.
- Packaging install/upgrade/remove tests must run in a disposable Arch
  environment; never modify the developer host package database.

## Coding conventions

- Python 3.14, `from __future__ import annotations`, full type annotations.
- Keep modules small and separated by responsibility; preserve existing
  architecture unless there is a strong, documented reason.
- Prefer frozen `dataclass(slots=True)` models and explicit enums.
- Use timezone-aware UTC datetimes. Raise typed errors from
  `cachypilot.core.errors`; never silently swallow failures.
- Keep Qt out of core/backend/execution logic. Long-running work in the GUI
  must not block the UI thread.
- Do not add dependencies without human approval. Use the existing `uv` venv.
- Run Ruff lint and format checks; follow the existing style.
- Update `README.md` when behavior, guarantees or limitations change.

## Safety and security requirements

Non-negotiable until a separately reviewed real-execution architecture is
explicitly approved:

- Remain **simulation-only**. Do not implement real install/upgrade/remove,
  privileged helpers, Polkit policies, `sudo`/`pkexec` invocation or cross-process
  execution locking as production behavior.
- Never use `shell=True`, `os.system`, `os.popen`, `--noconfirm`, or bypass
  package signatures/integrity verification.
- Never run the GUI as root. Never execute package operations during tests;
  tests use mocks or controlled fixtures only.
- All read-only external commands go through `cachypilot.system.shell` as an
  argv sequence with `shell=False` and a timeout. Preserve useful output/errors.
- Pacman plans must be complete full-system upgrades; never allow partial
  pacman selections. Never automatically remove packages.
- AUR build scripts and dependencies require future review; do not build or
  install them.
- Flatpak `system` and `user` scopes are distinct identities; reject missing,
  blank or unknown scopes and reject scopes on non-Flatpak entries.
- Execution must require explicit confirmation, fresh results with a
  service-owned maximum age, consistent timestamps, changed-package detection,
  fail-closed process conflict inspection, and only the approved simulated
  backend type. Validate backend results and turn malformed results into
  structured failures.
- Cancellation must not be lost, must not report success after being accepted,
  and must leave clean terminal state. The shared execution lock is only
  process-wide and must be released on every path.
- Process inspection and its `/proc` snapshot limitations are documented; it is
  not sufficient for future real execution. Real execution needs a privileged
  helper that repeats locking and conflict checks atomically.
- Never commit secrets, credentials, local config, caches or build artifacts.

## Testing and verification

After every meaningful change:

1. Run focused tests, then the full suite: `uv run pytest`.
2. Run `uv run ruff check .` and `uv run ruff format --check .`.
3. Run `uv lock --check` when dependencies/lockfile are relevant (run routinely).
4. Run static safety checks when touching shell/backends/execution: scan for
   forbidden imports/calls/tokens and verify tests never invoke real package
   operations.
5. Inspect test output, not only exit codes. Add a regression test for every bug.
   Never weaken or delete tests merely to make the suite pass.

Tests must remain deterministic and resource-light; use fakes/events rather
than arbitrary sleeps or heavy loops.

Database history tests should cover migration from schema 1, explicit source
statuses, result consistency, rollback, one-time completion, and immutable
completed records. Never infer a source status from an error message.

## Autonomous development workflow

Repeat this loop:

- **Phase A — Find work:** inspect repo/Git state and identify the highest-value
  unfinished issue: critical bugs, safety/security, incorrect update detection,
  data integrity/reliability, missing tests, GUI usability/accessibility,
  performance, documentation, polish. Do not invent work for commits.
- **Phase B — Plan:** state the problem, affected files, expected behavior,
  regressions and proving tests. Choose small, independently verifiable tasks.
- **Phase C — Implement:** smallest coherent change; no unrelated refactors or
  new dependencies.
- **Phase D — Test:** run focused then full checks and static scans.
- **Phase E — Independent review:** critically re-check assumptions, races,
  cancellation, error handling, cleanup, privilege/process boundaries,
  package-manager safety, data consistency, GUI responsiveness, Linux
  compatibility and test quality. Try to break your own change.
- **Phase F — Repair:** fix findings, add regressions, rerun checks. If the same
  failure persists after three meaningful attempts, document it and move on only
  if safe.
- **Phase G — Commit and push:** commit only one completed, verified, reviewed
  task at a time. Use conventional commit messages. Never amend, rewrite or
  delete existing commits without explicit approval.
- **Phase H — Continue:** confirm clean working tree, update
  `DEVELOPMENT_LOG.md` (and `CLANKER_COMPLIANCE.md` when evidence changes), then
  select the next task. Do not stop after one task while safe work remains.

## Git permissions

Authorized by the project owner:

- Modify/create/delete project files as needed for approved scope.
- Run tests, audits, formatting and local commits.
- **Push verified commits to the existing public GitHub repository**
  (`origin`, `https://github.com/skidadelpiladel/CachyPilot.git`), including
  completed feature branches when appropriate.
- Verify the committed files and the remote commit after pushing.

Requires explicit human approval first:

- Publishing a GitHub release.
- Changing repository visibility, permissions, settings or deleting remote
  branches.
- Force pushing, rewriting published Git history or deleting user commits.
- Submitting the project to Hack Club or filling Clanker forms.
- Installing system packages, running privileged/destructive commands, or
  touching credentials/external accounts.

Before every push run `git pull --rebase <remote> <branch>` if the branch exists
remotely (or inspect remote refs for an empty repo). If push fails, investigate;
never force push. Do not accumulate a long series of tasks in one commit.

## Stop conditions

Stop and request human review if:

- A critical/high-severity security issue cannot be resolved safely.
- A requirement is ambiguous and could affect system safety.
- Real package execution, privilege escalation or credentials are required.
- A destructive, irreversible, privileged or external-account action is needed.
- Changes require pushing/publishing/submission beyond the authorized scope.
- Unexpected user changes cannot be safely isolated.
- The environment cannot verify an important requirement.

Passing tests alone do not prove release readiness.

## Release-readiness gate

Human release review is appropriate only when: core app works; update detection
is reliable; pacman/AUR/Flatpak behavior is tested; safety rules hold;
simulation-only status is clear; GUI is usable; docs are accurate; automated
tests/static checks pass; no known critical/high defects remain; Clanker
compliance is reviewed; and remaining human actions are listed.
