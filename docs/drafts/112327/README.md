# 112327: cache-report counts every call (drafts)

Drafts for the user's approval. Nothing here is installed; the script is a safe script, so it changes only with his approval.

- **What changes:** `cache-report` reads the micro core's `usage` lines (one per model call, with a cause) as well as micl's `claude-result` lines
- **Needs first:** fx-microharness's branch `imp/112327-usage-line` (8e9e0295) released; until then the script finds no `usage` lines and shows what it shows today, plus the new table


## What the script does now

- **Reads** the two newest dated files of `logs/fx-microharness/` and of `logs/fx-microclaude/`
- **Counts every call, once:** an agent's `claude-result` lines from its first `usage` line on are ignored; the `compacted` line is never read
- **Scores only normal calls:** the rolling figures and alerts ignore the causes `first`, `compaction`, `after-compaction` and `idle-gap`; they are counted
- **Table:** one row per agent, with new columns `calls` (all) and `all writes per call`
- **Second table, "writes left out, by cause":** calls, tokens written and share of all writes for each cause; the shares add to 100%
- **A `usage` line's `input`** is the whole prompt, so plain input is `input` less `cache_read` and `cache_created`
- **Never read:** a conversation's segments


## Copy-in steps

- `docs/drafts/112327/cache-report.py` to `safe-scripts/cache-report.py`
- `docs/drafts/112327/test_cache_report.py` to `tests/test_cache_report.py`
- The `README.md` row and the `skills/fx-agents-config/SKILL.md` lines: `docs.md` here holds the new text
- Run `uv run pytest tests/test_cache_report.py` and `tests/test_scripts*` checks that read the front matter; coverage must stay 100%
- Install only at the user's next restart, after fx-microharness's release


## Not done

- No test or build has run: the review comes first
