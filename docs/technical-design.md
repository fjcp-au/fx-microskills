# fx-microskills technical design

This document says how fx-microskills is built: its layout, the contract each curated script keeps, the shared helpers, the installer and the tests. What it does and why is in [functional-design.md](functional-design.md).


## Layout

| Path                     | Holds                                                                                             |
| ------------------------ | ------------------------------------------------------------------------------------------------- |
| `AGENTS.md`              | User-level instructions, injected into every system prompt                                        |
| `rules/`                 | `tool-policy-rules.md`, the harness part of the tool policy                                       |
| `skills/<name>/SKILL.md` | One skill each; `fx-agents-install/` also holds the installer and its `upgrades/`                 |
| `safe-scripts/`          | Curated scripts run on the host with no prompt, and their shared helpers (`_`-prefixed)           |
| `unsafe-scripts/`        | Curated scripts run in the sandbox, and a call with `unsandboxed: true` on the host               |
| `docs/`                  | These designs, the sandbox split and dated reviews                                                |
| `.microspace/`           | MICA's config for this microspace, and the macromail folder                                       |

- The top-level `README.md` links each part and states the guard rails.
- `pyproject.toml` pins Python 3.14 and has no runtime dependencies; the dev group holds pytest and coverage.


## Script contract

- **Front matter:** each curated script starts with a `# ---` block of `# description:`, `# args:` (a list of `name` entries), `# stdout:`, `# timeout:` and `# when:` lines; MICA reads it to offer the script as a tool
- **Arguments:** published arguments reach the script as `--name value` flags; non-string values arrive as JSON text
- **Interpreter:** MICA runs each script as `python3 -I <script>` with its own resolved interpreter (`[toolbox] python-path`), never through `uv`; a script therefore uses the standard library only
- **Repo root:** a script finds the microspace through `MICA_MICROSPACE_ROOT`, which MICA always sets, and never the working directory
- **No symlinks:** `_`-prefixed shared helpers live in `safe-scripts/`, and a script of another tier imports them from there
  - It puts its own folder's sibling `safe-scripts/` first on `sys.path`, built from `__file__` without resolving links
  - No script folder holds a link, so every tier runs the same code

Each tier differs only in how MICA runs it: safe and reported scripts run on the host with no prompt (reported ones also record each run), and an unsafe script runs in the sandbox, and a call with `unsandboxed: true` runs on the host behind a y/N.


## Shared helpers

- **`_git.py`:** `microspace_root` and `boolean_arg`, which the mail scripts and `_stage_gate.py` import from `safe-scripts/`
  - the git calls and checks the git scripts shared moved to fx-agentic-wow (063610); the full module is in commit `c95dbb7`
- **`_links.py`:** the link check. It opens the real root, then each component with `O_NOFOLLOW` relative to the one before (through `os.open` with `dir_fd`), and names the first link it finds; `git-commit` uses it for the links it commits
- **`_repo_config.py`** (in `safe-scripts/`, used by the unsafe and reported tiers): reads and checks a repo's `.microspace/*.toml` files, refusing a key the script doesn't know, and reports a missing or wrong file as a one-line `ERROR:`
- **`_run_argv.py`** (in `safe-scripts/`, used by the wrappers below): runs an argv, never a shell, prints its output and returns its exit code; also the checks that keep a model's ids and addresses from reading as flags



## The installer

`skills/fx-agents-install/fx-agents-install.py` is one file, run with `uv run` (`#!/usr/bin/env -S uv run --script`), with no dependencies beyond the standard library, `gh` and `uv`.

- **Catalogue:** a tuple of `Entry` records (short name, repo, kind, and for apps the app name, CLI name and commands); each `Kind` (Rust program, app, Python wheel, skills, iPhone app) has one installer and one looker
- **Layout:** a `Layout` dataclass holds the home directory (or `--prefix` for tests), the user config folder (`XDG_CONFIG_HOME` aware) and the state folder
- **Verify:** each asset is checked against `SHA256SUMS` before it is placed; `._*` and `.DS_Store` files are skipped with a warning
- **Shipped files:** `microspace.toml` and `SYSTEM-PROMPT.md` carry a header with the sha256 of the rest; an unedited copy is replaced, an edited one kept
- **Shipped files from microskills:** this release carries the two files at its top level, copied from fx-microharness's assets with a header; the installer links them into the user config folder like `rules/`, and a fx-microharness install leaves a link alone
- **Data check:** before a switch, the new program's `--check-data` prints one JSON line `{"path", "reason"}` per unreadable file and exits 0 (all current), 1 (some listed) or 2 (the check failed); other exit codes stop that program's install
- **Archive:** the listed files move to `$(user-state)/archive/<UTC stamp>/`, under their original absolute paths, with a `MANIFEST.md`
- **Upgrades:** each script in `upgrades/` starts with `# upgrade:` and `# requires:` lines, is standard library only, and writes its record to `$(user-state)/upgrades/<name>.json` (the schema is in `upgrades/_record.py`); the installer runs those whose record is incomplete and whose required program is installed at the version or later
- **Looking, not recording:** `--list` and the up-to-date check ask each program for its version; nothing is stored apart from the links and the archive

The distribution design is fx-agents-arch's `docs/binary-distribution-design.md`; its asset table is the catalogue the script holds.


## Tests

- **Runner:** `uv run pytest`, with coverage on `safe-scripts/`, `unsafe-scripts/` and `skills/`, branch coverage on, and a floor of 100 percent
- **Git scripts:** each runs in-process against a throwaway repo with a bare `origin` (`tests/conftest.py`); `publish-release` runs with a fake `gh` on `PATH`
- **Installer:** fake releases and a temporary `--prefix`, so the real home directory is never touched
- **Front matter:** `test_front_matter.py` checks that each curated script's header is valid YAML with a description and args, and that no script uses the retired `report` key
- **Sandbox:** `test_sandbox.py` checks the sandbox detection against stubbed kernel answers, including when the library can't be loaded
- **Sandbox state:** a `sandbox_state` fixture in `conftest.py` sets the sandboxed or unsandboxed state for a test


## Decisions

- **Scripts, not git:** the agents never run git themselves, so the sandbox can keep `.git/` read-only
- **Standard library only for curated scripts:** no install step, and the interpreter MICA resolves is enough
- **Trust in config is trust in review:** a repo's checked config names no program; cargo options and `build.rs` remain part of the repo's trust, as its own tests already are
- **Failures name their cause:** scripts print a one-line error rather than a traceback, and refuse rather than guess
