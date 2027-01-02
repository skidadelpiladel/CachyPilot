# CachyPilot Development Log

Chronological record of completed tasks, decisions, bugs, test results,
limitations and commits. Keep entries concise; do not duplicate old details.

## 2026-12-21 — Initial Update Intelligence
- Added pure, configurable total-volume analysis: 100 updates recommends review;
  200 identifies a large batch and recommends review. Explanations clarify that
  volume alone does not indicate danger. Dashboard displays the result.
- Advisory coverage explicitly distinguishes unavailable from checked with no
  matching advisories. No advisory provider is integrated; high-priority and
  urgent levels therefore require future verified evidence and are not emitted.
- Added threshold, malformed input, source failure and advisory coverage tests.
  Full suite: 357 passed; Ruff, formatting and lock checks clean.

## 2026-12-21 — Repository audit and startup database initialization
- Audited package discovery/backends, update aggregation, execution, UI workers,
  persistence, docs and tests. Highest-impact safe gap: the implemented SQLite
  metadata store was never initialized by the application, despite README
  describing a working store. Check history/settings, accessible distribution,
  and stronger Flatpak output validation remain unfinished; no safety issue
  requiring real package operations was found.
- Startup now initializes/migrates the database and stamps the app version;
  README reflects that behavior. Added ordering regression test.
- Verification: focused 8 tests; full suite 338 passed; Ruff and format clean;
  `uv lock --check` clean.
- Additional database audit found `sqlite3.executescript` implicitly commits,
  defeating rollback across multiple schema migrations. Migrations now execute
  statement-by-statement inside an explicit transaction; a two-migration failure
  test proves schema and version roll back together. Full suite: 339 passed;
  Ruff, format and lock checks clean.
- Flatpak parser now rejects malformed refs, blank available versions/origins,
  and extra output columns while retaining blank installed versions as unknown.
  Added malformed-row regression cases; focused 94 and full 343 tests pass.
- The package source filter now persists through the initialized metadata store
  and restores on launch. Database ownership is passed from startup to the
  window, avoiding page-level DB creation/migration. Full suite: 344 passed;
  Ruff, format and lock checks clean. Full update history remains unimplemented:
  it needs a deliberate representation for per-source failures and warnings.

## 2026-12-21 — Baseline and initial read-only foundation
- Commit `0d0ce84` (`feat: scaffold read-only PySide6 foundation`) established
  the `src/` package, system info, argv-only shell runner, minimal backends,
  SQLite store, PySide6 shell, tests and README on branch
  `feature/update-detection`.
- All package access is read-only; mutating backend methods raise
  `BackendMutationNotSupported`; GUI refuses effective UID 0.

## 2026-12-21 — Update detection, review/planning and simulated execution (prior work, initially uncommitted)
- Implemented read-only update detection across pacman (`checkupdates`), AUR
  helpers (`paru`/`yay -Qua`) and Flatpak (`system` and `user` installations),
  with per-source statuses, partial-failure warnings, ANSI stripping and
  identity `(source, package_id, installation)`.
- Added selection validation and non-executable `TransactionPlan` creation:
  explicit confirmation, freshness window, full-system pacman enforcement,
  source/availability checks, Flatpak scope validation, AUR/ignored/partial
  warnings.
- Added simulation-only execution layer: `ExecutionService`, explicit
  confirmation boundary, freshness and timestamp checks, process-inspection
  outcomes, in-process execution lock, cancellation lifecycle, backend result
  validation, structured errors/progress/logging, and
  `SimulatedExecutionBackend`.
- Added GUI transaction review and clearly labelled **SIMULATION ONLY** preview
  with background worker, cancellation and close-while-running handling.
- Milestone 4.1 audit hardening (F1–F8): service-owned max age and clock-skew
  tolerance; cancellation armed before validation and honored through
  finalization; fail-closed process inspection (`clear`/`conflicts`/`incomplete`)
  with `/proc` edge-case handling; process-wide in-process lock; Flatpak scope
  enforcement in planning and execution; exact simulated-backend type allowlist
  and result validation; expanded tests/static isolation checks; README
  corrections and `UpdateManager` key annotation fix.
- Verified before this session: 276 tests passing; Ruff lint/format and
  `uv lock --check` clean. Work remained uncommitted at session start; this
  session reviews and commits it in coherent history.

## 2026-12-21 — Autonomous session start: permanent files and baseline verification
- Read repository, README, code, tests and Git state (branch
  `feature/update-detection`; HEAD `0d0ce84`; remote `origin` public but empty
  at start; no staged changes; prior milestone files modified/untracked).
- Re-ran baseline checks without modifications: `uv run pytest -q` → 276 passed;
  `ruff check .` clean; `ruff format --check .` clean; `uv lock --check` clean.
- Fetched official Clanker rules from `https://clanker.hackclub.com/` and
  confirmed public repository status via GitHub API (`private: false`).
- Created permanent files: `AGENTS.md`, `CLANKER_COMPLIANCE.md`,
  `DEVELOPMENT_LOG.md`. Clanker statuses are evidence-based; human actions and
  unverified items are explicitly marked. No fabricated screenshots or Hackatime
  evidence.
- Identified first follow-up fixes (to implement after committing the verified
  prior work in coherent commits):
  1. Backend installed-package queries can raise raw `CommandError` that
     `PackagesPage.refresh` does not catch (`BackendError` only), risking an
     unhandled GUI exception on command launch/timeout failure.
  2. `ExecutionService` backend-result validation does not validate `log`/
     `messages` container contents or timezone compatibility; malformed results
     could escape as uncaught exceptions instead of structured
     `invalid_backend_result` failures.
  3. Further review: Flatpak stale warnings on unavailable executable, planning
     future-timestamp validation, GUI robustness/accessibility, update detection
     coverage and distribution/licensing prep.

### Completed follow-up: backend query failure handling
- **Bug:** `PackageBackend.run_query()` let `CommandError` (command launch
  failure/timeout) escape as a non-`BackendError`; `PackagesPage.refresh()`
  caught only `BackendError`, so an installed-package refresh could propagate an
  uncaught exception into Qt and abort the refresh.
- **Fix:** `run_query()` now wraps `CommandError` in `BackendQueryError` with
  backend context. `PackagesPage.refresh()` also isolates unexpected per-backend
  exceptions so other sources still populate the table and the problem is shown
  in the summary.
- **Regression tests:** added backend query command-failure wrapping test and
  two offscreen UI tests (command failure plus partial success; unexpected
  backend exception isolation).
- **Verification:** `uv run pytest -q` → 279 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: report backend query failures without crashing UI`.

### Completed follow-up: malformed backend result validation hardening
- **Bug:** `ExecutionService._validate_backend_result` did not validate
  `messages`/`log` container contents or timestamp timezone awareness, and did
  not guard validation itself. Malformed results (non-tuple/non-string
  logs/messages, naive or mixed naive/aware timestamps, invalid entry
  message/error types) could escape as uncaught exceptions instead of a
  structured `invalid_backend_result` failure.
- **Fix:** validation now requires timezone-aware `started_at`/`finished_at`,
  tuple-of-string `messages`/`log`, string entry messages and structured/null
  entry errors; the validation call is defensively wrapped so malformed backend
  output becomes a structured failure.
- **Regression tests:** expanded adversarial backend-result cases covering
  naive/mixed timestamps, non-tuple and wrong-element logs/messages, invalid
  entry message/error types.
- **Verification:** `uv run pytest -q` → 287 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean; static
  forbidden-token scan only matched safety tests/comments.
- **Commit:** `fix: harden execution backend result validation`.

### Completed follow-up: stale Flatpak warnings on unavailable tool
- **Bug:** `FlatpakBackend.list_updates()` raised `UpdateToolUnavailableError`
  before clearing `last_warnings`, so a prior partial-check warning could be
  re-read as belonging to the failed later check.
- **Fix:** clear `last_warnings` before the missing-executable check.
- **Regression test:** list with a partial warning, then make the executable
  disappear and assert warnings are empty after the typed failure.
- **Verification:** full suite → 290 passed (including planner fix below);
  Ruff lint/format and lock check clean.
- **Commit:** `fix: clear stale Flatpak warnings when tool is unavailable`.

### Completed follow-up: reject future update-result timestamps in planning
- **Bug:** `validate_selection`/`create_transaction_plan` relied on
  `UpdateCheckResult.age()`, which clamps negative ages to zero, so a result
  with a future `finished_at` was treated as valid/fresh during planning even
  though execution preparation later rejected it.
- **Fix:** planner now rejects result timestamps more than
  `CLOCK_SKEW_TOLERANCE` (30s, now shared from `transactions`) in the future as
  stale; execution service imports the shared tolerance to avoid drift.
- **Regression tests:** future result rejected by validation/planning with
  `StaleUpdateResultError`; small clock skew within tolerance accepted. Updated
  one execution test setup to build a predating plan directly (service must
  still reject it).
- **Verification:** `uv run pytest -q` → 290 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: reject future update results during transaction planning`.

### Completed follow-up: MainWindow update-worker finish race
- **Bug:** result/failure handlers re-enabled checking before the old
  `UpdateCheckWorker` emitted `finished`. A fast second click could replace
  `_update_worker`; the old worker's `finished` slot then deleted/cleared the
  new worker while it was running.
- **Fix:** `request_update_check` also refuses while an existing worker thread is
  still running; `_on_update_worker_finished` uses `sender()` and only clears
  `_update_worker` when the finishing worker is the current one.
- **Regression tests:** busy old worker rejection; stale worker `finished`
  signal does not clear a newer worker.
- **Verification:** focused UI tests 16 passed; Ruff check/format clean.
- **Commit:** `fix: guard against stale update worker cleanup`.

### Completed follow-up: non-blocking installed-package refresh
- **Bug:** `PackagesPage.refresh()` queried every backend synchronously on the
  Qt UI thread, potentially freezing the window for each backend's full command
  timeout (up to 60s for Flatpak).
- **Fix:** added `InstalledPackagesWorker(QThread)` to perform read-only
  installed-package queries off the UI thread with per-backend error isolation.
  `PackagesPage.refresh()` now starts the worker, disables duplicate refreshes,
  shows loading state, and updates table/summary on completion; MainWindow
  close handling now waits for both update-check and installed-package workers.
- **Regression tests:** offscreen test proves refresh is asynchronous, rejects
  duplicate starts while running, delivers results/callback, and close defers
  until the worker finishes. Updated existing refresh tests to wait for
  background completion.
- **Verification:** `uv run pytest -q` → 294 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: load installed packages off the UI thread`.

### Completed follow-up: non-blocking dashboard backend status checks
- **Bug:** `DashboardPage.refresh()` called `backend.status()` for every
  backend synchronously, running each `--version` command on the UI thread
  during startup and on "Refresh system info" (up to 10s timeout each).
- **Fix:** added `BackendStatusWorker(QThread)` with per-backend failure
  isolation; dashboard caches `BackendStatus` snapshots, shows "checking
  status…" until results arrive, disables duplicate refreshes, and updates
  labels without querying commands from the UI thread. MainWindow close
  handling now also waits for the status worker.
- **Regression tests:** offscreen test proves constructor/refresh returns while
  a blocking status query runs off-thread, shows checking state, ignores
  duplicate refresh, and renders returned status; existing dashboard tests wait
  deterministically for status results. Added defensive payload checks.
- **Verification:** `uv run pytest -q` → 295 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: check backend status off the UI thread`.

### Completed follow-up: ExecutionPreviewDialog worker lifecycle hardening
- **Bugs:** `_on_worker_finished` cleared/deleted whichever worker was
  `self._worker` without checking the signal sender, so a stale `finished`
  signal could clear a newer worker; `start_simulation` checked only
  `isRunning()`, leaving a window before the thread actually starts (or after
  it stops but before the queued `finished` slot runs) in which a second worker
  could replace the first; `closeEvent`/controls used `isRunning()` instead of
  the worker slot, allowing early close or re-enable during that window.
- **Fix:** `start_simulation` requires no active `_worker`; `_update_controls`,
  `cancel_simulation`, and `closeEvent` use worker-slot presence;
  `_on_worker_finished` is sender-aware and only clears/updates controls for
  the current worker while deleting the signaling worker.
- **Regression tests:** duplicate-start rejection while a blocking inspector
  runs; stale worker `finished` signal does not clear a newer worker.
- **Verification:** `uv run pytest -q` → 297 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: harden simulated preview worker lifecycle`.

### Completed follow-up: standalone MIT license and inspection documentation
- **Issue:** `pyproject.toml` declared MIT metadata, but the repository lacked
  a root `LICENSE` file, making open-source terms less explicit.
- **Change:** added standard MIT `LICENSE` (Copyright 2026 skidadelpiladel),
  linked it from README, updated worker description, and refreshed Clanker
  compliance evidence for requirement #3.
- **Process-inspection clarification:** `ProcProcessInspector` intentionally
  ignores unreadable `/proc/<pid>/exe` symlinks. Unprivileged inspection of
  other users' processes routinely fails there, so treating it as incomplete
  would cause constant false incomplete scans (and block simulation). `stat`,
  `cmdline`, `comm` and lock-path read failures still make inspection
  incomplete explicitly. Added a code comment and corrected the README
  conflict-inspection description to match.
- **Verification:** `uv run pytest -q` → 297 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `docs: add MIT license and clarify process inspection`.

### Completed follow-up: close worker start/finish race windows
- **Bugs:** `MainWindow.request_update_check`/`closeEvent`, `PackagesPage.refresh`,
  and `DashboardPage.refresh` checked `QThread.isRunning()`, which is false
  between `start()` and the thread actually running and again after the thread
  stops but before the queued `finished` slot runs. In those windows a second
  refresh could replace the active worker, or closing the window could bypass
  waiting for a pending worker. Because the refresh properties also used
  `isRunning()`, close handling could miss a just-started worker.
- **Fix:** guard refresh/request/close logic on worker-slot presence
  (`_update_worker`, `_installed_worker`, `_status_worker`), and make
  `is_refreshing`/`is_refreshing_status` reflect the slot. Updated offscreen
  tests to wait for the worker slot to clear (including deterministic
  ExecutionPreview waits) and added no-op-start regression tests for duplicate
  status/package refreshes plus rejection while an update worker exists but is
  not yet running.
- **Verification:** `uv run pytest -q` → 299 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: guard UI background workers before thread start`.

### Completed follow-up: isolate malformed backend update results
- **Bug:** `UpdateManager.check_updates` isolated exceptions raised by
  `backend.list_updates()` but processed the returned list outside the guard.
  A backend returning `None`, a non-iterable, or a list containing non-`Update`
  items aborted the entire check and discarded other backends' results; partial
  items from a malformed backend could also be committed before failure.
- **Fix:** validate that results are lists of `Update` objects and stage each
  backend's deduplicated entries before committing them. Malformed output is
  recorded as a per-source failure while healthy backends still contribute.
- **Regression tests:** non-list return and mixed non-Update items both fail
  individually without discarding the healthy backend's updates or emitting
  partial malformed entries.
- **Verification:** `uv run pytest -q` → 300 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: isolate malformed backend update results`.

### Completed follow-up: validate execution timestamps before arithmetic
- **Bug:** `ExecutionService.prepare()` performed datetime subtraction and
  comparisons on `request.now`, prepare/result/plan timestamps and the injected
  service clock before checking their types/timezone-awareness. Naive or
  non-datetime values raised raw `TypeError`/`AttributeError` instead of a
  typed `InvalidExecutionRequestError`, leaking malformed failures to callers.
- **Fix:** added `_require_aware_datetime` and validate every timestamp before
  any arithmetic/comparison. Non-datetime, naive, or broken-`utcoffset` values
  now fail closed with `InvalidExecutionRequestError`.
- **Regression tests:** parametrized naive/non-datetime values for request
  clock, result `started_at`/`finished_at`, plan `created_at`/
  `result_finished_at`, prepare override clock, and service clock all raise the
  typed error.
- **Verification:** `uv run pytest -q` → 312 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate execution timestamps before arithmetic`.

### Completed follow-up: tolerate malformed `/etc/os-release` encoding
- **Bug:** `read_os_release` catches `OSError` but not `UnicodeDecodeError`; a
  non-UTF-8 `/etc/os-release` would raise during `detect_system_info()` at
  dashboard construction/refresh and could crash the app. Its docstring
  promises returning an empty mapping on failure.
- **Fix:** catch `UnicodeDecodeError` alongside `OSError` so system info falls
  back to the `"Unknown"` distribution instead of failing.
- **Regression tests:** invalid UTF-8 os-release file returns fallback system
  info with empty distro ID.
- **Verification:** `uv run pytest -q` → 313 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: tolerate malformed os-release encoding`.

### Completed follow-up: reject NUL bytes in command arguments
- **Bug:** `validate_argv` accepted NUL bytes inside argv entries; passing such
  an argv to `subprocess.run` raises an unchecked `ValueError` (not wrapped as
  `CommandError`) because POSIX exec disallows embedded NULs.
- **Fix:** `validate_argv` now rejects any argument containing `\x00` with a
  clear `ValueError` before command execution.
- **Regression tests:** NUL bytes in option values and executable paths are
  rejected by `validate_argv`.
- **Verification:** `uv run pytest -q` → 314 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: reject NUL bytes in command arguments`.

### Completed follow-up: regression coverage for inspected edge cases
- **Change:** added tests proving `ExecutionService.execute()` surfaces
  malformed timestamps as typed `InvalidExecutionRequestError` and releases the
  process lock; added `ProcProcessInspector` tests proving unreadable
  `/proc/<pid>/exe` is not marked incomplete while cmdline conflicts are still
  detected when `exe` cannot be read. Refreshed README limitation wording and
  Clanker compliance test evidence (317 tests).
- **Verification:** `uv run pytest -q` → 317 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `test: cover exe inspection and timestamp error paths`.

### Completed follow-up: clear stale dashboard state after failed checks
- **Bug:** `DashboardPage.set_check_error` showed the failure label but kept
  `_last_result`, old per-source update counts, old source-label check results
  and the previous "Last check: <time>" text, so a failed check could still
  display stale update counts as if they were current.
- **Fix:** clear `_last_result` on check error, reset counts via
  `_render_update_counts`, re-render source labels without stale check counts,
  and show `Last check failed`.
- **Regression tests:** failed dashboard check after a successful result clears
  per-source counts, removes old source update counts, and resets last-check
  text.
- **Verification:** `uv run pytest -q` → 317 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: clear stale dashboard state after check failure`.

### Completed follow-up: isolate malformed installed-package backend results
- **Bug:** `InstalledPackagesWorker` passed `backend.list_installed()` items
  straight into the result tuple. A malformed backend returning non-`Package`
  items could raise inside the GUI result slot (`package.backend`), leaking an
  uncaught UI exception and displaying partial/malformed data.
- **Fix:** validate that installed package queries return a list of `Package`
  objects, stage each backend's results, and record malformed output as a
  per-backend problem without adding partial items from that backend.
- **Regression tests:** a pacman backend returning one valid package plus a
  string is isolated; the healthy Flatpak backend's package renders and the
  summary explains the malformed result.
- **Verification:** `uv run pytest -q` → 318 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate installed package backend results`.

### Completed follow-up: isolate malformed backend status snapshots
- **Bug:** `BackendStatusWorker` appended whatever `backend.status()` returned;
  malformed non-`BackendStatus` values were silently filtered out later in the
  dashboard, leaving that source stuck on `"checking status…"` after refresh.
- **Fix:** validate `backend.status()` returns a `BackendStatus`; malformed
  values now synthesize an unavailable status with a clear
  `"status check failed: ... expected BackendStatus"` detail.
- **Regression tests:** backend returning `None` from `status()` renders
  not-available with the validation error instead of staying in checking state.
- **Verification:** `uv run pytest -q` → 319 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate backend status snapshots`.

### Completed follow-up: validate update metadata and backend warnings
- **Bug:** `UpdateManager.check_updates` only checked that backend items were
  `Update` instances. Malformed field types (for example `name=None`) crashed
  later outside the per-backend guard during result sorting, aborting the whole
  check and discarding healthy backends. Updates whose `source` did not match
  the queried backend were accepted and misattributed, and malformed
  `last_warnings` metadata could also escape the guard.
- **Fix:** added `_validate_update` to enforce string metadata, boolean
  `ignored`, valid `BackendKind` source matching the queried backend, and
  non-blank identity/name before staging. Warnings are validated inside the
  per-backend guard; violations isolate only the offending backend.
- **Regression tests:** wrong-source updates, non-string metadata and malformed
  backend warnings each fail individually without discarding the healthy
  backend's updates.
- **Verification:** `uv run pytest -q` → 321 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate update metadata and backend warnings`.

### Completed follow-up: decode malformed command output without crashing
- **Bug:** `SubprocessCommandRunner` used `subprocess.run(..., text=True)` with
  strict decoding. Non-UTF-8 bytes in external command stdout/stderr raised an
  uncaught `UnicodeDecodeError` instead of returning captured output or a typed
  `CommandError`, breaking backend failure isolation.
- **Fix:** pass `errors="replace"` when capturing command text so invalid bytes
  become replacement characters while preserving usable output.
- **Regression tests:** a subprocess writing invalid bytes to both stdout and
  stderr completes successfully with replacement characters in the captured
  output.
- **Verification:** `uv run pytest -q` → 322 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: decode malformed command output without crashing`.

### Completed follow-up: validate installed package and status metadata
- **Bug:** `InstalledPackagesWorker` and `BackendStatusWorker` validated only the
  top-level record class. A backend returning a `Package` with non-string/blank
  fields or a mismatched source, or a `BackendStatus` with a mismatched kind or
  malformed field types, could misattribute data or raise inside UI result
  slots.
- **Fix:** added metadata validators in the workers: packages require non-blank
  string `name`/`version` and a `BackendKind` matching the queried backend;
  statuses require a matching kind, boolean availability, string/None
  executable/version and string detail. Malformed records isolate only that
  backend with a clear error.
- **Regression tests:** mismatched status kind renders unavailable with the
  validation error; malformed package name and mismatched package backend each
  keep healthy Flatpak results while reporting the isolated failure.
- **Verification:** `uv run pytest -q` → 325 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate installed package and status metadata`.

### Completed follow-up: validate planning clocks and result timestamps
- **Bug:** `validate_selection`/`create_transaction_plan` performed age and
  future-timestamp arithmetic directly on `now`, `max_age` and update-result
  timestamps. Naive/non-datetime values raised raw `TypeError`, invalid
  max-age values could silently produce misleading staleness, and results with
  `finished_at` before `started_at` were accepted during planning.
- **Fix:** planning now validates that clocks and result timestamps are
  timezone-aware datetimes, `finished_at` does not precede `started_at`, and
  `max_age` is a positive timedelta. Violations become validation errors, so
  plan creation raises `InvalidSelectionError` instead of leaking raw errors.
- **Regression tests:** naive/non-datetime clocks, malformed result timestamps,
  non-positive/non-timedelta max ages and inverted result timestamps are
  rejected with typed errors during selection validation/planning.
- **Verification:** `uv run pytest -q` → 327 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate planning clocks and result timestamps`.

### Completed follow-up: require strict enum and boolean backend result flags
- **Bug:** `ExecutionService._validate_backend_result` checked top-level status
  with set membership and identity later. Because `ExecutionStatus` is a
  `StrEnum`, a raw string `"succeeded"` passed the status set check while every
  `is ExecutionStatus.*` branch was skipped, allowing a non-enum status through
  validation. Similarly, integer `1` passed the simulated-marker comparison
  against `True`. Malformed results could therefore avoid structured failure.
- **Fix:** validate the top-level status with `isinstance(..., ExecutionStatus)`
  and require the simulated marker to be an actual `bool` before comparing it.
- **Regression tests:** parametrized malformed result cases now include a raw
  string status with valid entries and integer `1` for the simulated flag; both
  become structured `invalid_backend_result` failures.
- **Verification:** `uv run pytest -q` → 329 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: require strict execution result flags`.

### Completed follow-up: validate plan and request structure before execution
- **Bug:** `ExecutionService.prepare` assumed `request.backends` contained
  `PackageBackend` instances and that plan entries/warnings/full-system flag had
  the declared types. A malformed plan entry raised a raw `AttributeError`
  during key validation, and malformed backend lists could raise unexpectedly
  inside planner validation instead of a typed execution error.
- **Fix:** validate before timestamp/selection checks that request backends are
  a tuple of `PackageBackend` instances, plan entries are a tuple of `Update`
  objects, plan warnings are a tuple of strings, and `full_system_upgrade` is a
  boolean; violations raise `InvalidExecutionRequestError`.
- **Regression tests:** non-Update/list plan entries, non-string/list warnings,
  integer full-system flags, non-backend backend items and string backend
  sequences are all rejected with typed errors.
- **Verification:** `uv run pytest -q` → 336 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate plan and request structure`.

### Completed follow-up: validate update manager results in UI worker
- **Bug:** `UpdateCheckWorker` emitted whatever `UpdateManager.check_updates()`
  returned. An injected/malformed manager result (not `UpdateCheckResult`) was
  delivered to `MainWindow`/dashboard slots and could crash UI signal handling
  instead of showing a failed check.
- **Fix:** validate the returned object is an `UpdateCheckResult`; otherwise
  emit the existing failure path with a clear error.
- **Regression tests:** a manager returning `object()` causes the window to
  present an update-check failure, restore buttons and hide no error state,
  without crashing.
- **Verification:** `uv run pytest -q` → 337 passed; `ruff check .` clean;
  `ruff format --check .` clean (56 files); `uv lock --check` clean.
- **Commit:** `fix: validate update manager results in UI worker`.

### Update History database milestone
- Added schema migration 2 for check runs, per-source statuses, and warnings;
  existing schema 1 databases migrate forward while preserving metadata.
- Added typed `SUCCESS`, `FAILED`, `UNAVAILABLE`, and `SKIPPED` source results
  to the update manager and persisted them with separate error and reason fields.
- History completion validates the expected source set and analysis totals,
  derives the overall outcome, and writes completion atomically once.
- **Verification:** `uv run pytest -q` → 363 passed; Ruff clean;
  `ruff format --check .` → 58 files passed; `uv lock --check` clean.

### Web demo foundation
- Added a standalone responsive static dashboard with deterministic Pacman,
  AUR, and Flatpak sample data, simulated check interaction, and working
  Dashboard/Packages/Review/History navigation.
- Documented local serving with Python's standard-library HTTP server. The
  demo does not inspect a visitor's device, execute package operations, or
  connect to the native application. Added a Node built-in sample-data test.

### GitHub Pages deployment preparation
- Added a least-privilege GitHub Actions workflow to publish `web/` to Pages
  from `feature/update-detection`, plus manual setup and expected project URL
  documentation. Pages activation and public deployment remain unverified.

### Web landing page
- Replaced the simulated browser dashboard with a static introduction to the
  native Linux app, with source, safety, documentation, project, and download
  sections. Download links point to the GitHub Releases page; copy states that
  no stable binary is documented. Browser code does not access the visitor's
  system.

### Native packaging foundation
- Added an Arch PKGBUILD using system Python/PySide6, an executable wrapper,
  desktop entry, and optional detection tools. No icon or AppImage artifact is
  available. Packaging remains a pre-release foundation and is not published.
- Documented AppImage Qt plugin requirements and the need for a pinned build
  and cross-distribution artifact testing before claiming support.
- **Verification:** `makepkg --printsrcinfo` passed; `makepkg -f --noconfirm`
  built `cachypilot-0.1.0-1-any.pkg.tar.zst`; archive inspection confirmed the
  launcher, modules, license and desktop entry. Installation/removal was not
  run because no isolated pacman root is available. Node test 1 passed; native
  pytest 363 passed; Ruff, formatting, lock check and diff check passed.

### Package CI and release readiness
- Added an Arch-container workflow for build, archive metadata inspection,
  install/upgrade/launch/removal tests, plus Node/native/lint/format/lock jobs.
- Added `RELEASE_READINESS.md` separating local archive verification from
  pending CI container results and unsupported AppImage/repository claims.
- **0.1.0 prerelease preparation:** recorded successful user-reported manual
  install, launch, functional check, and removal of CI artifact
  `cachypilot-arch-package` on a CachyOS laptop. This does not establish reboot
  persistence or exhaustive platform/feature coverage. Added draft release
  notes and pinned the PKGBUILD source revision.
- **CI repair:** run `50779122696` failed pytest collection on Ubuntu because
  PySide6 could not load `libEGL.so.1`. The checks job now installs `libegl1`
  before pytest; the Arch package job was unchanged. Follow-up run
  `50779797584` passed both checks and Arch package jobs.

### Update History lifecycle integration
- Application startup initializes the database and loads five recent checks
  on a worker thread. Completed update checks are stored with typed source
  statuses and analysis in the update worker; the dashboard displays outcomes.
- Database failures are surfaced without losing update results. Source-filter
  reads and writes run off the GUI thread, with serialized writes. Integration
  tests cover persistence and database-failure isolation.

### 0.1.1 prerelease preparation
- Advanced application, project, lockfile, and Arch package metadata from
  0.1.0 to 0.1.1. Draft release notes include the Update Check History UI and
  keep the simulation-only boundary explicit.
- Clarified that the package target is Arch Linux/CachyOS and the GitHub
  Releases destination will not have a 0.1.1 asset until a release is
  published. No release or tag was created.
- Updated the Arch workflow to inspect the installed module, stylesheet,
  desktop entry, and license, and to exercise an upgrade from the 0.1.0
  package. PKGBUILD source is pinned to the 0.1.1 application source commit
  `bd73af73b6828294091296259ec979003671e1ea`.
- First 0.1.1 workflow run `50815402629` passed the checks job and package
  build/archive inspection, but the Arch lifecycle step failed because the
  container checkout had fallen back to an archive without Git history. The
  workflow now installs Git before full-history checkout. Follow-up run
  `50815794276` passed checks and package build/archive inspection, then failed
  when root Git rejected the builder-owned checkout as dubious ownership. The
  previous PKGBUILD lookup now runs as the unprivileged builder.
- Follow-up workflow run `50816112140` passed both jobs. The Arch job built and
  inspected the 0.1.1 package, upgraded from the 0.1.0 package, launched as an
  unprivileged user, confirmed XDG history creation and preservation on
  removal, and uploaded the `cachypilot-arch-package` artifact.
- GitHub release metadata confirms the published 0.1.0 prerelease asset is
  `cachypilot-0.1.0-0-any.pkg.tar.zst`. The landing page and README now
  distinguish that available prior prerelease from unpublished 0.1.1; the
  Arch workflow now upgrades from the exact 0.1.0 package revision.
- Final workflow run `50817168742` passed both jobs and uploaded one
  `cachypilot-arch-package` artifact containing the 0.1.1 package. It tested
  upgrade from the published 0.1.0-0 package, launch as a normal user, and
  XDG history persistence through removal. The matching Pages build
  `50817168484` also passed.

### Preserve update requests during startup
- A check requested from Dashboard or Packages while startup history loads
  now runs once after the history worker finishes. If history fails, the
  dashboard shows the storage error and the check still runs. Closing the
  window drops a pending startup request.
- Offscreen regressions cover both buttons, successful and failed history
  loading, and closing. All 34 focused tests and all 372 Python tests passed.

### Add a desktop Update History page
- Reused the existing startup and update-check workers to load the latest
  50 saved checks. History displays each check's stored outcome, source
  status, warnings and advisory coverage. The dashboard keeps its five-check
  summary and now scrolls at compact window sizes.
- Offscreen verification covered keyboard navigation, mixed source results,
  loading and storage failures, refresh, and restart persistence. All 50
  focused tests and 373 Python tests passed. Ruff and lockfile checks passed.

### Improve first-beta update review at compact window sizes
- Put Check for Updates above dashboard system information, highlighted the
  primary actions, and shortened package hints to leave more room for rows.
- Made transaction warnings scrollable by keyboard. Saved checks without a
  completed result now display as incomplete in Dashboard and History.
- Compared styled offscreen captures with synthetic data at normal and
  compact sizes. All 67 focused tests and 374 Python tests passed. Ruff and
  lockfile checks passed.

### Bound captured output from package queries
- The shared argv-only runner caps combined stdout and stderr at 16 MiB.
  It stops its query process group on timeout or excess output and reports
  a typed command error. It also disconnects stdin from the terminal.
- Synthetic pipe tests cover the exact limit, excess on either stream or
  across both, and timeout cleanup. All 231 focused tests and 379 Python
  tests passed. No package commands ran.
- A real Python child writing nine bytes against an eight-byte limit produced
  a command error and was reaped with a SIGKILL exit status. All 15 shell tests passed.

### Prepare the 0.1.1 Beta 1 package gate
- Pinned the Arch beta to the frozen app revision
  `6b70906dd5c049ecc9445b61f4828190d58213ba`. The proposed tag is
  `v0.1.1-beta.1`, and the package version is `0.1.1beta1-1`.
- Added a pinned-source workflow dispatch, a digest-checked upgrade from the
  published 0.1.0 package, and an installed-app smoke test using fake sources.
  The workflow keeps the exact tested package and its SHA-256 together.
- Both source-tree smoke phases and lightweight local syntax, version,
  lint, format, and lock checks passed. The Arch package build and installed
  smoke test remain pending in Actions.

### Prepare the published beta download page
- Linked the Beta 1 landing page directly to the public package, checksum,
  and release notes. Added version, compatibility, and install details and
  used four Qt screenshots captured with synthetic data.
- Restored the earlier sample-data demo under `web/demo/`. Checked local
  links, download links, screenshots, keyboard navigation, and the sample
  check in Firefox at desktop and mobile sizes. Pages deployment remains
  pending.

## Native Dashboard visual hierarchy

- Move the update summary, check action and source results to the top of the Dashboard. Apply the demo’s charcoal and green palette with distinct warning rows and visible keyboard focus.

- Group the update total and primary action, give each source its own count card, and place analysis beside recent history. Verified synthetic Qt renders at 1120×720 and 800×540, including the pending partial-result changes in a disposable copy.

- Apply the selected Midnight Blue palette to native widgets and navigation icons. Verified the desktop dashboard matches preview C byte for byte and inspected Dashboard, Packages, History and Review at 1120×720 and 800×540 with synthetic data.

- Refine Midnight Blue typography, sidebar spacing, table density and saved-check list sizing. Replace visible em dashes with separators or N/A while preserving external values. Verified synthetic offscreen screens at both sizes using Adwaita Sans and Adwaita Mono.

- Split History into a saved-check list and compact details. Compare adjacent successful results only. Checked empty, single and mixed histories, keyboard selection and warning scrolling at two sizes in synthetic offscreen Qt.

## Interactive Midnight Blue dashboard

- Show detected update counts and a source share ring for complete checks. Inspect the latest eight saved checks from the keyboard or mouse. Only successful results have bars. Review Packages opens the current result, keeping historical metadata separate.
- Verified the empty, single and mixed cases at 1120×720 and 800×540 with synthetic data. Checked navigation, warning details, package rows and mocked check/refresh paths. Verified the pending partial-check and Mesa guidance in an isolated combined copy.

## Recommendations after source failures

- Recommend review when a package source fails, even for a small known batch. The explanation names failed sources and retains the observed count.

- Flatpak partial checks carry an explicit flag so the recommendation can prompt review without classifying ordinary warnings as failures.

- Save the overall History outcome as partial when a successful source reports an incomplete check, keeping its observed count and warning.

## Contextual graphics guidance

- Suggest reviewing an exact pacman `mesa` update in Packages without changing priority. Failed or partial checks prompt a retry instead. Covered exact matching, ignored updates, source identity and retry precedence with synthetic results.

## Arch candidate provenance and Beta 1 upgrade gate

- Pin the unreleased 0.1.1beta2-1 recipe to a2f187d. Validate the requested SHA before building and check the builder checkout against it. Retain normal CI substitution.
- Seed partial history under checksum-verified Beta 1 and reopen it under the candidate in disposable Arch CI. Keep fresh-install checks separate. Six local source-selection fixtures and shell syntax checks passed without host package operations.

## Browser Packages preview

- Add a filterable subset of fictional updates to the static demo. The Flatpak filter explains why it has no sample rows.

- The browser demo History view shows the latest completed simulation for the current page session using fictional data.

## Flatpak update identity

- Reject app update rows whose application ID conflicts with the ref, avoiding a mismatched package identity in results.

## Conflicting repository update rows

- Reject checkupdates output that lists different versions for one package instead of letting aggregation pick a row. Identical rows still count once.

## Conflicting AUR update rows

- Collapse identical parsed rows and reject conflicting versions or ignored flags from either supported helper.

## Conflicting Flatpak versions

- Report contradictory target versions for the same ref and origin within one installation. Preserve results from the other installation and allow distinct refs.

## Check history timestamp validation

- Reject results with invalid timestamp order, missing timezone information, or a start timestamp that differs from the stored run. The original run remains incomplete and can accept its valid result.

## History source count consistency

- Check persisted counts against the updates for each source, even when the overall total matches. Invalid completion leaves the original run available for a valid retry.

## Update source scope validation

- Reject malformed installation scopes before publishing source results, preserving updates from unaffected sources. Use the same permitted Flatpak scopes in aggregation and planning.

## Unique update sources

- Reject duplicate backend kinds at manager construction to prevent ambiguous source statuses and unpersistable history results.

## Explicit transaction confirmation

- Require boolean True when creating a transaction plan or preparing a simulation. Pure tests reproduce previously accepted truthy values.

## Duplicate update rows in transaction plans

- Reject a malformed result containing duplicate package identities before creating a plan. Repeated selection keys still represent one selected update.

## AUR partial query failure

- Preserve the helper error for exit code 1 even when the same command emits an update row. The synthetic test covers both empty and populated stdout.

## AUR helper overrides

- Reject unsupported explicit helper names before executable lookup. Automatic detection and explicit paru or yay selection remain supported.

## XDG directory validation

- Ignore relative XDG directory overrides so configuration, cache and history do not depend on the launch directory. Absolute overrides remain supported.

## Command timeout validation

- Reject negative and non-finite subprocess timeouts before starting a child. Keep zero as an immediate timeout and preserve the explicit None option.

## Distribution metadata fallback

- Read the vendor os-release file when the default path is missing. Keep locally supplied metadata authoritative and avoid fallback for explicit custom paths.

## Desktop check and selection feedback

- Reuse the dashboard's incomplete-check decision for zero results, including partial checks. Select all shown adds visible rows and is disabled for an empty filter. Preference errors stay in the status bar without replacing saved history.
- Reproduced all three issues with direct mocked callbacks. Added widget regressions with dashboard refresh suppressed for isolated checks.

## Integrated Beta 2 candidate

- Repin the unreleased recipe to 16478fe388f2bfdc71b6f51a9bd9bedeebf448d4 after integrating #34 through #42. Public downloads remain on Beta 1.

- Pinned dispatch 53267783424 failed Git ownership validation in the Arch job container. Scope workspace trust to the two provenance commands for the exact Actions checkout, leaving ancestry and content checks intact.

## Desktop launcher identity

- Share the Midnight Blue icon between Qt, the sidebar and the hicolor theme. Match the desktop file ID and icon name. Check installed icon bytes, Qt rendering and removal in disposable Arch CI.
- The minimal Arch runner returned a null Qt pixmap for SVG in run 53272442112. Ship a 512 px PNG rendered from the vector master so Qt and launchers need no SVG plugin.

## Midnight Blue Packages and History

- Give updates a source toolbar and selection footer, put the installed inventory action beside its status, and give saved checks and the selected report separate panels.
- Verified native sample-data layouts at 1120×720 and 800×540 and added a compact keyboard navigation regression for the update queue.
