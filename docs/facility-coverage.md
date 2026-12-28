# Facility coverage

Covers where an agent learns each tool of FXMacroscope and FXIsoscope, and the judgment it needs.
Leaves the tools' own behavior to their descriptions and the survey to fx-agents-arch's `docs/investigations/2026-12-02-090011-skills-for-scope-facilities.md`.

- **Moved to fx-agentic-wow (063610):** the rows for `release-gate`, `publish-release`, `install-release`, `install-binaries` and `build-queue` went with their scripts; a skill or rule named below that is no longer in this repo is covered in fx-agentic-wow
- **One row per tool,** written by hand: a row records a judgment, not a fact the code can derive
- **Covered by:** `description` (the tool's own text is enough), a skill's name, or `nothing needed`
- **A new tool gets a row** in the release that adds it


## Tools

| Tool                                                                                           | Covered by                                      | The judgment, in a few words                      |
| ---------------------------------------------------------------------------------------------- | ----------------------------------------------- | ------------------------------------------------- |
| `set-progress`                                                                                 | description, user `AGENTS.md`                   | three or more steps; keep it true                 |
| `start-agent`, `list-agents`                                                                   | `fx-agents-start`                               | whether to start one; the cap                     |
| `end-agent`                                                                                    | `fx-agents-start`                               | only a helper, only when its starter says         |
| `stop-agent-after-turn`, `carry-on-agent`                                                      | `fx-agents-start`                               | stopping is the user's; carry on what you stopped |
| `mail-send`, `mail-reply`, `mail-read`, `mail-check`, `mail-archive`                           | `fx-macromail-micro-skill`                      | read all new mail first                           |
| `mail-recipient`, `mail-deliver`, `mail-mover-restart`                                         | `fx-macromail-micro-skill`                      | rarely yours; mover restart asks the user         |
| `schedule-prompt`, `cancel-prompt`                                                             | description, `parallel-work`                    | schedule rather than poll; cancel what is done    |
| `set-pacing`                                                                                   | `pacer-and-waiting`                             | never to speed yourself up                        |
| `agent-sleep`, `agent-sleep-idle`, `agent-wake`                                                | `pacer-and-waiting`                             | wakes on mail; not to save a limit                |
| `agent-restart`, `context-compact`, `context-clear`                                            | `pacer-and-waiting`                             | last in a turn; write down what must outlive it   |
| `star-on`, `star-off`, `stay-awake-on`, `stay-awake-off`                                       | description                                     | only when the user asks                           |
| `file-view`, `file-edit`                                                                       | the skill on showing the human files            | view to read, edit to change                      |
| `attachments`                                                                                  | `images-and-attachments`                        | shrink or drop; restore only for a need           |
| `ask-human`                                                                                    | `tool-policy-rules`, `reply-style-rules`        | only for what no tool can do                      |
| `read-file`, `edit-file`, `write-file`                                                         | `tool-policy-rules`                             | read before every edit; never make up a sha       |
| `read-binary`                                                                                  | `images-and-attachments`, `render-svg-to-png`   | an SVG is rendered first                          |
| `run-shell`, `shell-wait`, `shell-interrupt`                                                   | description, `parallel-work`                    | never detach a command                            |
| `microspace-list`, `microspace-new`                                                            | description                                     | nothing needed                                    |
| `agent`, `agent-rename`, `agent-relink`, `agent-delete`                                        | description                                     | delete only when the user asks                    |
| `model`, `provider`, `tier`, `claude-account`                                                  | description, user `AGENTS.md`                   | change only when the user asks                    |
| `emergency-on`, `emergency-off`                                                                | user `AGENTS.md`                                | only on the user's word                           |
| `remember`                                                                                     | description, the system prompt's Memory section | dated, short, true                                |
| `chrome-open`, `chrome-read`, `chrome-act`, `chrome-screenshot`, `chrome-tabs`, `chrome-close` | `chrome-driving`                                | what the user's approval covers                   |
| `render-web-page`, `fetch-url`, `web-search`                                                   | `tool-policy-rules`                             | `fetch-url` first                                 |
| `run-safe-script`, `run-unsafe-script`, `run-reported-script`                                  | `tool-policy-rules`, `create-script`            | the three tiers                                   |
| `git-*` tools                                                                                  | `tool-policy-rules`                             | use them, not raw git                             |
| `markdown-format`                                                                              | `markdown-rules`                                | tables are aligned in files                       |
| `version`, `scratch-move`                                                                      | description                                     | nothing needed                                    |
