# ---
# description: "read-only report of each agent's cache writes per call and cache hit rate, from the `usage` lines of the micro core's log (the two newest dated files of ~/.local/state/fx-agents/logs/fx-microharness/) and, for the days before it logged them, micl's claude-result lines (the two newest dated files of logs/fx-microclaude/); files opened read-only; no path argument, nothing written, no state kept. Every call is counted, once: an agent's claude-result lines from its first `usage` line on are ignored, and the `compacted` line's usage is never added. A `usage` line carries the call's cause (first, compaction, after-compaction, idle-gap, normal); a claude-result turn gets its cause from the claude start, compaction and hour-gap marks it always used. Writes per call is cache_creation_input_tokens divided by the calls (a `usage` line is one call; a claude-result turn has num_turns), and the hit rate is cache reads over reads, writes and plain input (a `usage` line's input is the whole prompt, so plain input is input less reads and writes). The rolling figures and alerts score only the normal calls: the cold-start causes are counted, not scored. Both figures are the median of an agent's last five scored calls (three at least). An alert starts at the second call in a row where the writes per call are above 5k, or above 3 times the agent's trailing 24-hour median (its last five calls left out, ten calls needed) and above 3k; it repeats when it has held a whole number of hours, and ends at the first call back under. A rolling hit rate under 93% with no alert is a check. Commands: table (the default) prints one row per agent: calls (all of them), writes per call and hit rate (scored calls), writes per call over all calls, and state (ok, check or ALERT), then a second table, writes left out by cause: for each cause its calls, tokens written and share of all writes (the causes add up to every write); alerts prints one line per start, repeat or end event whose time falls in the last `since` (default 15m): the agent, the rule, the figure, the time and the last five calls' numbers. Only parsed numbers, times and agent addresses (a/b in lower case, digits and hyphens) are printed, never log text; a line that does not parse is skipped; segments (the conversation record) are never read"
#
# args:
#   - name:        command
#     description: "table (default) or alerts"
#
#   - name:        since
#     description: "for alerts: the window, a number of minutes or hours such as 15m or 2h (default 15m)"
#
# when:        you want each agent's cache writes per call and hit rate, or the alerts of the last few minutes (the whipcracker's crack-cache round)
# timeout:     60
# stdout:      the table, or one line per alert event (nothing when there are none)
# ---

import json
import re
import statistics
import sys

from argparse    import ArgumentParser
from dataclasses import dataclass, field, replace
from datetime    import datetime, timedelta
from pathlib     import Path


type Tokens  = float
type Address = str

STATE            = Path(".local") / "state" / "fx-agents" / "logs"
HARNESS         = "fx-microharness"
CLAUDE          = "fx-microclaude"
DATED_LOG       = re.compile(r"\d{4}-\d\d-\d\d-\d{6}[+-]\d{4}\.log")
LINE            = re.compile(r"(?P<time>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?[+-]\d\d:\d\d) \w+ pid \d+ agent (?P<agent>[a-z0-9-]+/[a-z0-9-]+) (?P<rest>.*)")
SINCE           = re.compile(r"(?P<number>\d+)(?P<unit>[mh])")
USAGE           = "sessionlog: event: usage "
RESULT          = "sessionlog: event: claude-result "
COMPACTED       = "sessionlog: event: claude-compacted"
STARTED         = "fx_microclaude: claude started"
MARKS           = {"started": "first", "compacted": "after-compaction"}
NORMAL          = "normal"
OTHER           = "other"
CAUSES          = {"first": "first call", "compaction": "compaction", "after-compaction": "after compaction", "idle-gap": "idle gap", NORMAL: "normal (scored)", OTHER: "other"}
KEEP_LOGS       = 2
HOUR            = timedelta(hours=1)
MAX_GAP         = HOUR
ROLL            = 5
MIN_ROLL        = 3
WRITES_LIMIT    = 5000
WRITES_FACTOR   = 3
WRITES_FLOOR    = 3000
BASELINE_WINDOW = timedelta(hours=24)
BASELINE_MIN    = 10
HIT_FLOOR       = 0.93
STREAK          = 2
CALM            = "back under the thresholds"


def main() -> int:
    args = _create_arg_parser().parse_args()

    if args.command == "alerts" and (window := _window(args.since)) is None:
        print(f"ERROR: since must be a number of minutes or hours such as 15m or 2h, not {args.since!r}", file=sys.stderr)
        return 1

    series = _load()

    if args.command == "alerts":
        start = datetime.now().astimezone() - window
        for alert in sorted((a for s in series.values() for a in s.alerts if a.time >= start), key=lambda a: a.time):
            print(alert.to_line())
        return 0

    print(_table(series))
    return 0


def _window(text: str) -> timedelta | None:
    if not (found := SINCE.fullmatch(text)):
        return None

    return timedelta(**{"minutes" if found["unit"] == "m" else "hours": int(found["number"])})


def _load() -> dict[Address, Series]:
    events: dict[Address, list[Event]] = {}

    for program in (HARNESS, CLAUDE):
        for path in _logs(program):
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if (parsed := _parse(line)) and (event := _event(*parsed)):
                    events.setdefault(parsed[1], []).append(event)

    return {agent: _series(agent, sorted(items, key=lambda e: e.time)) for agent, items in events.items()}


def _series(agent: Address, events: list[Event]) -> Series:
    """
    One agent's calls in time order; from its first `usage` line on, micl's lines are ignored so a call is never counted twice
    """
    cut     = next((e.time for e in events if isinstance(e, Call) and not e.micl), None)
    series  = Series(agent)
    pending = None
    seen: datetime | None = None

    for event in events:
        match event:
            case Call(micl=False):
                series.call(event)
            case _ if cut is not None and event.time >= cut:
                continue
            case Mark(kind=kind):
                pending = MARKS[kind]
            case Call():
                gap     = seen is not None and event.time - seen > MAX_GAP
                cause   = pending or ("idle-gap" if gap else NORMAL)
                pending = None
                seen    = event.time
                series.call(replace(event, cause=cause))

    return series


def _logs(program: str) -> list[Path]:
    folder = Path.home() / STATE / program
    dated  = sorted(p for p in folder.glob("*.log") if DATED_LOG.fullmatch(p.name) and p.is_file() and not p.is_symlink())

    return dated[-KEEP_LOGS:]


def _parse(line: str) -> tuple[datetime, Address, str] | None:
    """
    The time, agent address and the rest of a log line, or None when it is not one
    """
    if not (found := LINE.fullmatch(line)):
        return None

    try:
        return datetime.fromisoformat(found["time"]), found["agent"], found["rest"]
    except ValueError:
        return None


def _event(at: datetime, agent: Address, rest: str) -> Event | None:
    if rest.startswith(USAGE):
        return _usage(at, rest.removeprefix(USAGE))
    if rest.startswith(RESULT):
        return _result(at, rest.removeprefix(RESULT))
    if rest.startswith(COMPACTED):
        return Mark(at, "compacted")
    if rest.startswith(STARTED):
        return Mark(at, "started")
    return None


def _whole(*numbers: object) -> bool:
    return all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in numbers)


def _usage(at: datetime, text: str) -> Event | None:
    """
    One model call from a `usage` line, or None when a figure is missing or not a whole number; `input` is the whole prompt
    """
    try:
        data = json.loads(text)
        whole, reads, writes, cause = data["input"], data["cache_read"], data["cache_created"], data["cause"]
    except (ValueError, KeyError, TypeError):
        return None

    if not _whole(whole, reads, writes) or whole + reads + writes == 0:
        return None

    return Call(at, cause if isinstance(cause, str) and cause in CAUSES and cause != OTHER else OTHER, 1, writes, reads, max(0, whole - reads - writes), micl=False)


def _result(at: datetime, text: str) -> Event | None:
    """
    One turn from a claude-result line, or None when a field is missing or not a whole number
    """
    try:
        data  = json.loads(text)
        usage = data["usage"]
        calls, writes, reads, plain = (data["num_turns"], usage["cache_creation_input_tokens"], usage["cache_read_input_tokens"], usage["input_tokens"])
    except (ValueError, KeyError, TypeError):
        return None

    if not _whole(calls, writes, reads, plain) or calls < 1 or reads + writes + plain == 0:
        return None

    return Call(at, NORMAL, calls, writes, reads, plain, micl=True)


@dataclass(frozen=True)
class Call:
    """
    One model call (a `usage` line), or one micl turn of several calls
    """
    time:   datetime
    cause:  str
    calls:  int
    writes: Tokens
    reads:  Tokens
    plain:  Tokens
    micl:   bool = False


@dataclass(frozen=True)
class Mark:
    """
    A claude start or a compaction in micl's log: the next micl turn is a cold one
    """
    time: datetime
    kind: str


type Event = Call | Mark


@dataclass(frozen=True)
class Turn:
    time:   datetime
    writes: Tokens
    hit:    float


@dataclass(frozen=True)
class Alert:
    time:   datetime
    agent:  Address
    kind:   str
    rule:   str
    writes: Tokens
    last:   tuple[Tokens, ...]

    def to_line(self) -> str:
        return f"ALERT {self.kind} {self.time:%Y-%m-%dT%H:%M%z} {self.agent} writes per call {_k(self.writes)} ({self.rule}); last five calls: {' '.join(_k(n) for n in self.last)}"


@dataclass
class Series:
    agent:  Address
    turns:  list[Turn]  = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)
    causes: dict[str, tuple[int, Tokens]] = field(default_factory=dict)
    streak: int  = 0
    since:  datetime | None = None
    hours:  int  = 0

    def call(self, one: Call) -> None:
        calls, writes = self.causes.get(one.cause, (0, 0))
        self.causes[one.cause] = (calls + one.calls, writes + one.writes)

        if one.cause == NORMAL:
            self.turns.append(Turn(one.time, one.writes / one.calls, one.reads / (one.reads + one.writes + one.plain)))
            self._judge()

    def calls(self) -> int:
        return sum(calls for calls, _ in self.causes.values())

    def writes(self) -> Tokens:
        return sum(writes for _, writes in self.causes.values())

    def rolling(self) -> tuple[Tokens, float] | None:
        recent = self.turns[-ROLL:]

        return (statistics.median(t.writes for t in recent), statistics.median(t.hit for t in recent)) if len(recent) >= MIN_ROLL else None

    def state(self) -> str:
        if self.since is not None:
            return "ALERT"

        return "check" if (rolling := self.rolling()) and rolling[1] < HIT_FLOOR else "ok"

    def _judge(self) -> None:
        at   = self.turns[-1].time
        rule = self._rule()

        if rule is None:
            self.streak = 0
            if self.since is not None:
                self.since = None
                self._alert(at, "end", CALM)
            return

        self.streak += 1

        if self.since is None and self.streak >= STREAK:
            self.since, self.hours = at, 0
            self._alert(at, "start", rule)
        elif self.since is not None:
            while self.hours < int((at - self.since) / HOUR):
                self.hours += 1
                self._alert(self.since + self.hours * HOUR, "repeat", rule)

    def _rule(self) -> str | None:
        if (rolling := self.rolling()) is None:
            return None

        writes = rolling[0]

        if writes > WRITES_LIMIT:
            return f"above {_k(WRITES_LIMIT)}"

        if (base := self._baseline()) is not None and writes > WRITES_FACTOR * base and writes > WRITES_FLOOR:
            return f"above {WRITES_FACTOR} times its 24-hour median of {_k(base)}"

        return None

    def _baseline(self) -> Tokens | None:
        now   = self.turns[-1].time
        older = [t.writes for t in self.turns[:-ROLL] if now - t.time <= BASELINE_WINDOW]

        return statistics.median(older) if len(older) >= BASELINE_MIN else None

    def _alert(self, at: datetime, kind: str, rule: str) -> None:
        writes = statistics.median(t.writes for t in self.turns[-ROLL:])
        self.alerts.append(Alert(at, self.agent, kind, rule, writes, tuple(t.writes for t in self.turns[-ROLL:])))


def _k(tokens: Tokens) -> str:
    return f"{tokens / 1000:.1f}k"


def _table(series: dict[Address, Series]) -> str:
    rows = [("agent", "calls", "writes per call", "hit rate", "all writes per call", "state")]
    order = {"ALERT": 0, "check": 1, "ok": 2}

    for one in sorted(series.values(), key=lambda s: (order[s.state()], s.agent)):
        rolling = one.rolling()
        rows.append((one.agent, str(one.calls()), _k(rolling[0]) if rolling else "-", f"{rolling[1]:.1%}" if rolling else "-", _k(one.writes() / one.calls()) if one.calls() else "-", one.state()))

    return "\n\n".join((_grid(rows), _grid(_left_out(series))))


def _left_out(series: dict[Address, Series]) -> list[tuple[str, ...]]:
    """
    Calls, tokens written and share of all writes for each cause, over every agent
    """
    totals = {cause: (sum(s.causes.get(cause, (0, 0))[0] for s in series.values()), sum(s.causes.get(cause, (0, 0))[1] for s in series.values())) for cause in CAUSES}
    every  = sum(writes for _, writes in totals.values())
    rows   = [("writes left out, by cause", "calls", "tokens written", "share of writes")]

    for cause, (calls, writes) in totals.items():
        if cause != OTHER or calls:
            rows.append((CAUSES[cause], str(calls), _k(writes), f"{writes / every:.1%}" if every else "-"))

    return rows


def _grid(rows: list[tuple[str, ...]]) -> str:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]

    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows)


def _create_arg_parser() -> ArgumentParser:
    ap = ArgumentParser(description="Each agent's cache writes per call and hit rate, from the micro core's and micl's logs; read-only")
    ap.add_argument("--command", default="table", choices=("table", "alerts"))
    ap.add_argument("--since",   default="15m",   help="for alerts: the window, such as 15m or 2h; default 15m")
    return ap


if __name__ == "__main__":
    raise SystemExit(main())
