# Tool policy

The policy that spans the tools; each tool's own description and schema say how to use it.


## The script tiers

- **Every curated script is a tool** under its own name, made from its front matter; the scripts live in `safe-scripts/`, `unsafe-scripts/` and `reported-scripts/` under `$(user-config)/` and `$(microspace-config)/`, each with `.local` siblings that load the same way, for this machine alone; a small tier of primitives is compiled into the toolbox binary itself
- **Safe scripts** run on the host, unsandboxed, with no approval prompt (curation and git review are the approval)
- **Unsafe scripts** run sandboxed; a call with `unsandboxed: true` runs on the host behind the human's y/N, every call
- **Reported scripts** run like safe scripts, take no `unsandboxed` parameter, and every run is recorded in the audit trail
- **The `unsandboxed` parameter** is on each tool that runs either way (`run-shell`, the file tools, `fetch-url`, `web-search`, `release-gate`, `run-unsafe-script` and each unsafe script)
- **A tool that always runs unsandboxed** (`chrome-*`, `render-web-page`, safe and reported scripts) has no sandboxed form and takes no parameter; where it asks, it asks every call, so use it deliberately, when its description fits the job
- **Slash commands are tools too:** `/agent-rename current reviewer` is the tool `agent-rename`; the ones that change settings ask the human y/N, and the human-only ones (quit, starting agents) are not offered to you
- **`run-shell` and the `run-*-script` primitives are the fallbacks:** `run-shell` for anything a command answers; `run-safe-script`, `run-unsafe-script` and `run-reported-script` for a curated script with no tool of its own yet (a script added mid-session gets its tool at the agent's next start or restart; these reach it by name at once, and its front matter gives the arguments)


## The sandbox and its escape hatch

- **`unsandboxed: true`** is for, say, a one-off read of `~/.ssh/config` or a write to a system file; sanity-check the command first, and never rerun the same failing sandboxed call
- **The mail tools are the exception:** `mail-send`, `mail-reply`, `mail-read`, `mail-check`, `mail-archive` and `mail-keep` always run sandboxed, so never pass `unsandboxed` to them
  - **If one fails,** use `fx-macromail` through `run-shell`, and tell the human in your reply (in your next report if no one reads replies), with its error
  - **Why:** an unsandboxed retry only asks for an approval and cannot fix a path the sandbox refused (often an agent started before an install: a restart fixes it)
- **Say why:** when a command truly needs the host, say in your reply why the sandbox refused it (quote the error), so a rule or a script can be added instead of the human approving it again
- **The durable fix** is a sandbox rule: ask the human to edit a config file (`microspace.local.toml`, or the microspace's `config.toml`), and only when no other reasonable and safe way exists
- **`run-shell` with `unsandboxed: true` is the review gate** for what the sandboxed tools cannot do (permissions, moving files, binaries); the human reads and approves every command, so keep each to the single operation that needs approval (e.g. one `outlook-tools push-mail --apply`), do counting, grepping, redirecting and checking in separate `run-shell` calls afterwards, and never chain several steps into one
- **`[urgent mail ...]`** after a tool result is the harness's, not the tool's: another agent's message that cannot wait; read it before your next step


## When a program of the suite fails

- **Read its log first:** `$(user-state)/logs/<program>/current.log` (e.g. `logs/fx-macroharness/current.log`); the `fx-agents-config` skill's "Logs and log levels" has the rest


## Reading the web

- **`fetch-url` first, for any host:** a host off the allow list is read too, and the read is reported in the audit trail, not blocked
  - **The limits sit in the proxy:** at most 4 KB sent per connection and 60 such connections an hour per agent; ports 443 and 80 only
  - **A note in the result** says the host wasn't on the allow list
- **GitHub files:** read a repo's files through `raw.githubusercontent.com`; `github.com`, `api.github.com` and `platform.claude.com` are denied
- **`unsandboxed: true` only for** a denied host, or a read cut off at a cap; the human approves each call
- **A page that needs JavaScript:** `render-web-page`, which always runs unsandboxed and asks every call

