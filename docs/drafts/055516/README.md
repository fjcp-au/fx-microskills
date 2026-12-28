# 055516: cache-report `summary` and `level` (drafts)

- Drafts for the user's approval
- Nothing here is installed
- `cache-report` is a safe script, so it changes only with his approval

- **What changes:** a new command `summary` and a new argument `level`
- **Built on:** 112327's draft (`docs/drafts/112327/`, branch `imp/112327-cache-report`), the same script; copy that in first, or this one over it, which includes it
- **Not built:** the hourly history writer (step 4 of the design): only on the user's yes


## What `summary` does

- **Sums, then divides once:** cache reads R, cache writes W and plain input P over the calls in the window, never an average of rates
- **Three levels:** the macrospace, each microspace (the code before the slash), each agent
- **Two rates:** `all` is R over R, W and P for every call; `steady` is the same over normal calls only
- **Cause shares:** under the macrospace row, each cause's share of all W
- **`since`:** default 1h for `summary` (15m for `alerts`); the header adds `(covers 14h)` when the two logs hold less
- **`level`:** `macrospace`, `microspace`, `agent` or `all` (default)
- **Read-only,** numbers and addresses only, as before


## Copy-in steps

- `docs/drafts/055516/cache-report.py` to `safe-scripts/cache-report.py`
- `docs/drafts/055516/test_cache_report.py` to `tests/test_cache_report.py`
- `README.md`, the `cache-report` row: add "`summary [since 1h] [level]` prints the macrospace, each microspace and each agent with R, W, P, calls, and the all and steady hit rates, summed then divided once"
- `skills/fx-agents-config/SKILL.md`, the cache-writes bullet: add the same line, and that `level` is `macrospace`, `microspace`, `agent` or `all`
- Run `uv run pytest tests/test_cache_report.py` and the `tests/test_scripts*` front-matter checks; coverage must stay 100%
- The new `level` argument changes the tool's schema: install at the user's next restart


## Not done

- No test or build has run: the review comes first
- The watcher's rule is arch's, step 2
