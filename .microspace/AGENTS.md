# Instructions for AI agents

## Documentation

See `$/README.md` for an introduction.


## The writable script folders are by design

- `$/safe-scripts/` and `$/unsafe-scripts/` are write-granted in `.microspace/config.toml`, because this repo is where the suite's curated scripts are written and reviewed
- This checkout is the source only: the user-level script folders link into the installed release (`~/.local/share/fx-microskills/current/`), which no agent can write
- Agents get a change to a script only once it is released and installed; `fx-microharness --check` has nothing to warn about for it
- Keep the exception to the two script folders: grant write on nothing else that a script or the toolbox runs, and leave the review of every change to the user's git review


## Done-check

- A release that adds, renames or removes a config key, or changes its default, updates `skills/fx-agents-config/SKILL.md` in the same release
- For another program's key, that program's repo asks this one, naming the key, its values and default, the file and section, when it is read and the release
