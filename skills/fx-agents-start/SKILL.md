---
name:        fx-agents-start
description: "Use when starting or listing other agents (`start-agent`, `list-agents`), when a start is refused, or when you are a transient agent someone else started."
---


# Starting agents, and being started

**Use when** an agent starts or lists other agents with the `start-agent` and `list-agents` tools, or when you are a transient agent someone else started: you want help from another agent, or are asked to start one; a start was refused (`microspace-full`, `name-taken`, `unknown-microspace`, `bad-provider`, `bad-model`); your first turn shows a `[started by: ..., role: ...]` line; or you need to know who is active in a microspace.

- The design is fx-agents-arch's `docs/agent-starting-design.md`; this suite's practice (who starts agents, the transient agents' rules, the roles) is in fx-agentic-wow, and a macrospace's or microspace's `AGENTS.md` wins over anything here


## When the tools are there

- **`start-agent` and `list-agents` exist only when the macro harness offers them** (FXMacroscope's window, with a current fx-macroharness); without them, ask the human, or mail an agent that already exists
- **Folder and file agents alike:** the MICA behind an open editor or viewer has them too; an anonymous session doesn't
- **Within the window's macrospace:** a microspace outside it is refused (`unknown-microspace`)
- **Elsewhere the tools say they need FXMacroscope,** as `/open-file-viewer` does; don't look for another way to start an agent


## Whether to start one

- **The instructions decide who starts agents,** not the tool: there is no technical guardrail, so read fx-agentic-wow's agent-starting practice and the macrospace's `AGENTS.md`
- **If you may not start one,** ask `arch`, or run `list-agents` and mail an agent that is already active
- **No approval gate:** nothing asks the human first; he is told afterwards by a report ("agent started", with who started it, the model, the role and the task's first line), and stops agents himself; the start and the stop are also recorded in the audit log he reads, like every other action


## `list-agents`

- **Arguments:** `microspace`, a macromail code or a path; default, your own
- **It answers with each agent, inactive ones too:** name, address (`CODE/NAME`), starter (an agent's address, or the human's login name), role, provider, model and tier, and state: `working`, `working (stops after this turn)`, `idle`, `waiting`, `approval`, `stopped (by X)`, `asleep` (`paused` on the wire; only bookkeeping, mail wakes it), or `unknown` for an agent the harness doesn't run, such as one in a terminal (an inactive agent shows its status instead, below)
- **You are in your own list,** and count towards the cap
- **An active file agent shows with its `file`** (the file's path) and counts towards the cap like any other; an inactive file agent is listed too, with its status
- **An inactive agent shows its status** in place of a state: `inactive`, `exited`, `failed`, `stopped` or `stopped-has-mail`
  - an agent run outside the harness shows with the active ones, as `active-elsewhere`, and counts as active
  - an inactive folder agent can be mailed by its address, which wakes it unless it is stopped
  - an inactive file agent's mail waits until its file is opened
- **Use it before every start:** an idle or inactive agent may do the job, and it shows which names are taken


## `start-agent`

- **`microspace`:** a macromail code or a path; default, your own
- **`name`:** the new agent's name, which makes its address `CODE/NAME`
  - how to name an agent is in fx-agentic-wow's agent-starting practice
  - a name already taken, or one whose slug is, is refused (`name-taken`); the refusal names the holder, whether it is active or inactive, and a free name of the same role (`designer-3` taken, so `designer-4`)
  - **mail the holder** when its earlier work is like the new task: mail wakes an inactive folder agent (unless stopped) with its old context, which is already paid for
  - **start the free name** when the task is new: a fresh context is leaner; use the one the refusal offers, not one of your own
  - **a refusal with no free name in it** (an older maha, or a name MICA itself refused): add `-2`, `-3` and try again
- **`tier`:** optional, e.g. `large`, `medium` or `small` (any tier the config defines): how capable a model the agent needs
  - pass it alone: since miha 3.28.0 `provider` and `model` may be left out, and are ignored under a tier
  - the agent follows the config's provider, on that tier's model, so it moves when the human changes the default provider
  - name the capability in `tier` rather than choosing a shorthand such as `claude-code-opus` to get it
- **`home`:** optional, a directory of that microspace, relative to its root (omitted, the root); the new agent starts there, its package (`<slug>.agent`) is made in that folder's `agents/` folder, and that folder is its home: it returns there when a turn that moved it ends, and moving the package is the only way to change it (there is no `/home`)
- **Where an agent lives** (agent packages, miha-2): in a package `<slug>.agent` (the name's slug, as in `engineer.agent`; `agent-HHMMSS.agent` when unnamed) in the `agents/` folder of its home (older packages sit in the home itself), not under `$(microspace-config)/agents/<id>/`; its history is in the package's git-ignored `conversation/`, its identity in `agent.json`; its temp directory stays `$/tmp/<stamp>/`; `list-agents` finds an agent by name or stamp, never by a path
- **`provider` and `model`:** only to pin a provider or model on purpose, for the agent's life; one that doesn't resolve is refused (`bad-provider`, `bad-model`) with the harness's text
- **`role`:** the name of a role that has a folder under `roles/` (a role with no folder is refused): the agent's own role (fx-agentic-wow lists them), so its instructions, rules and skills load
- **`task`:** the first message, delivered at the new agent's first prompt as a message from an agent (never as the human's)
  - make it complete: the new agent has none of your context, so say what to do, which files to read, where to write, and when you want it back
  - say how the result comes back: by macromail to you, with the path of any file
- **Counted, and capped:** the harness caps the active agents per microspace (99 by default; the human sets it with `agents-per-microspace`), whoever started them, the human's own and yours included, busy or idle, file agents too; every transient agent also counts towards the usage pacing while it works
  - **A full microspace refuses the start** (`microspace-full`) and lists its active agents; send the work to one of them by macromail instead of retrying
  - **The human is never refused:** his New Agent always opens and counts towards the cap, so a start that worked a minute ago may be refused now
- **It can't be taken back:** ^C doesn't stop a start once sent
  - on a timeout, run `list-agents` to see whether the agent is there; never start again
  - to end an agent for good, ask the human
  - to make an agent stop after its turn, see [stopping an agent](#stopping-an-agent-and-carrying-on)
- **Tell the human** in your reply that you started an agent: its address, role and what you asked of it


## If you are the one that was started

- **You know your starter and role:** the first turn's `<turn-context>` has a `[started by: arch, role: review]` line, and your first message came from an agent; your starter is the one to report to
- **Your home is the folder above the `agents/` folder your package lives in** (the root of the microspace you were started in, unless the start gave a `home`): `cd` to where the work is; the harness takes you home when the turn ends (the user-level `AGENTS.md` says how)
- **`end-agent` (miha 3.3.0 and later):** who calls it, and when, is in fx-agentic-wow's agent-starting practice; otherwise stopping an agent stays the human's
  - **An ended transient agent may be archived (maha 1.174.0 and miha 3.63.0 and later):** the macro harness archives it about an hour after it ended (`[macroharness] archive-after-minutes`, see the `fx-agents-config` skill), once it is inactive, with no mail waiting and not starred; before those versions nothing is archived
  - **Before you end,** write what must outlive the job (`MEMORY.md`, the docs, the item): archiving deletes your `$(tmp)/`, and the whole agent is deleted 30 days after archiving (`archive-keep-days`)
  - **The starter:** within that hour, mail reaches an ended transient agent and wakes it, so re-task it then; after that, start a new one
  - **Mail to an archived agent** goes to the microspace's mail recipient, as for a deleted agent


## Stopping an agent, and carrying on

Offered by miha 3.48.0 and later, only when the hub offers `agent-stop`.

- **`stop-agent-after-turn`:** the agent finishes its turn, then waits at its prompt
  - **Who may stop:** the human, any agent of the macrospace, or the agent itself
  - **Stopped is not asleep:** an asleep agent wakes on mail; a stopped one wakes only for the human
  - **Mail to a stopped agent waits** and doesn't start it
  - **A stop lasts** until Carry On, across a relaunch of FXMacroscope
  - **`list-agents` shows it:** `working (stops after this turn)` until the turn ends, then `stopped (by X)`
- **`carry-on-agent`:** lifts a stop
  - **Who may carry on:** the human any stop; an agent only its own
  - **Mail waiting** is delivered on Carry On
- **Use them sparingly:** stop an agent only for a reason the human would share (a runaway, a clash); say why in the mail you send it
- **Both are audited,** with who asked


## An agent that won't start because it is a copy

- **The refusal:** "another package has its id, so every copy refuses until one is given a new id", naming the packages
- **The fix:** `fx-microharness --new-agent-from-copy PATH`, run from the copy's own microspace (PATH: the copy's package folder, the `<name>.agent/` folder)
  - **It makes the copy an agent of its own:** a new stamp, with its `claude-session` and copied lock record gone
  - **It prints the new stamp**
  - **Exit codes:** 0 made, 1 refused, 2 usage, 3 held by an active agent
  - **On exit 3** a session holds the copy: ask the human, and don't stop it yourself
  - **It needs the human's approval:** an agent runs it unsandboxed, so it asks his y/N; when he is away, park it for his return
- **If asked to fix a refusal:** run it for the copy the human names; never guess which package is the copy


## What isn't here

- **The limits** (the usage pacing, reporting each start to the human) are in the `AGENTS.md` files, which are arch's; this skill says how the tools work, and above, how this suite uses them
- **Mail:** see `fx-macromail-micro-skill` for addresses, replies and the thread cap
