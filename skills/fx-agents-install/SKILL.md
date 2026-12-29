---
name:        fx-agents-install
description: "Use when asked to install or update the fx-agents suite, check its versions, or put an fx app on a device, from its GitHub releases."
---


# Install the fx-agents suite from its releases

**Use when** the user says 'update the fx tools', 'update the suite', 'install fx-microharness' (or any other fx program or app), 'is the suite up to date', 'what versions are installed', or 'put FXIsoscope on the work iPhone'. Installs or updates the human's fx-agents suite from its GitHub releases, on a laptop without the source (e.g. the work laptop).


## What it does

- `fx-agents-install.py` (beside this file) installs each repo's latest GitHub release, after checking it against the release's `SHA256SUMS`
- **Where things go:** Rust programs into `~/.cargo/bin/`; FXMacroscope and FXNanovisor into `~/Applications/` (with FXMacroscope's `macs` command into `~/.local/bin/`); fx-macromail with `uv tool install`; fx-microskills into `~/.local/share/fx-microskills/<version>/`, with `current` and the links in the user config folder pointing at it
- **The user config folder** is `~/.config/fx-agents/` (`$XDG_CONFIG_HOME/fx-agents/` when that is set)
- **fx-microharness's shipped files:** a release carries `microspace.toml` (the shipped defaults) and `SYSTEM-PROMPT.md`, each under a header with its hash; they go to the user config folder, never `~/.cargo/bin`
  - each is written when missing and replaced when unedited (the header's hash matches)
  - an edited or headerless one is kept, with "move your changes into" its `.local` file (`microspace.local.toml`, `SYSTEM-PROMPT.local.md`)
  - a release of fx-microskills that carries `microspace.toml` and `SYSTEM-PROMPT.md` at its top level gets them linked into the config folder like `rules/`; a fx-microharness install then leaves a link alone, and needs no copy of them in its tarball
  - an unedited real file is replaced by the link; an edited one is first copied to `<name>.before-link` (a numbered name when that exists); a headerless one stays the user's
- **What it never touches:** the `.local` files, `secrets/`' contents, microspaces or the Keychain
- **A config link into a source checkout** is moved to `current` like any other, and the report names it with its old target (`moved off a checkout: NAME (was TARGET)`); a real file or folder there is the user's own and is left alone
- **Before it switches a program to a new version,** it runs the new program's `--check-data` (for an app, the binary inside the downloaded bundle; for fx-macromail, through `uv tool run`), which lists the files the new version can't read; see "Archiving what a new version can't read" below
- **Before it links a new fx-microskills,** it runs `fx-microharness --check-clashes` over the microspaces of the macrospace, once as things stand and once as the links would stand after the install
  - a name clash (a rule, skill, script or MCP server name at two levels) that only the new version brings refuses the install, lists the clashes, and links nothing
  - a clash the installed version already has does not refuse
  - without `fx-microharness`, a microspace to check, or the flag, it installs as before and the summary says "not checked for name clashes"


## Who owns the linked files, and `--init user --force` (055013, from 222751)

- **fx-microskills owns what the links reach:** `AGENTS.md`, `rules/`, `skills/` and the script folders in the user config folder are links into `~/.local/share/fx-microskills/current/`
  - they change only by a fx-microskills release and this installer, never by editing through the link
  - a change you want goes in fx-microskills, or in the `.local` file beside it (`AGENTS.local.md`, `rules.local/`, `skills.local/`)
- **`fx-microharness --init user --force` is not a way to refresh them:** it writes its own template over the user-level files, and on 2026-12-10 it wrote through the `AGENTS.md` link and replaced fx-microskills' shipped file with a 26-line template, so every agent lost its instructions until a restore
- **To refresh the defaults after an update,** run this installer (`--force` reinstalls what is up to date): it rewrites the shipped files that are unedited and keeps the edited ones
- **`--init user --force` is right only** on a new laptop or a broken folder, for a user-level file that is missing or is a plain file you mean to reset
  - first run `ls -l` on the user config folder: if a file is a link into `fx-microskills`, do not run it
  - afterwards run this installer, to put the links back
- **If a linked file was overwritten,** restore it from the release tag (`git show vX:AGENTS.md` in the fx-microskills checkout), or reinstall the release


## How to run it

It needs the network, `gh`'s login and writes outside the microspace, so run it with `run-shell` and `unsandboxed: true` (the human approves at the prompt). The command:

```sh
uv run ~/.config/fx-agents/skills/fx-agents-install/fx-agents-install.py --all
```

| Request                                | Arguments                                                           |
| -------------------------------------- | ------------------------------------------------------------------- |
| Update everything                      | `--all`                                                             |
| Install or update one or more programs | their addresses or repo names, e.g. `miha`                          |
| What's installed, and what's newer     | `--list`                                                            |
| Reinstall even what's up to date       | add `--force`                                                       |
| Roll back to a named version           | `--version REPO=VERSION` (repeat it), e.g. `--version macs=1.284.1` |
| Make last known good, once             | `--seed-last-known-good` (`--dry-run` first), below                 |
| Go back to last known good, one move   | quit FXMacroscope, run `fx-last-known-good`, below                  |
| Put a whole suite back                 | `--versions-file FILE`: one `repo = version` line each              |
| FXIsoscope onto the work iPhone        | `--usb-iphone IPA` (cable) or `--serve-iphone IPA`, below           |

- `--list` only reads, so it is the first step when unsure what an update would change
- **It keeps no record:** `--list` and the up-to-date check look at what is installed (a program's `--version`, an app's bundle version, `uv tool list`, fx-microskills' `current`); `source` means fx-microskills is linked to a checkout (the home laptop), which is left alone, and `unknown (…)` says why a version couldn't be read
- **Installing the current repo's own release** (the install step of "ship it") is the `install-release` reported script's job, not this one's: it needs no approval prompt
- **Production and last known good** (164851, from 000540):
  - **production** is where it always was: `~/.cargo/bin`, `~/.local/bin`, `~/Applications`, fx-microskills' `current`
  - **last known good** is a complete copy beside it, in `~/.local/share/fx-agents/last-known-good/`
  - **a release goes into production only,** and restarts nothing
  - **the relaunch and folder-picker notices** are as before
  - **what last known good holds:** `bin/` (the suite's own programs), `Applications/`, `uv/` (its own uv tools), `defaults/` and `launch`
  - **its skills** are in `~/.local/share/fx-microskills/lkg-skills/`, and `last-known-good` there links to them, beside `current`
  - **wheels** are kept in `~/.local/share/fx-agents/wheels/`
  - **it is built from each release's own files,** downloaded again and checked against `SHA256SUMS`, never from production's folders
  - **a program that doesn't match,** or that has no release, is named and left out
  - **`--seed-last-known-good`** makes it once, from the versions installed now
  - **production is not copied or touched,** so nothing needs to quit
  - **run `--dry-run` first**
  - **to undo,** delete the folder, `lkg-skills`, and the links `~/.local/bin/fx-last-known-good` and `last-known-good`
  - **`fx-last-known-good`** starts FXMacroscope from last known good
  - **it refuses, with the reason,** if production's FXMacroscope runs, or any program's `--check-data` says it can't read your data
  - **it looks for the app with `pgrep -a -f`:** without `-a`, pgrep leaves out its caller's parents, and every agent runs under FXMacroscope
  - **it refuses too when pgrep can't list processes** (an exit of 2 or more, as in the sandbox): "could not tell whether FXMacroscope is running"
  - **a promotion's check of last known good's folder does the same:** it leaves last known good as it was
  - **a program with no check yet,** or with nothing behind its link, is named, not refused
  - **it sets no PATH or environment variable**
  - **to go back,** quit FXMacroscope and open it as usual
  - **after each production install** the installer says whether last known good can read today's data
  - **no marking by hand:** when a release is about to replace production, the installer first copies production over last known good, if all of these hold
    - production changed more than a day ago
    - an audit-log day after the change has entries
    - the launcher has not run since the change
    - nothing runs from last known good
  - **the copy** is built beside, put in place, data-checked, and put back as it was if it fails, with the reason
  - **the times** are in `~/.local/state/fx-agents/install-record.json`
  - **the human's own files are never in either install:** `*.local` files and folders, `MEMORY.md`, `macrospace.toml`, `microspace.local.toml`, `agents/`, `secrets/` and `transfer/` stay one copy
- **Naming a version** (054152): `--version` and `--versions-file` install the named release instead of the latest, which may be older
  - a repo is named by its address or repo name; a `v` before the version is fine; a file skips blank lines and `#` comments
  - **before anything changes,** every named release and its asset and `SHA256SUMS` must be on GitHub; if one is missing, nothing is installed and the message names it
  - the other safeguards are the same as a normal install: the data check and archive, and the FXMacroscope restart asking the human first
  - **`--check`** with either option only checks that each named release and its files are on GitHub, and shows what is installed; it changes nothing
  - **the current known good set** is `known-good-2026-12-17.txt` beside the installer: `--versions-file known-good-2026-12-17.txt`; on 2026-12-17 `--check` found every release and file there (054152)
  - **the older set** (arch's 053030 analysis) is `known-good-2026-12-10.txt`; on 2026-12-11 `--check` found every release and file there
- Each repo is installed on its own: one failing (e.g. no assets published yet) doesn't stop the rest, and the summary names the failures


## Archiving what a new version can't read

- **The idea:** programs read only their current formats, with no compatibility code; so an update moves what a new version can't read out of the way, and the old data is carried back afterwards if it's worth it
- **The installer runs every `--check-data` from a new empty folder,** so a program reads only production data, never the `tmp/` of the repo the installer was started in
- **`--check-data`** prints one JSON line `{"path": "/absolute/path", "reason": "why"}` for each such file, and exits 0 (everything is current), 1 (it listed some) or 2 (the check itself failed); it only reads
- **The installer moves exactly what is listed** into `~/.local/state/fx-agents/archive/<UTC YYYYMMDDHHMMSS>/` (`$XDG_STATE_HOME/fx-agents/archive/` when that is set), each under its original absolute path, and writes `MANIFEST.md` there (original path, program and version, reason); one folder per run, made only when something moved; then it installs
- **A check that exits with anything but 0 or 1 (a panic's 101 too) unless it plainly rejects the flag, can't run, or prints a line it can't read stops that program's install,** and nothing of it moves; the other programs go on. It refuses to move your home folder or what holds it, or the archive or what holds it
- **A program without the flag yet** (an old release that rejects the flag, or an app whose binary doesn't hold the text `check-data`, which the installer won't launch to find out) installs as before, and the summary says `not checked: no --check-data yet`
- **Nothing deletes from the archive;** after an update that archived something, follow the [`fx-agents-migrate`](../fx-agents-migrate/SKILL.md) skill with the human watching, to carry back what's worth keeping
- **A listed file in a `secrets/` folder is not archived**
  - it is renamed `<name>.broken-<UTC stamp>` in its own folder
  - the folder's sandbox deny still hides it
  - a taken new name fails that program's install
  - a listed folder in or named `secrets` fails it too
- **If it archived something, say so in your report:** what, and where the archive is
  - also each renamed secrets file, with its path and new name
  - never its contents


## One-off upgrades

- **The idea:** some releases need a data step the program itself won't do (the agents rename moves each `convos/` to `agents/`); a script in `upgrades/` beside this skill does it, once, after the program that needs it is installed
- **Each script's first lines** name it and the program version it needs: `# upgrade: NAME`, then `# requires: REPO >= VERSION`; it uses the standard library only and runs as `python3 -I`; `--dry-run` says what it would do and touches nothing
- **The installer runs the pending ones at the end of every run, even when every program was up to date:** a script is pending when its record isn't complete and the installed `REPO` is at `VERSION` or later; until then it does nothing (the `agents-dir` upgrade waits for the fx-microharness that reads `agents/`)
- **It runs them with `--all-quiet`,** so a live session anywhere stops the whole run and nothing moves; the installer then prints the exact command to run once every session is quit, and its own exit code stays 0; a script that crashes, or has no header, fails the install
- **The record** is `~/.local/state/fx-agents/upgrades/NAME.json` (`$XDG_STATE_HOME/fx-agents/upgrades/` when that is set): the script writes it, with one result per place (`upgraded`, `current`, `skipped-live`, `skipped-both`, `failed`); it's complete when none is skipped or failed, and a missing one counts as incomplete; `_record.py` in `upgrades/` holds the schema, and every script and the installer load it
- **If an upgrade didn't finish, say so in your report:** which, and the command it printed


## Reporting back

- Say what changed: each repo's old and new version, from the output (`installed 1.70.2`, or `is up to date`)
- Name any failures and their reasons
- Name each program the summary marked `not checked`, and each archive it made
- **If it kept an edited or headerless shipped file,** pass on its advice: the human's settings belong in the file's `.local` twin; never edit the shipped file yourself
- **If FXMacroscope or FXNanovisor was replaced, remind the human to relaunch it:** the running copy keeps going until he does. Never relaunch either yourself
  - **If it was running, the summary says so plainly:** "FXMacroscope is running the old version: relaunch it (its folder pickers won't work until you do)", or for any other app "{app} is running the old version: relaunch it to use the new one"; pass it on as it stands, first
  - **The folder-pickers part applies to FXMacroscope only:** the system's open-panel service can't check the running app's signature against the replaced binary, so its folder pickers do nothing until the relaunch; FXNanovisor has no open or save panels
  - the installer finds a running copy with `pgrep -f` on the bundle's executable path; where that can't run, it gives the ordinary relaunch hint
- A new fx-microharness, fx-microtoolbox or fx-microskills takes effect from the next MICA session


## The work iPhone

Two routes; the cable needs no Tailscale, so it is the one for the work laptop.


### By USB cable: `--usb-iphone`

- `--usb-iphone IPA` takes the path of an FXIsoscope `.ipa` built on this laptop (isos keeps it in `tmp/ipa/<version>/`), checks its bundle id, and installs it with `xcrun devicectl device install app`
- **Never downloaded:** the `.ipa`'s provisioning profile lists the family's device ids, so it is not on GitHub; there is no `SHA256SUMS` check, since the file was built here
- **Which phone:** it lists the iPhones connected by cable (`xcrun devicectl list devices`); one is used, none is an error (connect it, unlock it, tap Trust), and several need `--device` with a name, UDID or CoreDevice identifier
- **No Xcode** (no `xcrun devicectl`): it says so and prints the `.ipa`'s path; tell the human to install that file with Apple Configurator (connect the phone, add the app from the file)
- **"Unable to install" and similar:** the phone's UDID isn't in the build's provisioning profile; the error names the UDID, so the human can register it in the developer account and have a build made that includes it
- **Never run it against a phone yourself** (testing included): the work iPhone is the human's to install from the work laptop; the tests fake `devicectl`


### Over the tailnet: `--serve-iphone`

- `--serve-iphone IPA` takes the path of a locally built FXIsoscope `.ipa` (never downloaded), writes its install page, and serves it over the tailnet at `https://<this Mac's tailnet name>/fx-agents-install/` until `--minutes` pass (default 30); it adds that one path beside any others `tailscale serve` already has on port 443 and removes only its own afterwards
- Run it with a `timeout` longer than the minutes, e.g. `--minutes 15` with a timeout of 960 seconds; tell the human the address it prints, to open in Safari on the iPhone with Tailscale connected
- **Why it runs its own local server:** the Mac app's Tailscale can only proxy to a local port; `tailscale serve` of a folder or file fails there ("Path serving is not supported on macOS due to sandbox restrictions"), and only the open-source `tailscaled` build can do it; so don't try to serve the files straight from a directory, or to leave the page up permanently this way
- **It needs:** Tailscale on this Mac and the phone; the phone registered in the human's developer account and in the build's profile (iOS says only "Unable to install" otherwise)


## Homebrew, beside it

The `fjcp-au/tap` Homebrew tap (the `homebrew-tap` repo, checked out beside this one) installs the same releases with `brew`; both ways stay, and they put programs in different places (`/opt/homebrew/bin`, `/Applications`, against `~/.cargo/bin` and `~/Applications`).

- **In the tap:** a formula for each command-line program (a prebuilt binary, its SHA-256 from the release's `SHA256SUMS`, nothing built), casks for FXMacroscope and FXNanovisor, and `fx-agents`, a formula that depends on every other formula
- **Not in the tap:** fx-macromail (its wheel pins one exact Python), the skills, and FXIsoscope; they come from `fx-agents-install`
- **The token:** the repos are private, so the tap downloads each asset through the GitHub API with `HOMEBREW_GITHUB_API_TOKEN`; the human puts `export HOMEBREW_GITHUB_API_TOKEN="$(gh auth token)"` in his shell profile; never write a token to a file, and never read one
- **Install:** `brew tap fjcp-au/tap git@github.com:fjcp-au/homebrew-tap.git`, then `brew trust fjcp-au/tap` (Homebrew since 6.0.0 won't load a third-party tap until it is trusted), then `brew install fjcp-au/tap/fx-agents` and `brew install --cask fjcp-au/tap/fx-macroscope fjcp-au/tap/fx-nanovisor` (a formula can't depend on a cask); `brew upgrade` updates
- **fx-microharness's shipped files:** Homebrew can't write to the user config folder, so the formula puts `microspace.toml` and `SYSTEM-PROMPT.md` in its share folder and prints the one `cp -n` command that copies them to `~/.config/fx-agents/` without overwriting
- **Keeping it current:** `publish-release` writes each release's version and SHA-256 into the tap's formula or cask for that repo, then commits and pushes; a repo with none is left alone; several releases at once take turns under a lock in the tap's `.git/` (a waiting run waits, up to `FX_HOMEBREW_TAP_WAIT` seconds), and a refused push is redone from origin, so never edit the tap by hand while a release runs
- **Testing a change:** run `brew` unsandboxed, with the token only as `HOMEBREW_GITHUB_API_TOKEN=$(gh auth token) brew ...` so its value is never seen; `brew fetch` proves the download and the SHA-256, and `brew install --cask --appdir=<scratch dir>` keeps an app out of `/Applications`
- **Don't replace the installed suite with a Homebrew copy:** install one for a test, then `brew uninstall` it


## Bootstrap, on a new laptop

If the installer isn't at the path above yet, `fx-agents-install.py --help` prints the steps; in short: `gh auth login`, install `uv`, download `fx-agents-install.py` from fx-microskills' latest release, check it against `SHA256SUMS`, and run it with `--all`. That's the human's job by hand, once: `gh auth login` needs his login.
