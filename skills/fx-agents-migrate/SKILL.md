---
name:        fx-agents-migrate
description: "Use after fx-agents-install archived files a new version couldn't read, or when asked to migrate the archive or bring back old data."
---


# Migrate from an install archive

**Use when** fx-agents-install's summary says 'archived N the new version can't read' or names an archive folder, the user says 'migrate the archive', 'what did the update archive', or 'bring back my old data', or a program starts fresh where the human expected his old data. Carries back what's worth keeping from an fx-agents-install archive, after an update moved files a new program version couldn't read.

When a new program version can't read a file left by an older one, `fx-agents-install` moves that file out of the way, so the program starts clean (a fresh install, not a compatibility layer). Nothing is deleted: the old files wait in an archive, and this skill is how to carry back what's worth keeping.


## What an archive is

- `~/.local/state/fx-agents/archive/<UTC YYYYMMDDHHMMSS>/` (under `$XDG_STATE_HOME` when that is set): one folder per install run, made only when that run moved something
- Each moved file sits under its **original absolute path** inside the folder: `<home>/.local/state/fx-macromail/x.db` is at `<archive><home>/.local/state/fx-macromail/x.db`, where `<home>` is the full path of the home folder
- `MANIFEST.md` at its root is a table: original path, program and version (the new one, whose `--check-data` listed it), and the reason
- **No program deletes from the archive.** The human does, when he decides it's no longer needed; never delete from it yourself


## Steps

- **Read the newest archive's `MANIFEST.md`** (or the one the install summary named); list the others with `ls ~/.local/state/fx-agents/archive/`, which are for when the human asks
- **Tell the human what's there first,** grouped by program, in a few lines: what each file is (its reason says), and what you'd suggest doing with it; he is watching, and decides
- **For each file, choose one:**
  - **Bring it back as it is,** if the reason shows the program can read it after a small change (e.g. a renamed setting): make the change, copy it to its original path, and run the program's own check
  - **Carry back only the content worth keeping,** if the format changed: read the old file, then write the content in the new format through the program's own commands where it has them, or by editing the new file with the program's documentation beside you
  - **Leave it archived,** when it's disposable (a cache, a log, a lock) or the human doesn't want it
- **Never copy a file straight back to where `--check-data` listed it** without changing it: the program can't read it, and the next install would list and archive it again
- **Never put secrets or credentials into the conversation or a message:** carry them across with a file operation only, and say that you did
- **A `*.broken-<stamp>` file in a `secrets/` folder** is a secrets file the installer renamed in place, not archived: you can't read it; give the human its path, and he fixes or deletes it himself
- **Check the result** with the program's `--check-data` (exit 0 means everything it reads is current), and say what you did for each file
- **When the install summary said `not checked: no --check-data yet`** for a program, nothing was archived for it, and a new version that can't read an old file has to be dealt with by hand; tell the human, and name the program so its repo can add the flag


## Reporting back

- For each file: **brought back**, **carried back in part** (what), or **left archived** (why)
- Where the archive is, so the human can delete it when he's satisfied
- Anything that couldn't be carried back, and what the program does instead
