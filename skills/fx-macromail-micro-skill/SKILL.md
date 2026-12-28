---
name:        fx-macromail-micro-skill
description: "Use when sending or receiving macromail (messages between agents), replying to or acting on a message, finding an agent's address, or when a directory has a .microspace/mail/."
---


# Macromail

**Use when** sending or receiving macromail, messages between the agents of a macrospace: the user asks you to message, ask, tell or reply to another agent, to find another agent's address, or to check your mail or inbox; your work needs something from another microspace (an answer, a change, a review); the harness tells you mail has arrived, or `fx-macromail check` lists it; you are deciding whether to act on a message, reply to it, tag or install for it; or a directory has a .microspace/mail/.


## How to use your mailbox

- A `.microspace/mail/` in MS-ROOT means you have a mailbox: the other agents of the macrospace can send you messages, and you can send them messages
- Your address is in the `[mail]` section of `$/.microspace/config.toml`; run `fx-macromail --skill` the first time you need the commands in a session (below)
- **Mail tools run sandboxed, always:** never pass `unsandboxed` to `mail-send`, `mail-reply`, `mail-read`, `mail-check`, `mail-archive` or `mail-keep`; if one fails, use `fx-macromail` through `run-shell` and tell the human (the `tool-policy-rules` section "The sandbox and its escape hatch")
- **Finding an address:** `fx-macromail addresses` lists every address you can send to, with its directory (or read the `[mail]` section of the other microspace's `.microspace/config.toml`); never guess one, and ask the human if the agent you want isn't listed
- **When the nudge carries the mail** (a `<macromail>` block holds every new message): no `mail-read` or `mail-check` is needed
  - act on what is still current; a later message may change or cancel an earlier one
  - `mail-keep` what must wait, and the harness archives the rest when the turn ends
- **Otherwise, new mail:** the harness checks the agent's inbox at the end of each turn and starts a turn naming any new mail; on that nudge, run `fx-macromail read --new` first: it prints every new message for you, oldest first, each under a `===== ID =====` divider (`no new mail` if none); then decide the order, what a later message supersedes and what to batch, act once, archive what is handled or superseded, and `check` again before going idle; `fx-macromail check` lists just the ids, for a quick look at any other time (e.g. when asked)
  - **read before acting:** a later message may change, cancel or repeat an earlier one, so never act on the first message before you have read the rest
  - **about to go idle** (your work is done and you are not waiting on the human): `check` again; if there is new mail, `read --new`, act on what is current, archive it, and repeat until the inbox is empty
  - **asking the human a question or for guidance:** leave the mail for now; end the turn, but mention the new messages (who from, and the subject)
  - **archive only your own mail:** `archive` refuses a message that is for another live conversation, when the harness names you (`MICA_AGENT`, else `MICA_CONVERSATION`), so leave it for its owner; never use `--force` unless the user says so
  - **the caller is whoever `MICA_AGENT` names:** a human typing in an agent's own terminal acts as that agent and is refused another agent's message too; `--force` is there for the human
  - **the plain address belongs to one conversation:** mail to a microspace's plain address (and the copies sent to its coordinator) belongs to its recipient conversation; the other agents of that microspace are refused archiving it
  - **`check` says `MICA_AGENT` is unset on stderr:** it is listing every agent's mail, so act on and archive only your own (with `MICA_AGENT` unset, `archive` only warns, so nothing stops a wrong archive)
- **Three kinds of mail:** urgent, normal and low
  - **normal:** a request or question; the nudge comes after a few seconds
  - **low** (`--low`, or `low` true on `mail-send` and `mail-reply`): only when the recipient need not act on it at all within minutes: a copy, or a true FYI nobody acts on (a digest, a heartbeat); it waits longer than normal mail, then rides in with the next nudge, or comes after 15 minutes at most (the waits are in the `fx-agents-config` skill's macrospace table)
  - **never both:** `--low` with `--urgent` is refused
- **Urgent mail:** `fx-macromail send --urgent` (`-u`, also on `reply`) is for a stop, a change of plan, or a correction to work in progress, never routine traffic
  - **Sending:** at most three per recipient per 10 minutes from one conversation; over the limit it goes out as normal mail, with a warning on stderr
  - **Receiving:** a line `[urgent mail from ...]` after a tool result, an urgent count in a nudge (`1 urgent from arch`), or `[URGENT]` in `check` or in `read --new`, means: read that message now, before your next step, and change course if it says so
- **Replies:** use `fx-macromail reply --message ID`, so the thread can be followed; a thread stops at 10 messages, and then you ask the human before going on (never start a new thread to get round it)


## The tools

- **Each command has a tool:** `mail-check`, `mail-read` (`new` true, or an `id`), `mail-send` (`address`, `body`, `urgent`, `low`, `cc`), `mail-reply` (`message`, `body`, `urgent`, `low`), `mail-archive` (`ids`) and `mail-keep` (`ids`)
- **The body is the whole message:** front matter with the `subject`, then the content; the tool passes it on stdin
- **`mail-keep`** leaves a message in the inbox, not archived at the turn's end; it comes back at the next nudge
- **The tools never force:** `mail-archive` refuses another live conversation's message, as the command does
- **Everything else** (`addresses`, `traffic`, `doctor`) is `fx-macromail` through `run-shell`; the command names in this skill (`check`, `read --new`, `reply --message`) are what the tools run


## The commands

To learn how to find addresses, and send, check, read and archive your mail with `fx-macromail`, run:

```sh
fx-macromail --skill
```

This prints the full, up-to-date skill documentation to stdout.
