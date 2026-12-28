# Config review, 2026-11-19

Read-only survey of the fx-agents suite's configuration, for backlog item 20261119023302.

- Nothing was changed outside this document.
- Fixes are grouped below; each repo's agent fixes its own `.microspace/`, and user-level and macrospace files wait for the user's approval.


## How the survey was done

- **Per-repo checks:** `env -C <repo> fx-microharness --check` (miha 2.8.0) in all 17 fx-agents microspaces, since a `cd` out of misk is refused; `--check-data` is clean where run
- **Hand reading:** the user-level files, the macrospace files, every repo's `.microspace/config.toml`, `.gitignore`, `AGENTS.md` and `MEMORY.md`, compared by script
- **Warnings seen on other days:** the session logs in `~/.local/state/fx-agents/` (they record each session's startup warnings)
- **Skipped, out of reach for the sandbox:**
  - `~/.config/` and `~/Development/` listings, and `~/.config/fx-agents/secrets/` (so `credentials.toml` is not checked, not even by shape)
  - Other macrospaces' own files: `kids`, `websites`, `fx-ide`, `fx-gui`, `fx-cli` (an anonymous microspace), `fx-visuals`, `other`; they appear here only through warnings in session logs
- **Not mentioned on purpose:** `.macrospace/harness.local.json` holds a device token (finding 4 below); the value is not quoted anywhere


## The warnings, and where each comes from

Current `--check` output by microspace:

- **All clear:** arch, isos, logo, micl, mics, miha, milo, mipy, mito, mitp, navi, nmcp
- **Warnings:** macs, maha, scki, mama, misk (below)

No microspace's check reports a `.git/` that is readable or writable.


### W1. Missing rule path in macs

- **Text:** `[WARNING: toolbox rules, missing path: '$HOME/Development/fx-agents/scopes/fx-macroscope/Packages/']`
- **Cause:** `.microspace/config.toml` has a rule for `$/Packages/`; that folder moved to fx-scopekit on 2026-11-15
- **Fix:** delete the rule (macs)


### W2. Missing rule paths in maha and scki

- **Text:** `missing path: '<repo>/.microspace/rules/'` and `'<repo>/.microspace/skills/'`, one each, in both repos
- **Cause:** each config grants write on `$(microspace-config)/rules/` and `skills/`, copied from the common template; neither repo has the folders
- **Fix:** drop the two rules, or add `missing = "ok"` to them (maha, scki); creating empty folders with a `.gitkeep` also works, as misk does


### W3. No API key for `anthropic-sonnet` in mama

- **Text:** `api key for provider 'anthropic-sonnet': error: no API key ... add it to ~/.config/fx-agents/secrets/credentials.toml`
- **Cause:** mama's `.microspace/config.toml` pins `[inference] provider = "anthropic-sonnet"`, and no key exists under that name
- **Fix:** the user's call: drop the pin (mama then uses the default), or add the key (mama, after the user decides)


### W4. Curated-script folders writable in misk

- **Text:** `~/.config/fx-agents/safe-scripts` and `unsafe-scripts` are writable under the sandbox rules (a safe-scripts escape, a tool-spoof risk)
- **Cause:** those user-level folders are symlinks into this checkout, and misk's own config grants write on `$/safe-scripts/` and `$/unsafe-scripts/`
- **Why it is by design:** misk is the repo that writes those scripts; the escape is real only for a session that runs in misk
- **Options for the user:**
  - accept it, and note the exception in misk's `AGENTS.md` (the `--check` warning stays)
  - remove the two write rules and have misk edit scripts through an unsandboxed step (every edit needs a y/N)
- **Related:** `$/reported-scripts/` is not write-granted, so misk can't edit that folder as it can the other two; decide both together (misk)


### W5. `.git` writable in fx-nova-tools (another macrospace)

- **Text:** `[WARNING: $HOME/Development/fx-ide/fx-nova-tools/.git is writable under the sandbox rules (a git-hook escape)]`, in a session on 2026-11-19 at 14:35
- **Cause:** not in this macrospace; a rule in that repo's own config (or fx-ide's config) grants write over `.git/`; out of reach for this survey, so the file and line aren't traced
- **Fix:** the agent in that macrospace, once the user names it; it was already editing fx-ide configs that afternoon, so it may be fixed
- **Where the shipped defaults stand:** tier 1 gives no `.git/` rule at all, so `.git/` is writable only where a repo's own rule is broad (for instance `$/` write)


### W6. Other warnings in other macrospaces' logs

- fx-dictate (`~/Development/fx-gui/fx-dictate`): missing `.microspace/rules/` and `skills/` (same cause as W2)
- fx-headset-tools: missing `tmp/`
- fx-lib-grid and `other/janet`: missing `README.md` (and `docs/` in janet)
- Older sessions' warnings about `~/.netrc`, `~/.gnupg/`, `~/.aws/`, `~/.cache/fx-microharness/` and the fx-microagent to fx-agents folder move come from the earlier shipped defaults and are gone from current sessions


## Findings by fix


### F1. Fix by each repo's agent (its own `.microspace/`)

- **macs, maha, scki, mama:** W1 to W3 above
- **mama, arch, misk: the pytest cache variable differs.** mama sets `PYTEST_CACHE_FILE`; arch and misk set `PYTEST_CACHE_DIR`; make them agree, after checking which one the test setup actually reads (mama)
- **arch:** `.microspace/config.toml` ends with the comment "Allow read-only access to the rest of fx-agents" and no rule under it (arch)
- **logo and misk:** they lack the `$/.gitignore` allow that the other repos have; logo also lacks `$/docs/` (each repo decides whether it wants them)
- **~~Rules tier 1 already gives, repeated in every repo~~ (retracted, see the correction below):** the `$(microspace-config)/mail/` read-write rule looks like a copy of tier 1's, but it must stay: a repo's rules run before tier 1's, so without it the repo's own `$(microspace-config)/` write deny matches first and the mailbox goes read-only
- **Empty `.microspace/secrets/` folders** in maha, mipy, mito, mitp and nmcp: remove them (miha's docs say an empty one only invites putting secrets in the repo)
- **Scratch and loose files:**
  - arch's `docs/plan.py` is uncommitted (its MEMORY entry says so on purpose)
  - miha's `docs/config-hierarchy-design.md` and micl's `docs/token-measure-2026-11-19/` are untracked
  - archived mail is untracked in logo, maha and milo, and outbox or inbox moves are uncommitted in mama, mics and nmcp; each repo commits its `.microspace/mail`
- **mama's `.microspace/AGENTS.md`** is only the heading "Microspace-level instructions for AI agents"; either write what mama needs or delete the file (mama)
- **mipy's `AGENTS.md`** names the pinned tag `v4.4.1`; such pins go stale at each release, so point at `Cargo.toml` instead (mipy)
- **`.DS_Store` files:** the global git ignore covers them; macs's `.microspace/.DS_Store` can be deleted by hand


### F2. Shared snippet candidates (one decision, then each repo applies it)

- **The cargo block** is repeated in the Rust repos (9 of them): `index.crates.io`, `static.crates.io`, `~/.cargo/registry/`, `~/.cargo/.package-cache`, `~/.cargo/`, `~/.rustup/`, `$/Cargo.toml`, `$/Cargo.lock` and `$/crates/`
  - Option A: miha ships a documented snippet in `--init`
  - Option B: the user puts the shared rules into `microspace.local.toml` (tier 2), which already holds `~/.cargo/git/`; every repo then drops its copy
  - Option B gives the Rust rules to the non-Rust repos as well, so it needs a scoped form or a deliberate "yes"
- **`allowed-providers = "all"`** is set in every repo; it is worth checking what the shipped default is (miha) and dropping the line where it only repeats it; I did not verify the default in this survey


### F3. Fix by miha (shipped templates and checks)

- **`--init` `.gitignore` template** covers `/MEMORY.local.md`, `/rules.local/` and `/skills.local/` only in miha's own repo; every other repo's `.microspace/.gitignore` covers `/config.local.toml`, `/secrets/` and `/claude/` and nothing else
  - uncovered and latent: `AGENTS.local.md`, `safe-scripts.local/`, `unsafe-scripts.local/`, `reported-scripts.local/`, `MEMORY.local.md`, `rules.local/`, `skills.local/`
  - no such files exist now, but the first one would be committed by a `git add -A`
  - fix: the template, and a `--check` finding for a `.local` file that git doesn't ignore; then each repo adds the lines (every repo)
- **A `--check` finding for a missing rule path** is noisy for template rules (W2); a way to mark "optional" in the template would help (miha)


### F4. Fix by misk (user-level files misk ships; the user approves)

- **~~`_git.py` is identical in `safe-scripts/` and `reported-scripts/`~~ (retracted, see the correction below):** `reported-scripts/_git.py` is already a symlink to the one in `safe-scripts/` (the README says so); `diff` and `wc` followed the link
- **Instructions:** `AGENTS.md` (symlinked from `~/.config/fx-agents/AGENTS.md`) is long (126 lines) and holds personal background that every agent reads on every request; trimming it saves context for each session


### F5. Fix by the user or arch (user level and macrospace; needs approval)

- **Stale backups** in `~/.config/fx-agents/`: `config.local.toml.pre-v2-2026-11-14-112454+1100`, `config.toml.pre-tiers-2026-11-12-105444+1100` (8647 bytes) and `.DS_Store`; delete them once the user has no use for them
- **`~/.config/fx-agents/microspace.local.toml`:** its header says `--config-split` wrote it on 2026-11-12; it holds `compact-at-tokens = 150000` and the `~/.cargo/git/` rule; correct, but note the cargo rule is the start of F2 option B
- **`.macrospace/harness.local.json`** holds a device token, with `environment: "sandbox"`
  - it is a local file and the macrospace root is not a git repo, so it is not published
  - but it is readable by every agent in the macrospace through `$(macrospace)/` read; consider a deny rule for it in tier 1 or tier 2, since no agent needs it (a miha and the user call)
- **The macrospace root is not a git repo**, so `.macrospace/config.toml` and `AGENTS.md` have no history; consider making `.macrospace/` a repo or keeping them in arch
- **`.macrospace/AGENTS.md`** has one section ("arch schedules the builds and full test runs"); it is current and not duplicated at another level


### F6. Fix by arch (its own `.microspace/MEMORY.md`, the only one in the suite)

- **Instructions in the memory:** the entries from 2026-11-15 on pushing everything through and on avoiding `sed` pipes, and 2026-11-16 on the 10-message cap and on reading the user's dictation, are standing instructions; they belong in arch's `AGENTS.md` (the 2026-11-15 `sed` one is already in the user-level `AGENTS.md` under "Keep your context lean")
- **Stale name:** the 2026-11-16 entry says "scok 4.0.0"; the 2026-11-19 entry records the rename to `scki`; fold them into one line
- **Machine facts that fit `MEMORY.local.md`:** the disk-nearly-full entry (2026-11-16) holds only on this laptop at that time; date it as such or remove it
- **Memory files elsewhere:** none; no repo has a `MEMORY.local.md` or an `AGENTS.local.md`


## Checks that found nothing

- **`scok`** does not appear in any microspace's `config.toml`, `AGENTS.md` or `README.md`; only in arch's memory and in old mail, docs and backlog bodies, as the memory itself says
- **Unknown or old-spelling keys:** `--check` reports none in any repo
- **Provider hosts left in tool rules:** none; the only network rules in the repos are the crates hosts
- **Over-broad allows:** none found beyond the common `~/.cargo/` rule in the Rust repos (it covers `~/.cargo/bin/`, so check its mode when F2 is decided)
- **Tier 1:** the shipped header and hash match miha 2.8.0, so there is no "edited tier 1" warning
- **`.microspace/.gitignore`** in every repo covers `/config.local.toml`, `/secrets/` and `/claude/`, and `convos/` is ignored
- **User-level `rules/`, `skills/`, and the safe and reported scripts:** present and symlinked; no broken links


## Corrections, same day

- **The mail rule stays.** Rules run from the most specific file to the least, first match wins (`docs/config-tiers-design.md` in miha), so a repo's `files-write` deny on `$(microspace-config)/` shadows tier 1's mail allow; tier 1's comment "before the `$/` write deny" covers only tier 1's own `$/` deny. Dropping the rule would make the mailbox read-only in every repo. Not tested by removing it; reasoned from the design doc and from the fact that `fx-macromail` writes through the sandbox
- **`_git.py` is one file already:** a symlink, tracked as mode 120000, so there is nothing to merge
- **misk's own config:** `$/reported-scripts/` is now write-granted and the exception is written into misk's `.microspace/AGENTS.md`; `--check` now lists a third warning (reported-scripts), as expected


## Suggested order

- First: W1 to W3 by their repos (small, mechanical), and the user's decision on W3 and W4
- Then: F3 in miha, so the `.gitignore` gap closes before any `.local` file exists
- Then: F2 once the user picks an option; F5 and F6 at the user's convenience
