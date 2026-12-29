# fx-microskills: skills for AI agents

<img src="docs/images/logo.svg" alt="microtools logo" width="128">


This repository holds the user-level instructions, skills and curated scripts used with [fx-microharness](../../microagent/fx-microharness/) (MICA) across every project. The user-level config dir `~/.config/fx-agents/` symlinks to it, so everything here applies in every microspace.


## Contents

- **What stays here:** only what documents or drives a compiled feature of the harness
- **The ways of working** (roles, general rules and skills, the git, build and release scripts, the queue code) moved to fx-agentic-wow, which has its own release
- **The record** of what moved, and why, is in the design of item 094500 in fx-agents-arch

| Path                       | Linked as                               | What MICA does with it                                                                                                |
| -------------------------- | --------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `AGENTS.md`                | `~/.config/fx-agents/AGENTS.md`         | Injects it into every system prompt; it gives the agents their name, Micah                                            |
| `rules/*-rules.md`         | `~/.config/fx-agents/rules/`            | Injects each rule into the system prompt; front-matter `paths:` globs say which files a rule applies to               |
| `skills/*/SKILL.md`        | `~/.config/fx-agents/skills/`           | Lists each skill's name and description in the system prompt; the model reads the body only when a skill is triggered |
| `safe-scripts/*.py`        | `~/.config/fx-agents/safe-scripts/`     | Offers each as a tool that runs **on the host, unsandboxed, with no approval prompt**                                 |
| `unsafe-scripts/*.py`      | `~/.config/fx-agents/unsafe-scripts/`   | Offers each as a tool that runs inside the sandbox, or, with `unsandboxed: true`, on the host behind a y/N prompt     |
| `tests/`, `pyproject.toml` | ---                                     | pytest suite for the curated scripts (not linked)                                                                     |


## Tests on GitHub

- **CI runs the tests by hand:** the Actions tab, "Run workflow", for `.github/workflows/ci.yml`
- **It runs** `uv run pytest` on a macOS runner, with the 100% coverage floor, and fails on any skipped test


## Design

- [Functional design](docs/functional-design.md): what the repo does for the user and the agents, and why
- [Technical design](docs/technical-design.md): the layout, the script contract, the installer and the tests
- [Sandbox split](docs/sandbox-split.md): which tests run inside the sandbox and which outside it


## Rules and skills

- **What the system prompt leaves to this repo:** fx-microharness's `SYSTEM-PROMPT.md` keeps the harness facts, and the tool policy lives here
  - `rules/tool-policy-rules.md` (always loaded): the harness part of the tool policy
  - `skills/fx-agents-config`, `skills/fx-agents-install` and `skills/fx-agents-migrate`: the harness's settings, the installer and migrations
  - `skills/fx-macromail-micro-skill` and `skills/fx-agents-start`: how to send mail and start agents (the practice of who mails whom, and when, moved)
- **An unscoped rule costs every request,** so a rule that is not needed everywhere takes `paths:` globs, or becomes a skill
- **A skill's `description` is its manifest line:** keep it to a short "Use when ..." line; the full list of triggers goes in the first paragraph of the `SKILL.md`, where the model reads it once the skill is chosen


## Scripts

- `cache-report` (safe) is read-only: each agent's cache writes per call and cache hit rate, from the `usage` lines of the microcore log
- `mail-check`, `mail-read`, `mail-send`, `mail-reply`, `mail-archive` and `mail-keep` (unsafe tier) are tools for `fx-macromail`'s own mailbox, and always run sandboxed
- `_git.py`, `_links.py`, `_repo_config.py`, `_run_argv.py` and `_stage_gate.py` are shared helpers in `safe-scripts/`, with no front matter, so MICA doesn't offer them as tools; the scripts of the other tier import them from there
- `_git.py` keeps only `microspace_root` and `boolean_arg`; the full module and its tests (`tests/test_git_helpers.py`, `tests/conftest.py`) are in commit `c95dbb7`, for fx-agentic-wow to copy from
- MICA runs curated scripts with its own resolved interpreter (`[toolbox] python-path`) as `python3 -I <script>`, never through uv, with the published arguments passed as `--name value` flags (non-string values as JSON text)
  - so the scripts use the **standard library only**, and they find the repo through `MICA_MICROSPACE_ROOT`, which MICA always sets


## Security model

Safe scripts run unsandboxed in every microspace, so the only gate is human review of this repo. The reported scripts, which also record every run, moved to fx-agentic-wow with the other ways of working.

**WARNING: this is a dangerous repo for an AI to edit.**
- The microspace config gives the AI read-write access to `safe-scripts/` and `unsafe-scripts/`, because this repo is where they are written and reviewed
  - the user-level script folders link into the installed release, which no agent can write, so a change reaches agents only when it is released (see `.microspace/AGENTS.md`)
- Scripts that run on the host, unapproved, in every microspace
- Treat every AI-authored change to them as hostile until reviewed line by line; the review is the only defence

Defences that remain:
- The config still denies writes to `$/` by default, so `.git/` and any new top-level file are read-only; the script dirs are allowed only as an explicit, deliberate exception
- The user-level config grants only read access to `~/.config/fx-agents/safe-scripts/`, and `unsafe-scripts/`, so the symlinks can't be used to write to them from another microspace
- Every change lands as a git commit on a reviewed diff; `git log` on the script dirs is the audit trail

Change the scripts by hand where you can (or with an approved unsandboxed edit), and always review the diff before committing.


## Installing without the source

The [`fx-agents-install`](skills/fx-agents-install/SKILL.md) skill and its script, `skills/fx-agents-install/fx-agents-install.py`, install the whole suite on a laptop without its source: each repo's latest release, from its GitHub release assets, checked against `SHA256SUMS`. The design is fx-agents-arch's `docs/binary-distribution-design.md`; its asset table is the catalogue the script holds.

- A single file, run with `uv run`, needing only `gh` and `uv`; `--help` prints the bootstrap for a new laptop
- `--all`, named repos, `--list`, `--usb-iphone IPA` (the FXIsoscope `.ipa` you built on this laptop, installed on an iPhone connected by cable, with Xcode's `devicectl`; `--device` picks one of several phones; without Xcode it points to Apple Configurator), and `--serve-iphone IPA` (that `.ipa`'s install page, served over the tailnet while it runs); the `.ipa` is never downloaded, because its provisioning profile lists private device ids and is not on GitHub
- **It keeps no record:** `--list`, and the up-to-date check before an install, look at what is installed: a program's `--version`, an app's `CFBundleShortVersionString` (and whether FXMacroscope's `macs` is in `~/.local/bin`), `uv tool list` for fx-macromail, and the versions fx-microskills' `current` points at. A missing one shows as `not installed`, an unreadable one as `unknown (why)`
- **The user config folder** is `~/.config/fx-agents/` (`$XDG_CONFIG_HOME/fx-agents/` when set)
  - older versions are kept
  - nothing is linked into the user config folder
- fx-microskills is unpacked to `~/.local/share/fx-microskills/<version>/` and the user config folder's links point at its `current`
  - a link that points anywhere else (a source checkout) is moved to `current` by the next install
  - until then the install counts as out of date
  - only a real file or folder is left alone
- **fx-microharness's shipped files:** this repo's top level holds `microspace.toml` and `SYSTEM-PROMPT.md`, each under a header holding the sha256 of the rest; the installer links them into the user config folder like `rules/` (an unedited real file is replaced, an edited one is first saved as `<name>.before-link`, a headerless one is kept); a change to the defaults is a release of this repo, with no fx-microharness build
  - after editing one, the header test prints the first line to put back
  - the config reference is `skills/fx-agents-config/config-reference.md`, made with `fx-microharness --reference --defaults microspace.toml`
- **Retired links:** the installer removes a user config link to `reported-scripts` or `roles` that points into an installed release (both moved to fx-agentic-wow, 063610); a real folder or a checkout's link stays
  - an older fx-microharness tarball that still carries the files is installed as before (a link is left alone, a real file written or replaced); newer ones carry neither. Missing shipped defaults make fx-microharness out of date
- **Archiving what a new version can't read:** before switching a program to a new version, the installer runs the new program's `--check-data` (every program in a Rust tarball; an app's own binary inside its downloaded bundle; fx-macromail through `uv tool run --from <wheel>`), which prints a JSON line `{"path", "reason"}` for each file it can't read and exits 0 (all current), 1 (listed some) or 2 (the check failed). The installer moves exactly what is listed to `$(user-state)/archive/<UTC YYYYMMDDHHMMSS>/` (`~/.local/state/fx-agents/archive/`), each under its original absolute path, with a `MANIFEST.md` (original path, program and version, reason); one folder per run. A check that exits with anything but 0 or 1 (a panic's 101 too) unless stderr plainly rejects the flag, won't run, or prints an unreadable line stops that program's install, and it never moves the home folder, the archive, or what holds them. A program without the flag installs as before, and the summary says `not checked`; the installer never launches an app whose binary doesn't hold the text `check-data` (a GUI app would just open); command-line programs are always asked, since one that lacks the flag rejects it. The [`fx-agents-migrate`](skills/fx-agents-migrate/SKILL.md) skill carries back what's worth keeping
- **One-off upgrades:** `skills/fx-agents-install/upgrades/` holds scripts for data steps a program won't do itself (`agents-dir.py` moves every `convos/` to `agents/`: macrospaces, scratch and anonymous stores, under flocks on every `mica.lock`). Each is standard library only, run as `python3 -I`, starts with `# upgrade: NAME` and `# requires: REPO >= VERSION`, and takes `--microspace`, `--root`, `--all-quiet` and `--dry-run`. At the end of every run, even when every program is up to date, the installer runs each one whose record isn't complete and whose `REPO` is installed at `VERSION` or later, with `--all-quiet` (a live session anywhere stops the whole run and nothing moves; the installer prints the command to run later, and still exits 0). The record is `$(user-state)/upgrades/NAME.json`, whose schema `upgrades/_record.py` holds for every script and the installer
- `--prefix DIR` installs under `DIR` instead of the home directory, as the tests do


## Releasing

- In the test stage, the tester runs `uv run pytest` on the release commit, then on a pass the `queues` tool's `tested` command (`ID COMMIT TREE`) records the result
- In build-release, the `queues` tool's `release-check` command (`ID COMMIT TREE`) runs before `vX.Y.Z` is tagged, and no tests run at release

After tagging `vX.Y.Z` and pushing, build this repo's assets from the tag and publish them:

```bash
mkdir -p tmp/release/X.Y.Z
git archive --format=tar.gz -o tmp/release/X.Y.Z/fx-microskills-X.Y.Z.tar.gz vX.Y.Z AGENTS.md microspace.toml SYSTEM-PROMPT.md rules skills safe-scripts unsafe-scripts
git show vX.Y.Z:skills/fx-agents-install/fx-agents-install.py > tmp/release/X.Y.Z/fx-agents-install.py
```

Then publish them with fx-agentic-wow's `publish-release` reported script, with `version` X.Y.Z and `assets` `tmp/release/X.Y.Z`. The tarball holds those paths at its top level, with no wrapping directory, and no macOS metadata: `git archive` adds no AppleDouble `._*` files (macOS's `tar` does, unless run with `COPYFILE_DISABLE=1` and `--no-mac-metadata`), and the installer skips any `._*` or `.DS_Store` it finds anyway, with a warning; `fx-agents-install.py` sits beside it, so a new laptop can download the installer alone.


## Tests

```bash
uv run pytest
```

Each script's test runs it in-process; `fx-agents-install`'s tests use fake releases and a temporary `--prefix`, so they never touch the real home directory. Coverage of `safe-scripts/` and `skills/` must be 100%.


## Product backlog

- This repo has no backlog of its own: its items live in the suite-wide backlog, in [fx-agents-arch](../../_common/fx-agents-arch/)'s `docs/product-backlog/`, with titles prefixed `[misk]`
- To file a new item or change an existing one, send `arch` a macromail with a title and a description; arch files it
