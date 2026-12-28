---
name:        fx-agents-config
description: "Use when asked to change a setting or edit a config.toml of the suite (colours, provider, sandbox rules, allowed hosts, tmp sweep): says which file and key, and when it takes effect."
---


# The suite's config files and settings

**Use when** you are asked to change a setting or configure part of the fx-agents suite, or to edit any of its config files: for example 'set the window colour', 'change the colour of this macrospace', 'configure the harness', 'turn off the tmp sweep', 'change the provider', 'change the sandbox rules', 'allow a host', 'open a path in the sandbox', 'which file holds this setting', or you are about to edit a `config.toml`, `config.local.toml`, `macrospace.toml`, `macrospace.local.toml`, `microspace.toml` or `microspace.local.toml`. Says which file and section holds each setting, which program reads it, its values and default, when a change takes effect, and whether you can edit the file sandboxed.

- Find the setting here first, then edit the one file that holds it; never guess a key, because an unknown key is an error in most of these files (a file a program can't read can stop a macrospace opening or a harness starting)
- Each program's own docs are the full list and win over this skill; where a key is missing here, read them (see "Where the full lists are")
- Release numbers are given where the docs name one; a key with none predates config v2 or isn't dated in its docs, and the program's release notes say


## Two kinds of config file

| Kind       | Format lines                                        | Holds                                                                                                                         |
| ---------- | --------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| Macrospace | `format = "fx-macrospace-config"` and `version = 2` | the walk's `exclude`, `coordinator`, `[macroscope]` (FXMacroscope) and `[macroharness]` (the macro harness)                   |
| Microspace | `format = "fx-microspace-config"` and `version = 2` | `[toolbox]`, `[inference]`, `[agent]`, `[tools]`, `[harness]`, `[usage]`, `[mcp]` and `[mail]` (MICA, the toolbox, macromail) |

- Every file starts with its format and version lines (comments may come first); a file without them, or with another version, is refused, naming the file
- Never put a macrospace key in a microspace file or the reverse: each program reads its own kind of file
- An unknown key in a program's own table is an error; another program's table is left alone, so one file may hold several programs' tables


## The files, broadest first

The narrower file wins key by key (scalars take the latest, tables merge, a list is replaced whole), except where a key says otherwise; a missing file says nothing. Every `.local` file is this machine's own and is kept out of git.

| Level      | Macrospace config                                                   | Microspace config                                                                                                                          |
| ---------- | ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| User       | `~/.config/fx-agents/macrospace.toml`, then `macrospace.local.toml` | `~/.config/fx-agents/microspace.toml` (the shipped defaults, a link into fx-microskills: never edit), then `microspace.local.toml` (yours) |
| Macrospace | `<macrospace>/.macrospace/config.toml`, then `config.local.toml`    | `<macrospace>/.macrospace/microspace.toml`, then `microspace.local.toml`: applies to every microspace of the macrospace                    |
| Microspace | none                                                                | `<microspace>/.microspace/config.toml`, then `config.local.toml`                                                                           |

- **Which to edit:** the shared `config.toml` for a setting everyone using that repo or macrospace should get, since it is committed; `config.local.toml` for this machine only; the user level for every macrospace or microspace on this machine; never `microspace.toml`, which each release overwrites
- **The macrospace's `microspace.toml`** holds microspace-level keys for every microspace of the macrospace; fx-agents' own holds `[agent.context] context-max-tokens = 999000`, set on purpose by the human (2026-12-08) while the context-per-call warning is under review (091421); leave it alone
- **The user-level names are due to change** (fx-microharness's `config-hierarchy-design.md`: `microspace.toml` to `defaults.toml`, `microspace.local.toml` to `config.local.toml`); if the files in `~/.config/fx-agents/` or the program's docs show the new names, use those
- **Not config:** `AGENTS.md`, `rules/`, `skills/`, the three script folders and `MEMORY.md` are instructions and tools, with their own `.local` twins; FXMacroscope's sidebar and window state are its own app settings, not a file


## Macrospace config

Read by FXMacroscope (macs), the macro harness (maha) and fx-macromail, each taking its own part, never live, with one exception: `[macroharness] agents-per-microspace`, which the macro harness rereads within 10 seconds. FXMacroscope and the macro harness read it when the macrospace opens: relaunch FXMacroscope, or close and reopen the macrospace, to see a change. fx-macromail reads `coordinator` at each `send` and `reply`, so a change applies to the next message, and `exclude` when the mover restarts, which FXMacroscope asks for when the config changes.

| Key                                      | Program | Values and default                                                                                                                                                                                                                                                                                                                                                                                      | Notes                                                                                                                                                                                                                                                                                |
| ---------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `exclude` (top level)                    | all     | list of fnmatch patterns for directory names the walk skips; default `[".*", "__*", "node_modules", "target"]`                                                                                                                                                                                                                                                                                          | the narrowest file that sets it wins, whole                                                                                                                                                                                                                                          |
| `coordinator` (top level)                | mail    | an address, e.g. `"arch"`: every send and reply between two other addresses is copied to it; default none                                                                                                                                                                                                                                                                                               | fx-macromail 2.2.0                                                                                                                                                                                                                                                                   |
| `[macroscope] color`                     | macs    | the window's colour: the palette `navy`, `steel`, `violet`, `vermilion`, `yellow`, `stone`, `ink` (recommended: distinct to a red-green colour-blind eye) and the extras `magenta`, `cream`; the old system names `red`, `orange`, `green`, `mint`, `teal`, `cyan`, `blue`, `indigo`, `purple`, `pink`, `brown` (still accepted, not colour-blind-safe); `none`; `#RRGGBB` or `#RRGGBBAA`; default none | macs 1.195.0 (palette and a stronger tint from 1.197.0: the band's tint for system names and hex rose from 30% light / 35% dark to 55% / 60%, times 0.6 while the window is inactive); read when the macrospace's window opens; Mac only; a bad value only warns and shows no colour |
| `[macroscope] share-port`                | macs    | a port, 1 to 65535, the window's harness listens on when shared with the phone; default the port saved from the last share                                                                                                                                                                                                                                                                              |                                                                                                                                                                                                                                                                                      |
| `[macroscope] send-editor-context`       | macs    | `true` or `false` (default): whether messages carry the open editor or viewer (the chip above the composer, and `editor_context` on a line); a value that is not a boolean is an error                                                                                                                                                                                                                  | macs 1.206.0; replaces the Settings window's toggle (the old `editorContext.send` default is written into the user's `macrospace.toml` once at launch, if it was on, then removed); the narrowest file that sets it wins                                                             |
| `[macroharness] watcher-grace`           | maha    | seconds a silently dropped client keeps its sessions; default 7200                                                                                                                                                                                                                                                                                                                                      |                                                                                                                                                                                                                                                                                      |
| `[macroharness] stop-timeout`            | maha    | seconds an ended session's instance has to exit before its process group is killed; default 2                                                                                                                                                                                                                                                                                                           |                                                                                                                                                                                                                                                                                      |
| `[macroharness] tmp-sweep`               | maha    | `off`, `dry-run` (log what would go) or `delete`: what the sweeps of each microspace's `tmp/` do; default `dry-run`                                                                                                                                                                                                                                                                                     |                                                                                                                                                                                                                                                                                      |
| `[macroharness] log-level`               | maha    | `trace`, `debug`, `info` (default), `warning`, `error` or `critical`; `--log-level` beats it                                                                                                                                                                                                                                                                                                            | also sets the mail mover's level; see "Logs and log levels"                                                                                                                                                                                                                          |
| `[macroscope] log-level`                 | macs    | the same levels, default `info`                                                                                                                                                                                                                                                                                                                                                                         | user-level files only; `FX_LOG_LEVEL` sits between `--log-level` and the key; see "Logs and log levels"                                                                                                                                                                              |
| `[macroharness] auto-archive`            | maha    | `true` (default) or `false`: whether the timer archives the agents that ended (`end-agent`)                                                                                                                                                                                                                                                                                                             |                                                                                                                                                                                                                                                                                      |
| `[macroharness] archive-after-minutes`   | maha    | minutes after an agent ended before the timer archives it; default 60                                                                                                                                                                                                                                                                                                                                   |                                                                                                                                                                                                                                                                                      |
| `[macroharness] archive-keep-days`       | maha    | days an archived agent is kept before the daily sweep deletes it; default 30; 0 never sweeps                                                                                                                                                                                                                                                                                                            | an agent moved into `z_archive/` by hand is never swept                                                                                                                                                                                                                              |
| `[macroharness] agents-per-microspace`   | maha    | the most agents active in each microspace; default 99; a start past it is refused (`microspace-full`), and the human's own are never refused                                                                                                                                                                                                                                                                | read within 10 s, no relaunch needed                                                                                                                                                                                                                                                 |
| `[macroharness] mail-wait`               | maha    | seconds the oldest new normal mail waits before an agent's nudge, so one nudge gathers a burst; default 3; read again every 10 seconds                                                                                                                                                                                                                                                                  |                                                                                                                                                                                                                                                                                      |
| `[macroharness] mail-wait-low`           | maha    | ignored since 075434 (low mail no longer waits for a quiet gap; see `mail-wait-low-max`)                                                                                                                                                                                                                                                                                                                |                                                                                                                                                                                                                                                                                      |
| `[macroharness] mail-wait-low-max`       | maha    | the most seconds the oldest new low mail waits before it wakes the agent, counted from when it was sent (its id time); default 900 (15 minutes); read again every 10 seconds                                                                                                                                                                                                                            |                                                                                                                                                                                                                                                                                      |
| `[macroharness.mail-wait-for]`           | maha    | `"CODE/NAME" = seconds`: an agent's own wait, for its normal and low mail alike (e.g. `"arch/tech-lead" = 600`); read again every 10 seconds                                                                                                                                                                                                                                                            | urgent mail still goes at once                                                                                                                                                                                                                                                       |
| `[macroharness] idle-exit`               | maha    | seconds a headless (`--listen`) harness idles before it ends; 0 never; default 1800                                                                                                                                                                                                                                                                                                                     |                                                                                                                                                                                                                                                                                      |
| `[macroharness] resume`                  | maha    | `auto` (default), `ask` or `off`: whether a start resumes the work the last harness left; the environment variable `FX_MACROHARNESS_RESUME` overrides it for one run                                                                                                                                                                                                                                    | macs shows it as a setting                                                                                                                                                                                                                                                           |
| `[macroharness] timed-approval-category` | maha    | `true` or `false` (default): an approval's push offers Approve for 5 Minutes                                                                                                                                                                                                                                                                                                                            |                                                                                                                                                                                                                                                                                      |
| `[macroharness] apns-config`             | maha    | the push credentials file: absolute, or from `~/` or a user root; default `$(user-config)/secrets/apns/apns.toml`                                                                                                                                                                                                                                                                                       | user-level files only: in a macrospace file it stops the harness                                                                                                                                                                                                                     |

Example, a blue window and a tmp sweep that deletes:

```toml
format  = "fx-macrospace-config"
version = 2

[macroscope]
color = "#0050FF"

[macroharness]
tmp-sweep = "delete"
```

- **A path** in a macrospace key is absolute, or starts at `~/` or a user root (`$(user)`, `$(home)`, `$(user-config)`, `$(user-state)`, `$(user-cache)`); the macrospace's and microspace's roots are an error there
- **FXMacroscope's Settings… (⌘,) window has four panes** (User, Macrospace, Microspace, Agent), for the row selected in the macrospace window in front:
  - **User:** `macrospace.toml`, `macrospace.local.toml` and `microspace.local.toml` in `~/.config/fx-agents/`, and the shipped `microspace.toml`, a link into fx-microskills (Show in Finder only)
  - **Macrospace:** `.macrospace/config.toml`, `config.local.toml`, `microspace.toml` and `microspace.local.toml`
  - **Microspace:** `.microspace/config.toml` and `config.local.toml`
  - **Each file row** has Open (it makes a missing file with its format header) and Show in Finder
  - **Agent** (read only): the pinned tier, provider and model from the agent's `conversation/meta.json` (each "follows the config" when not pinned); live from its harness, whether it stays awake and what it is running now (the provider and tier, no model), both "—" when the agent is inactive
  - **The switch `send-editor-context`** is a key in the user's `macrospace.toml`, so an agent can set it by editing that file (an unsandboxed edit, as the table below says); relaunching FXMacroscope or reopening the macrospace applies it
- **The window colour:** put it in `.macrospace/config.toml` to commit it, or `config.local.toml` for this Mac; there is no picker; a saturated hex stands out best, as the title-bar band takes only a light tint (less when the window is inactive)


## Candidate runs: candidates.toml

- **File:** `queues/candidates.toml` in the macrospace's `.macrospace/`; absent means no repo is batched; read by `build-queue` at every tick, plan and report (a suite's repo is the human's y/N to add)
- **`min-branches`:** whole number, default 3; branches that make a candidate ready
- **`max-minutes`:** whole number, default 30; the oldest branch's wait that makes it ready anyway
- **`[repo.NAME]` `suite`:** list of words, the repo's full suite; a repo with a suite is batched
- **`[repo.NAME]` `probe`:** list of words, default none; with no `suite`, the repo runs main alone, once per main sha, and no item joins it
- **`[repo.NAME]` `minutes`:** whole number, default 120; the run's deadline


## Microspace config

Read by MICA and the toolbox when a session starts (restart the agent to apply a change), and `[mail]` by fx-macromail on every mail command.

- **The full key list, with defaults, is [config-reference.md](config-reference.md) beside this skill** (generated with `fx-microharness --reference --defaults microspace.toml`, and kept in step by a test)
  - a change to the defaults is a release of fx-microskills: edit its `microspace.toml` and refresh the reference, with no fx-microharness build
  - `fx-microharness --print-defaults` prints the binary's own copy, with its comments
- **Sections:**
  - `[inference]`: `provider`, `tier`, `model` and `providers.*` (protocol, auth, `api-url`, `default-model`, `models.*`, `tiers`, tuning keys); an agent's own provider is set with `/provider`, which pins it
    - **Model tiers** (miha 3.27.0): a tier names how capable a model an agent needs, the same across providers; `large`, `medium` and `small` ship (Opus, Sonnet and Haiku on Anthropic's models), and any name works
    - **The tiers were renamed** (the human, 2026-11-28): `large` stays Opus, Sonnet moves from `small` to `medium`, and Haiku from `tiny` to `small`; no agent changes model, since a pinned `small` or `tiny` (in an agent's meta or a config) migrates once at first launch, `small` to `medium` and `tiny` to `small`, and a migrated value is not migrated again (`small` after the migration means Haiku); so read a `small` in an old note or config as Sonnet, and a `tiny` as Haiku
    - `[inference] provider`: the default provider, now `claude-code` (was the shorthand `claude-code-sonnet`); a shorthand there still works, but tiers do not apply to it, and a start notice names the `--set-default-provider` command to run
    - **Two levels of default provider** (150511): the user's default, in `$(user-config)/microspace.local.toml`, and a macrospace's own, in `<macrospace>/.macrospace/microspace.local.toml` (out of git); the macrospace's wins over the user's, and a microspace's own `config.toml` that sets `provider` wins over both; an agent that follows the config moves to a new default as its next turn begins
    - `[inference] tier`: the tier an agent runs unless it pins another; shipped `"medium"`
    - `[inference.providers.<provider>] tiers`: a table of tier name to one of that provider's `models`, e.g. `tiers = { large = "opus", medium = "sonnet" }`; a provider may leave a tier out, and an agent on it then runs the provider's `default-model`, with a notice
    - **Shipped tiers:** `anthropic` large opus, medium sonnet, small haiku; `claude-code` large opus, medium sonnet, small haiku; the other providers map `medium` to their middle model (miha's `docs/model-tiers.md` has the per-provider tables)
    - **A tier's effort** (miha-2): a value in `tiers` is a model name, or a table of the `model` and an `effort` (`low`, `medium`, `high`, `xhigh` or `max`), e.g. `tiers = { large = { model = "opus", effort = "high" } }`; shipped on `anthropic`, `anthropic2` and `claude-code`: `large` Opus on `medium`, `medium` Sonnet on `medium`, `small` Haiku on `low`
    - **Which effort runs, most specific first:** the model's own effort key (`effort`, `anthropic-effort`, `openai-reasoning-effort`), then the tier's effort, then the provider's (shipped `claude-code` states `effort = "medium"`); the tier's effort applies only when the model that runs is the tier's model, so a model asked for by name (`/model`) doesn't take it; `--check`, `/tier`, `/provider` and the apps show the effort a tier gives (`opus, effort high`)
    - **No effort is a config error:** from the miha release of 073539, a Claude model (`claude-code` or `anthropic-messages`) with no effort from the model, the tier or the provider refuses to start, naming the provider, the model and the file; no effort comes from code
    - **Precedence:** an agent's model pin, then its tier pin, outrank `[inference] model`, which applies only on the config's own provider and outranks `[inference] tier`; a provider or shorthand pin opts the agent out of the default, so no config move reaches it
    - **To pick a model, pick a tier** (`/tier large`), not a shorthand such as `claude-code-opus`; an agent that pinned a shipped shorthand is moved once onto the equivalent tier at startup, only when its provider, model and cost stay the same (meta.json then has `tier` and `pin-migrated`)
    - **Commands** (each behind y/N): `/tier [name]` (bare, lists the tiers with the active provider's model for each), `/clear-tier`, and the starting flag `--tier TIER`; `/provider` on a tier-pinned agent keeps the tier, and so does `/clear-provider`
    - **From a shell** (`/default-provider` is gone: the harness refuses it and names these flags; they run from any folder, no microspace needed):
      - `fx-microharness --set-default-provider NAME` sets the global default: it rewrites that one key in `$(user-config)/microspace.local.toml`, keeps its comments, and reports the agents that will not follow, or whose tier the new provider does not map; refused for a shorthand and for a provider outside `allowed-providers`
      - `fx-microharness --set-default-provider NAME --macrospace DIR` does the same for the macrospace `DIR` (it must hold a `.macrospace/`; the scratch macrospace has no level), in its `microspace.local.toml`; the report's first line names the level ("default provider of macrospace NAME: X (was Y)")
      - `fx-microharness --unset-default-provider [--macrospace DIR]` removes the key at that level, so the broader level applies again; a tracked `.macrospace/microspace.toml` that sets it still does, and the report names that file, since only a hand edit clears it
      - `--check` prints `tier:`
    - **When it applies:** the config is re-read at the start of each turn when a tier file changed, so a running agent moves with no restart; the other sections still need a restart
    - **`[inference] emergency-provider`** (em-miha-1): the name of a provider table (e.g. `"fireworks"`), per microspace, off until set; a name with no table, or a Claude Code provider, is refused at load; it is a second, API-billed provider that agents move to when Claude's usage is limited (miha's `docs/emergency-provider.md` has the rest)
    - **Emergency commands:** `/emergency-on` and `/emergency-off` take no argument (this agent), a NAME, a `CODE/NAME` address or `all` (any target but this agent needs FXMacroscope); both are open to agents (the human, 2026-11-28, reversing an earlier human-only rule for `/emergency-on`), so that an agent turns it on only on the human's word is a way of working, not something the harness enforces; nothing switches by itself, and a working agent switches after its turn; `fx-microharness --emergency-on|--emergency-off --agent TARGET [--by WHO] [--json]` switches an inactive agent
    - **While an agent is switched:** it runs the emergency provider's model for its tier; `/model` and `/clear-model` are refused, `/tier` and `/clear-tier` work, and `/provider` or `/clear-provider` ends the override first; `--set-default-provider` leaves it alone and names it in its report
  - `[agent]`: `prompt`, `tab-title.template`, `alert-sound-path`, `context.compact-at-tokens`, `context.compact-instructions` (text added to the compaction summary prompt, at most 10,000 characters, default empty, read at each agent start; see [config-reference.md](config-reference.md)), `context.keep-recent-messages`, `context.cold-resume-min-tokens`, `context.cold-resume-unattended`, `end-of-turn-mail-check` (default `true`)
    - **Cold resume** (miha 3.21.0): when a large conversation's prompt cache has gone cold, MICA asks before the turn's first request (Send, Compact first, Clear context, Cancel)
    - `cold-resume-min-tokens`: a positive integer, the smallest context the gate asks about; default is the resolved `idle-compact-min-tokens` (100000); a provider, model or shorthand table (claude-code tables too) may set its own, as with `idle-compact-min-tokens`
    - `cold-resume-unattended`: `"ask"` (default, the gate waits), `"compact"` (compact first, then go) or `"send"`; for a turn the harness started (mail, a resume note) only, a typed line always asks
  - `[tools]`: `defer-mode` (`auto`) and `defer-min-chars`
  - `[usage]`: `start-window` and `start-window-hours`
  - `[harness]`: `rules`, `return-home`, `secrets-ok`, `log-level`
    - `log-level`: `trace`, `debug`, `info` (default), `warning`, `error` or `critical`; `--log-level` beats it; it also sets the core, toolbox, proxy and relay it starts; see "Logs and log levels"
    - `secrets-ok` (miha 3.33.0): a list of paths, read in tier 2 only (`microspace.local.toml`); each is the path of a declared read allow that reaches a shipped secret, and it opts that allow out of the start warning (a declared link folder that reaches a shipped secrets deny warns by default); in any other tier it is ignored, with a warning, and a bad value refuses the start
    - `return-home`: `true` (default) or `false`; the harness moves an agent back to its home directory at the end of a turn that moved its working directory (a `cd` the human made between turns stands), and `false` leaves the working directory wherever a turn left it
    - **An agent's home** (agent packages, miha-2): the folder above the `agents/` folder its package (`<slug>.agent`) lives in (older packages sit in the home itself), so nothing else records it; a folder agent's package is made in `agents/` of the folder it starts in, and a file agent's sits beside its file
    - **Changing it:** move the package (by hand, or a front end's move); there is no `/home` command, and `meta.json` holds no `home`
    - **`MICA_HOME`:** every tool, script and shell command gets the home as an absolute path, beside `MICA_AGENT`; use `cd "${MICA_HOME:-$MS}"`
  - `[toolbox]`: `python-path`, `shell-path`, `rules` (the sandbox rules: first match wins, most specific file first, every file's chain joins), `env.*`, `[toolbox.chrome]` (`enabled`, `allow`, `deny`, and `path`, the Chrome program, replacing the variable `FX_CHROME_PATH`), and `[toolbox.web-search]` (`engine`, the engine's name, and `url`, an `http://` or `https://` endpoint, replacing `MICA_WEB_SEARCH_ENGINE` and `MICA_WEB_SEARCH_URL`); `path`, `engine` and `url` are read from the user's files only, and a repo's file that sets one is an error naming the file; the latest user file that sets a key wins
  - `[toolbox.links]`: the links you made on purpose, for a link the harness and its tools must follow
    - **Which file:** it counts only in the user's own `microspace.local.toml`; in any other file it is reported and ignored
    - **A line:** keyed by the link's absolute path (`~/` allowed), with a trailing `/` on a folder's target: `"~/.config/fx-agents/rules" = { target = "~/Development/fx-agents/fx-microskills/rules/" }`; the full reference is miha's `docs/config-reference.md`
    - **The installer's links need no lines:** `AGENTS.md`, `rules`, `skills` and the script folders under `$(user-config)/` are declared in code, and so is `current`, which may lead to any folder directly inside `~/.local/share/fx-microskills/`, since each install moves it
    - **A laptop installed from the releases** has no lines to add; an older source checkout's lines become unused once the installer has moved its links to the release (harmless, and may be deleted)
    - **An old toolbox:** its tools read through `current` only with fx-microtoolbox 1.143.0 or later; before that, start-up says so
    - **A write allow that could cover `~/.local/share/fx-microskills/`** gets a warning at start; with an older toolbox, the skills and rules under `current` are not loaded until the toolbox is updated or the rule narrowed
  - `[mcp.servers.NAME]`: MCP servers; a definition is honoured only from the user's files, and a microspace file may set only `enabled`, `tools`, `always` and `approval = "call"` on one the user defined
    - **OAuth:** `auth = "oauth"` signs in to an HTTP server through OAuth instead of a static header (the default, `auth = "headers"`, is the old way); FXMacroscope does the sign-in and keeps the tokens in the Keychain
    - **Its keys,** under `oauth`: `client-id` (for a server that needs a client registered beforehand), `scopes` (default: what the server asks for), `callback-port` (only for a client registered with a fixed redirect) and `metadata-url` (overrides discovery of the authorization server); no client secret
    - **Rollout:** set `auth = "oauth"` only once every part is installed; an older toolbox shows the server as needing an update
    - **A config error:** `auth = "oauth"` together with an `Authorization` entry in `headers` or `headers-from`
  - `[mail]`: `address` (lowercase letters and digits only) in the shared `config.toml`; `recipient` and `nominated` in `config.local.toml` are written by `fx-macromail recipient`, never by hand
  - `[queues]`: `home` (required, in the macrospace's `.macrospace/config.toml`; `config.local.toml` wins): the folder under the macrospace that holds the backlog and queues, e.g. `"fx-agents-arch"`; `queues` and `stage-move` refuse without it; read at each call
  - `[build-queue]`: `home` (required, in the user's `~/.config/fx-agents/macrospace.toml`; `macrospace.local.toml` wins): the macrospace config folder holding the one build queue of the laptop, e.g. `"~/Development/fx-agents/.macrospace"`; `build-queue` refuses without it; read at each call
- **Sandbox rules** are the usual reason to edit a repo's `config.toml`: `{ action = "allow" or "deny", op = ..., path = ... }`, with ops `files-read`, `files-write`, `files-*`, `network` (`host`, `port`), `pty`, `unix-sockets` and `*`; the reference's "Rust microspaces" section has a commented block for cargo; a rule that allows a write is a security decision, so say what it opens and why
- **The built-in rules** (mitp 7.0.0) are sandbox rules written in code, ahead of every config file's rules, the same for every agent: no config can change them
  - **No writes in an agent package:** any path with a `.agent` component is write-denied, in any case, with no `tmp/` exception
  - **What it covers:** every agent's package, your own too; a sandboxed command can't write `agent.json` or `conversation/` (the harness does, outside the sandbox)
  - **Reads:** the built-in rules add none of their own, so the normal read rules apply
  - **Also built in:** the old conversation store, the claude core's own transcripts (`~/.claude*/projects/`), `.microspace/` and the folders above it
  - **Temp:** the built-in rules no longer allow `$/tmp/`; an agent's own `$/tmp/<id>/` stays writable through the shipped defaults' allow, and a microspace that denies `$/tmp/` is now obeyed
  - **New roots:** `$(microspace-tmp)/` is always the microspace's `tmp/` (or `MICA_MICROSPACE_TMP`); `$(microagent-config)/` is the agent's own package (`MICA_MICROAGENT_CONFIG`)
  - **Tests:** a sandboxed test that makes packages sets `MICA_TEST_PACKAGE_SUFFIX` (say `.agent-test`), which only debug builds read
- A key the defaults leave unset (`allowed-providers`, a provider's tuning keys) is described in fx-microharness's `functional-design.md` and `technical-design.md`


## Every asset at every level

Assets can live at the user, macrospace and microspace levels (miha 3.42.0, the design in fx-agents-arch's `docs/2026-11-28-every-asset-every-level-design.md`).

- **The levels:**
  - **User:** `$(user-config)/`
  - **Macrospace:** `$(macrospace-config)/`
  - **Microspace:** `$(microspace-config)/`
- **What each level can hold:**
  - prompt files: `SYSTEM-PROMPT.md` and `.local.md` (macrospace and microspace), `AGENTS.md`, `AGENTS.local.md`
  - `rules/`, `skills/` and their `.local` twins
  - the script folders and their `.local` twins
  - `MEMORY.md`, `MEMORY.local.md`
  - config: the macrospace has `microspace.toml` and `microspace.local.toml`; the microspace has `config.toml` and `config.local.toml`
  - `secrets/`, except `credentials.toml`, which stays at the user level only
- **The clash rule:** a rule, skill, script or MCP server name defined at two levels refuses the start, naming both places
  - a `.local` file replacing its shared twin at one level is no clash
  - two paths to one file count once
  - text placed by include lines (instructions, memory) and config never clash
  - a clash at a broad level stops every microspace that has the name, so move a skill up a level in the same change that removes it below
- **Check before you pull or install:** `fx-microharness --check-clashes [--microspace PATH]...` lists the clashes, one `ROOT: MESSAGE` line each (exit 1 when any)
  - the installer runs it before it links a new fx-microskills, and refuses the install on a clash the new version brings
- **The OKs:** something dangerous refuses the start unless a broader level OKs it, in a `.local` file only (a pull never brings one):
  - **MCP servers** below the user level count only when named: `macrospace-servers = ["notes"]` under `[mcp]` (the user's `microspace.local.toml` only), and `microspace-servers = [{ name = "web", in = "$(macrospace)/tools/fx-web" }]` (the user's or the macrospace's)
  - **Secrets:** an allow that reaches any level's `secrets/` refuses the start unless it is the user's own and carries `secret = "ok"`
  - **Without its OK** the start is refused, naming the file and the line to add; `--check` lists the same
- **No agent can write an OK:** the user's and the macrospace's `microspace.local.toml` and `SYSTEM-PROMPT*.md` are write-denied at the head of the rule chain


## Logs and log levels

The design is `fx-agents-arch/docs/2026-12-05-better-logging-design.md`.

- **When something fails, read `logs/<program>/current.log` first:** it is under `$(user-state)/` (usually `~/.local/state/fx-agents/logs/`), e.g. `logs/fx-macroharness/current.log`
  - `current.log` links to the newest file; files are named for their first line's time, e.g. `2026-12-05-000012+0800.log`
  - a new file starts at midnight in the file's own offset (not the local one when the human travels) or at 10 MiB; files older than 30 days are deleted
  - agents can read the folder, never write it
- **A line:** `2026-12-05T00:12:03.481+08:00 info pid 4242 agent arch/designer hub: client connected`
  - the time with its offset, the level, the pid, the agent (for an agent's processes), where in the code, the text
- **Levels,** lowest first: `trace`, `debug`, `info`, `warning`, `error`, `critical`
  - the default is `info`: start and stop, connections, agents started and ended; a few lines a minute
  - `critical` is the last line before an unexpected exit
  - message and file contents appear only at `debug` and `trace`; secrets and the human's place never
- **Precedence:** `--log-level LEVEL` on the command line, then (FXMacroscope and microscope only) the `FX_LOG_LEVEL` environment variable, then the program's key, then `info`; an unknown level is an error at start, naming the value
- **The keys:** `[macroharness] log-level` and `[macroscope] log-level` are rows in the macrospace table above; `[harness] log-level` is under the microspace config
  - `[microscope] log-level` (fx-microscope): the same levels, default `info`; the first file that sets it wins: the microspace's `config.local.toml` and `config.toml`, then the user's `$(user-config)/microspace.local.toml` and `microspace.toml`; `--log-level` beats it; applies at microscope's next start
  - FXIsoscope: a launch argument (Xcode's scheme), no config key
  - FXNanovisor: `defaults write au.fjcp.fx-nanovisor log-level LEVEL`

- **Cache writes: the `cache-report` tool** reads the `usage` lines of the micro core's log (`logs/fx-microharness/`) and, for older days, micl's `claude-result` lines (`logs/fx-microclaude/`), two newest dated files each, read-only, and has no config key; its thresholds are in the script (002522)
  - **repeats:** a `usage` line that repeats the same agent's last one within 5 seconds with the same figures (older Claude cores, 055011) is merged into it
  - **by trigger (094842):** the table's third grid counts calls and writes by the `trigger` of each `usage` line (what started the turn, such as `mail` or `limit-retry`; the list is in fx-microharness `docs/context-and-usage-design.md`); a line without one, and every micl turn, reads `unknown`
  - **the count:** the table and summary end with `repeat usage lines merged: N` when N is above 0
  - `cache-report` prints a row per agent: turns, writes per call, hit rate, state (`ok`, `check`, `ALERT`); `cache-report alerts` with `since 15m` prints the start, repeat and end events of that window
  - `cache-report summary` with `since 1h` and `level` (`macrospace`, `microspace`, `agent` or `all`) prints the macrospace, each microspace and each agent with R, W, P, calls, and the all and steady hit rates, summed then divided once
  - **the figures:** writes per call is a turn's cache writes over its `num_turns`; the hit rate is reads over reads, writes and plain input; both are the median of the last five scored turns, three at least
  - **left out:** the first turn after a claude start, an account change or a compaction, and any turn after a gap over an hour
  - **an alert** starts at the second turn in a row where writes per call are above 5k, or above 3 times the agent's trailing 24-hour median (its last five turns left out, ten turns needed) and above 3k
  - **it repeats** each whole hour it holds, and **ends** at the first turn back under
  - **a check** is a hit rate under 93% with no alert; it shows only in the table
  - **to change a threshold,** ask misk: the constants are at the top of `safe-scripts/cache-report.py`

- **The other programs** (the toolbox, microloop, microclaude, the relay, the proxy, the mover) take their level from the program that starts them; they have no key
  - miha passes its level and the agent's name to its children (core, toolbox, proxy, relay) in the environment variables `FX_LOG_LEVEL` and `FX_LOG_AGENT`, not as flags
- **FXIsoscope's files** are in its app's `Documents/logs/fx-isoscope/`, shown in the Files app


## State files and the Claude account switch

Some of the suite's settings are state, not config: commands write them under `$(user-state)/` (usually `~/.local/state/fx-agents/`), never an edit of yours, and no agent can write them from inside the sandbox.

- **The account files** (miha 3.29.0):
  - `claude-accounts.json`: each Claude Code account's name, config directory and email, and which one is active; never a token (the login stays in Claude Code's keychain entry)
  - `usage-limits.json`: always the **active** account's usage figures; each other account's last figures are in `usage-limits-NAME.json` beside it, and a switch swaps them over
  - `usage-spend.json`: `default`'s extra-usage spend, and `usage-spend-NAME.json` each other account's; unlike the limits files these names are fixed and never renamed on a switch
- **The base account shows as `anthropic1`,** and `default` and `anthropic` still work when typed
- **An account** is a Claude Code config directory: `default` is `~/.claude`; every other is `~/.claude-NAME/`, which shares `~/.claude/projects`, so an agent's conversation resumes under any account
- **The commands** (they write the keychain or `$(user-state)/`, so from an agent they need `run-shell` with `unsandboxed: true`, which the human approves; `--add-claude-account` also needs him to sign in in the browser):
  - `fx-microharness --add-claude-account NAME`: signs in to another account (`claude auth login`) and records it; NAME is lowercase letters, digits and hyphens, never `default`, `anthropic` or `anthropic1`; it does not switch to it
  - `fx-microharness --claude-account NAME`: makes NAME the active account; says when it is limited, and that agents stay held until it resets
  - `fx-microharness --claude-accounts [--json]`: lists the accounts, the active one marked `*`, with each one's email and last usage figures
  - `/claude-account [NAME]` (miha-2): the same from a session; bare, it lists the accounts (email, usage, the active one marked), and a name switches, as `--claude-account NAME` does; an unsafe slash command, so an agent's call needs the human's y/N
  - `fx-microharness --remove-claude-account NAME`: forgets the account and deletes its directory (not the shared sessions) and its figures; refused for `default` and for the active account; its keychain entry stays, and the output says which item to delete
- **When it applies:** every agent on `claude-code` moves to the active account at its next turn (a turn in flight finishes under the old one); once maha 1.147.0 or later is running, agents held at a usage limit carry on at once, unless the new account is limited too
- **A missing file** means one account, `default`, active; `fx-microharness --usage` names the active account and lists the others' last figures


## The credentials file

The API keys and tokens live in one file; the full reference is the section "The credentials file" of [config-reference.md](config-reference.md).

- **Where:** `$(user-config)/secrets/credentials.toml` (usually `~/.config/fx-agents/secrets/credentials.toml`), at the user level only; no tier or microspace has one
- **Never touch it:** do not read, print, quote or write it, and ask for no one to paste it; the sandbox rules deny `secrets/` to every tool
- **Format:** TOML; each secret is a table with an `api-key` string, and a dotted table name is a nested table; an empty string counts as no key
- **Its tables:**
  - `[inference.providers.<name>]`: the key for a provider, or for a model shorthand, which is looked up first and then its provider
  - `[web-search]`: the Exa key for `web-search`; the `duckduckgo` engine needs none
  - `[safe-mode]`: the key for `--safe-mode --provider-url` when that endpoint needs one (else the environment variable `MICA_SAFE_MODE_API_KEY`)
  - `[<name>]`: a key an MCP server takes through `env-from` or `headers-from`, or a curated script through `injected:`; both name it as `credentials/<name>`
- **A missing key never stops a session:** the provider starts anyway and the transcript says `no API key`, and each turn on that provider fails until the key is added or `/provider` switches away; an MCP server with no key is left out with a notice, and a curated script that needs one is refused
- **A broken file stops the start:** the error gives the line and column, never the line itself, since it holds keys; `--safe-mode` starts past it, with no keys
- **A key in a config file is refused:** a tier file that sets `api-key` is rejected; never suggest `config.toml` for a key
- **To add or change a key,** guide the human, who edits it by hand in his editor, and give him the placeholder table only:

  ```toml
  [inference.providers.example-provider]
  api-key = "PASTE-THE-KEY-HERE"
  ```

  - Say the file's path and the table to add; never ask for the value
  - Tell him to keep the file private to him (mode 600)
- **Check it** with `fx-microharness --check`: it reports a file that does not parse, by line and column


## Can you edit it sandboxed?

The sandbox's rules decide, and they can change: when an edit fails with "Operation not permitted", call the edit tool with `unsandboxed: true` (the human approves each call at the prompt) instead of asking him to make the change.

| File                                                                                                                                          | Edit it with                                                                                                                                                         |
| --------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `.microspace/config.toml`, `config.local.toml`                                                                                                | the unsandboxed edit: the shipped rules keep `.microspace/` read-only except what they list                                                                          |
| `.macrospace/config.toml`, `config.local.toml`                                                                                                | the unsandboxed edit                                                                                                                                                 |
| `~/.config/fx-agents/macrospace.toml`, `macrospace.local.toml`, `microspace.local.toml`                                                       | the unsandboxed edit (`microspace.toml` is never edited)                                                                                                             |
| `.microspace/AGENTS.md`, `AGENTS.local.md`, `MEMORY.md`, `MEMORY.local.md`, `rules/`, `skills/`, `transfer/`, `mail/`                         | sandboxed                                                                                                                                                            |
| the macrospace's `AGENTS.md`, `AGENTS.local.md`, `MEMORY.md`, `MEMORY.local.md`; the user's `AGENTS.local.md`, `MEMORY.md`, `MEMORY.local.md` | sandboxed                                                                                                                                                            |
| the user's `AGENTS.md`                                                                                                                        | read-only: a link into the installed release; change it in fx-microskills, and it arrives with each release (`AGENTS.local.md` is the editable one for this machine) |
| the user's and the macrospace's `secrets/`                                                                                                    | never: the rules deny reading and writing them                                                                                                                       |

- A change to a microspace config's `[toolbox] rules` applies only after the agent restarts (`/restart`); say so
- Check the result with `fx-microharness --check` (config and sandbox warnings); for a macrospace file, relaunch FXMacroscope and read any alert, which names the file and the problem


## Where the full lists are

| Settings                                         | Doc                                                                                                        |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| Microspace config keys, sandbox ops, MCP, Chrome | this skill's `config-reference.md`, fx-microharness `config-tiers-design.md`, `config-hierarchy-design.md` |
| The credentials file's tables                    | this skill's `config-reference.md` ("The credentials file")                                                |
| `[macroharness]` keys and flags                  | fx-macroharness `docs/protocol.md` (the options and config table)                                          |
| `[macroscope]` keys, window colour               | fx-macroscope `docs/functional-design.md` (the macrospace and window colour paragraphs)                    |
| `exclude`, `coordinator`, `[mail]`, `recipient`  | fx-macromail `docs/functional-design.md` (Settings)                                                        |
| Why the files are laid out so                    | fx-agents-arch `docs/config-v2-design.md`                                                                  |

The repos are siblings of the microspaces in the macrospace; read them there.


## Keeping this skill current

- A release that adds, renames, removes or changes the default of a config key updates the macrospace table above in the same release: each program's repo does it in its done-check, mailing fx-microskills' engineer with the key, its values and default, the file and section, when it is read and the release
- Where a program's docs are generated from its defaults (miha's `--reference --defaults microspace.toml`, kept as this skill's `config-reference.md`), this skill points at them rather than repeating the keys: change the pointer, not a copy
