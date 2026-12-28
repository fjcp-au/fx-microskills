# 112327: new text for the README row and the skill

Replace as below once the script is copied in.


## `README.md`, the `cache-report` row (line 62), from "Read-only:" to "never log text"

Read-only: each agent's cache writes per call and cache hit rate, from the micro core's `usage` lines (the two newest dated files of `~/.local/state/fx-agents/logs/fx-microharness/`) and, for the days before it logged them, micl's `claude-result` lines (the two newest of `logs/fx-microclaude/`); no path argument, nothing written, no state kept; `current.log` is never read, as it would count every call twice, and segments never. Every call is counted once: an agent's `claude-result` lines from its first `usage` line on are ignored, and the `compacted` line's usage is never added. `table` (the default) prints one row per agent: calls (all of them), writes per call and hit rate (normal calls), writes per call over all calls, and state (`ok`, `check` or `ALERT`), then a second table, "writes left out, by cause": calls, tokens written and share of all writes for the first call, compaction, after compaction, idle gap and normal calls. `alerts [since 15m]` prints one line per start, repeat or end event in the window, nothing when there is none. Figures and alerts score only normal calls, the median of the last five; the cold-start causes are counted, never scored. An alert starts at the second call in a row over 5k writes per call, or over 3 times the agent's trailing 24-hour median and over 3k; it repeats each whole hour it holds and ends at the first call back under; a hit rate under 93% with no alert is a `check`. Only numbers, times and agent addresses are printed, never log text; a line that does not parse is skipped.


## `skills/fx-agents-config/SKILL.md`, the cache-writes bullet (lines 213 to 220)

- **Cache writes: the `cache-report` tool** reads the micro core's `usage` lines (the two newest dated files of `logs/fx-microharness/`) and micl's `claude-result` lines (the two newest of `logs/fx-microclaude/`), read-only, and has no config key; its thresholds are in the script (002522, 112327)
  - `cache-report` prints a row per agent: calls, writes per call, hit rate, all writes per call, state (`ok`, `check`, `ALERT`), then a "writes left out, by cause" table; `cache-report alerts` with `since 15m` prints the start, repeat and end events of that window
  - **the figures:**
    - writes per call is a call's cache writes (a micl turn's over its `num_turns`)
    - the hit rate is reads over reads, writes and plain input
    - both are the median of the last five normal calls, three at least
  - **counted, not scored:** a call with a cause of `first`, `compaction`, `after-compaction` or `idle-gap`
    - the micro core tags each `usage` line with its cause
    - for micl, the cause is a claude start, a compaction or a gap over an hour
    - it shows in the second table
  - **an alert** starts at the second call in a row where writes per call are above 5k, or above 3 times the agent's trailing 24-hour median (its last five calls left out, ten calls needed) and above 3k
  - **it repeats** each whole hour it holds, and **ends** at the first call back under
  - **a check** is a hit rate under 93% with no alert; it shows only in the table
  - **to change a threshold,** ask misk: the constants are at the top of `safe-scripts/cache-report.py`
