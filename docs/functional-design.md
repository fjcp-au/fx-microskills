# fx-microskills functional design

This document says what fx-microskills does for the user and the AI agents that work for him. The technical design, in [technical-design.md](technical-design.md), says how.


## Purpose

- **One place for the user-level instructions:** the rules, skills and curated scripts that apply in every microspace, held in one git repo that the user reviews
- **The installed copy is the released copy:** the user config folder `~/.config/fx-agents/` points at this repo, or, on other laptops, at the release unpacked by fx-agents-install
- **The user's review is the security gate:** what runs on the host without a prompt is only what he has read in a commit

The repo serves fx-microharness (MICA), which loads it into every agent's system prompt and offers its scripts as tools.


## Who uses it

- **The user:** reviews every change and decides what ships; his own preferences (spelling, voice, the shorthand "ship it" and "pull") live in `AGENTS.md`
- **The AI agents:** read the rules and skills on every session, and call the scripts for git, releases and installs
- **arch and the repo agents:** request changes through macromail, and arch files backlog items for this repo; the repo has no backlog of its own

Changes to this repo come from its own engineer agent, on a branch and after review, never straight from another repo.


## What the repo provides

- **Instructions:** `AGENTS.md` (the user-level instructions, the name Micah, the house rules for writing and for work)
- **Rules:** always-loaded rules for tool policy and reply style, and rules scoped to file globs for Markdown, prose and Python and SVG
- **Skills:** named procedures the agent reads when a situation matches, such as a big code review, a line edit, a Chrome session or starting another agent
- **Safe scripts:** git operations and read-only host checks, run on the host with no prompt
- **Unsafe scripts:** the mail tools, run inside the sandbox, and, with `unsandboxed: true`, on the host behind the user's y/N
- **Reported scripts:** the release, install, push and branch-delete steps, run on the host and recorded in the audit trail
- **The installer:** a single-file script that installs the whole suite from GitHub releases, without the source


## Installing the suite

- **Without the source:** `fx-agents-install` fetches each repo's latest release, checks it against its `SHA256SUMS`, and installs it where the home laptop's own builds go
- **Nothing to remember:** it looks at what is installed, not at a record of its own, so `--list` and the up-to-date check read the programs' versions
- **Data is not lost:** before a program moves to a new version, the new program checks the files of the old one; anything it cannot read is moved to an archive, with a manifest, and never deleted
- **Shipped files are kept:** where a release ships defaults (fx-microharness's `microspace.toml` and `SYSTEM-PROMPT.md`), an edited copy is kept, with advice to move the changes to the `.local` file
- **Upgrades that need data steps:** one-off scripts (such as moving `convos/` to `agents/`) run once, after the programs they need are installed, and record that they ran
- **Every machine runs a release:** a config link into a source checkout is moved to the installed release, so a change reaches agents only once it is released



## Behaviour the agents rely on

- **Scripts report, they don't guess:** a missing or wrong config is a one-line error that names the file; a refusal names the reason and changes nothing
- **Scripts never write to the sandbox's view of the repo:** they refuse to run where `tmp/` or a build directory is a link
- **Curated scripts use the standard library only:** they run under the interpreter MICA resolves, so they need no install step


## Security

- **The review is the defence:** every AI-authored change to a script folder is treated as hostile until the user has read the diff
- **The writable folders are deliberate:** only a session in this microspace can write the three script folders; in any other microspace the user-level links are read-only
- **The rules do not stand in for the sandbox:** where a rule has to hold when an agent errs, it lives in the sandbox or in code, not in an instruction


## Out of scope

- **Harness behaviour:** what MICA does with the rules, skills and scripts is in fx-microharness
- **Product backlogs:** kept in fx-agents-arch, filed by arch
- **The suite's architecture and the distribution design:** in fx-agents-arch
- **Chrome, the signed-in browser:** driven by MICA's own tools, under the chrome-driving skill
