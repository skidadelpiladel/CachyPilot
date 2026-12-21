# CachyPilot

A native PySide6 desktop application for inspecting a CachyOS system and its
software sources. CachyPilot is built around one job: **keeping software
updates understandable and safe**.

This is an early foundation. The application is **read-only**: it reports
system information and lists installed packages. It cannot install, upgrade or
remove anything yet, and it never runs privileged commands.

## Current capabilities

- Prints the original terminal banner (name, version, kernel, hostname,
  architecture, distribution).
- Detects the running system from `uname` and `/etc/os-release`.
- Discovers supported package sources: **pacman**, **AUR helpers** (`paru` or
  `yay`) and **Flatpak**.
- Lists installed packages through read-only local database queries:
  - pacman native/repository packages: `pacman -Qn`
  - AUR helpers (`paru`/`yay`) foreign packages: `-Qm`
  - Flatpak apps: `flatpak list --app --columns=application,version`
- Labels each package with the source it was reported by: repository
  packages appear only as `pacman`, foreign packages only as `aur`. When no
  AUR helper is installed, the dashboard explains that the AUR source is
  unavailable and foreign packages are omitted rather than mislabelled.
- Shows backend availability and version in the dashboard.
- Provides a minimal SQLite store (`cachypilot.database`) with a versioned
  schema and key/value metadata. It is implemented and tested but **not yet
  integrated into application startup**, so the app does not persist state.
- Refuses to start the GUI as root.

## Not implemented yet

- Package installation, upgrades and removal.
- Repository synchronisation (`pacman -Sy`, `-Syu`).
- AUR builds.
- Update planning, scheduling, or an audit/history system.
- Persisting application state from the GUI. The SQLite layer exists, but no
  page opens or writes the database yet.
- Service management. Services were removed from scope: CachyPilot focuses on
  software updates.

The backend interface defines `install()`, `upgrade()` and `remove()` only so
they can fail loudly with `BackendMutationNotSupported`. No mutating code path
exists.

## Safety model

- `shell=True` is never used. Every command is an argv list executed through
  `cachypilot.system.shell`.
- The GUI refuses to run with an effective UID of 0
  (`cachypilot.app.create_application`).
- All current backend commands are read-only. No command is run with `sudo` or
  `pkexec`, and privileged operations are not silently executed.
- Package removal is not implemented and is rejected by design.
- Signature verification is never bypassed.
- System inspection (`cachypilot.system`) is separate from package backends
  (`cachypilot.backends`), and both are separate from the UI.

## Requirements

- Linux (developed on CachyOS, Arch-based)
- Python 3.14
- [uv](https://docs.astral.sh/uv/)
- PySide6, installed into the project virtual environment

Optional at runtime, depending on the backend: `pacman`, `paru` or `yay`,
`flatpak`.

## Development setup

```bash
uv venv --python 3.14
uv sync
```

Run the application:

```bash
uv run python main.py          # banner, then the GUI
uv run python main.py --info   # banner only
uv run python main.py --version
```

Or, once installed into the environment:

```bash
uv run cachypilot
uv run python -m cachypilot
```

Run the tests and linter:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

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
    models.py                  # BackendKind, Package
    errors.py                  # exception hierarchy
  system/
    info.py                    # uname and /etc/os-release detection
    shell.py                   # argv-only subprocess runner
  backends/
    base.py                    # PackageBackend contract, Capability, parsing
    pacman.py                  # pacman -Qn (native packages only)
    aur.py                     # paru/yay -Qm
    flatpak.py                 # flatpak list
  database/
    store.py                   # SQLite migrations and key/value metadata
  ui/
    main_window.py             # sidebar + stacked pages
    pages/dashboard.py         # system and backend overview
    pages/packages.py          # installed package table
    widgets/status_card.py
    resources/style.qss
tests/
  test_system_info.py
  test_shell.py
  test_backends.py
  test_database.py
```

## Design notes

- **src/ layout** so the package must be installed to import it, which keeps
  tests honest.
- **The UI never shells out.** It talks to backend objects; backends talk to
  `system.shell`.
- **`system/` vs `backends/`.** Detection is independent of package
  modification, and backends advertise capabilities instead of assuming them.
- **Sources partition installed packages.** pacman reports native (`-Qn`)
  packages, the AUR backend reports foreign (`-Qm`) packages, so a package is
  not shown twice under two different sources.
- **SQLite is deliberately tiny.** One `meta` table and forward-only
  migrations. A richer schema belongs with the update-planning feature, not
  before it.
- **No service management.** Removed from scope in favour of software updates.
