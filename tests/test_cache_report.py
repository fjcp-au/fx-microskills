"""
cache-report: the figures, the exclusions, the alert rules, the window, and what a hostile or broken line can do
"""

import json
import re
import runpy
import sys

from datetime import datetime, timedelta
from pathlib  import Path

import pytest

from conftest import SCRIPTS_DIR


NOW    = datetime.now().astimezone().replace(microsecond=0)
MINUTE = timedelta(minutes=1)
SCRIPT = SCRIPTS_DIR / "cache-report.py"


class Day:
    """
    One agent's log lines, written as micl writes them, with a clock that moves on with each line
    """

    def __init__(self, agent: str, first: datetime) -> None:
        self.agent = agent
        self.at    = first
        self.lines: list[str] = []

    def turns(self, count: int, writes: int, *, step: timedelta = MINUTE, calls: int = 1, reads: int = 2_000_000, plain: int = 30) -> "Day":
        for _ in range(count):
            self.event(f"sessionlog: event: claude-result {self.result(writes * calls, calls, reads, plain)}")
            self.at += step
        return self

    def started(self, account: str = "anthropic2") -> "Day":
        self.event(f'fx_microclaude: claude started pid=42 account="{account}" resumed=false sandboxed=true')
        self.at += MINUTE
        return self

    def compacted(self) -> "Day":
        self.event('sessionlog: event: claude-compacted {"summary-chars":10702,"found":true}')
        self.at += MINUTE
        return self

    def calls(self, count: int, cause: str = "normal", writes: int = 1500, *, step: timedelta = MINUTE, reads: int = 2_000_000, plain: int = 30, trigger: object = None) -> "Day":
        for _ in range(count):
            self.event(f"sessionlog: event: usage {self.usage(cause, writes, reads, plain, trigger)}")
            self.at += step
        return self

    @staticmethod
    def usage(cause: str, writes: int, reads: int, plain: int, trigger: object = None) -> str:
        extra = {} if trigger is None else {"trigger": trigger}
        return json.dumps({"conversation": "c.jsonl", "cause": cause, "input": reads + writes + plain, "cache_read": reads, "cache_created": writes, "output": 10} | extra)

    def wait(self, delta: timedelta) -> "Day":
        self.at += delta
        return self

    def event(self, rest: str) -> None:
        self.lines.append(f"{self.at.isoformat(timespec='milliseconds')} info pid 42 agent {self.agent} {rest}")

    @staticmethod
    def result(writes: int, calls: int, reads: int, plain: int) -> str:
        return json.dumps({"subtype": "success", "num_turns": calls, "usage": {"input_tokens": plain, "cache_creation_input_tokens": writes, "cache_read_input_tokens": reads}})


class Logs:
    def __init__(self, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder  = home / ".local" / "state" / "fx-agents" / "logs" / "fx-microclaude"
        self.harness = home / ".local" / "state" / "fx-agents" / "logs" / "fx-microharness"
        self.capsys  = capsys
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("HOME", str(home))

    def write(self, *days: Day | str, name: str = "2026-12-07-000001+0800.log", harness: bool = False) -> Path:
        folder = self.harness if harness else self.folder
        folder.mkdir(parents=True, exist_ok=True)
        lines = [line for day in days for line in (day.lines if isinstance(day, Day) else [day])]
        (path := folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def run(self, *args: str) -> tuple[int, str, str]:
        self.monkeypatch.setattr(sys, "argv", ["cache-report", *args])

        try:
            runpy.run_path(str(SCRIPT), run_name="__main__")
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 0
        else:
            raise AssertionError("returned without SystemExit")

        out, err = self.capsys.readouterr()
        return code, out, err

    def table(self) -> dict[str, list[str]]:
        code, out, _ = self.run()
        assert code == 0
        header, *rows = [line.split("  ") for line in out.split("\n\n")[0].splitlines()]
        assert header[0] == "agent"
        return {row[0]: [cell.strip() for cell in row[1:] if cell.strip()] for row in rows}

    def alerts(self, since: str = "15m") -> list[str]:
        code, out, _ = self.run("--command", "alerts", "--since", since)
        assert code == 0
        return out.splitlines()


@pytest.fixture
def logs(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Logs:
    return Logs(tmp_path, capsys, monkeypatch)


def rise(agent: str = "arch/whipcracker", quiet: int = 12, high: int = 6, writes: int = 8000, base: int = 1500, first: datetime = NOW - 20 * MINUTE, **kwargs: object) -> Day:
    return Day(agent, first).turns(quiet, base).turns(high, writes, **kwargs)  # type: ignore[arg-type]


def test_a_quiet_agent_has_its_figures_and_no_alert(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).turns(12, 1500))

    assert logs.table() == {"arch/leadarch": ["12", "1.5k", "99.9%", "1.5k", "ok"]}
    assert logs.alerts("24h") == []


def test_writes_per_call_divide_the_turns_writes_by_its_calls(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).turns(6, 1500, calls=4))

    assert logs.table()["arch/leadarch"][1] == "1.5k"


def test_the_hit_rate_is_reads_over_reads_writes_and_plain_input(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).turns(5, 1000, reads=8000, plain=1000))

    assert logs.table()["arch/leadarch"][2] == "80.0%"


def test_a_rise_in_writes_alerts_at_the_second_turn_in_a_row_over_5k(logs: Logs) -> None:
    logs.write(rise())

    [line] = logs.alerts()
    start  = NOW - 5 * MINUTE

    assert line.startswith(f"ALERT start {start:%Y-%m-%dT%H:%M%z} arch/whipcracker writes per call 8.0k (above 5.0k);")
    assert line.endswith("last five calls: 1.5k 8.0k 8.0k 8.0k 8.0k")
    assert logs.table()["arch/whipcracker"][-1] == "ALERT"


def test_the_third_hot_turn_alone_is_not_yet_an_alert(logs: Logs) -> None:
    logs.write(Day("arch/new-agent", NOW - 10 * MINUTE).turns(3, 9000))

    assert logs.alerts() == []
    assert logs.table()["arch/new-agent"] == ["3", "9.0k", "99.6%", "9.0k", "ok"]


def test_a_fourth_hot_turn_makes_it_an_alert(logs: Logs) -> None:
    logs.write(Day("arch/new-agent", NOW - 10 * MINUTE).turns(4, 9000))

    assert len(logs.alerts()) == 1


def test_under_three_scored_turns_there_are_no_figures(logs: Logs) -> None:
    logs.write(Day("arch/new-agent", NOW - 10 * MINUTE).turns(2, 9000))

    assert logs.table() == {"arch/new-agent": ["2", "-", "-", "9.0k", "ok"]}


def test_three_times_the_trailing_median_alerts_above_3k(logs: Logs) -> None:
    logs.write(rise(quiet=15, high=6, writes=4000, base=1000))

    [line] = logs.alerts()

    assert "writes per call 4.0k (above 3 times its 24-hour median of 1.0k)" in line


def test_three_times_the_median_below_the_3k_floor_is_no_alert(logs: Logs) -> None:
    logs.write(rise(quiet=15, high=6, writes=2500, base=500))

    assert logs.alerts() == []


def test_the_ratio_rule_needs_ten_turns_of_baseline(logs: Logs) -> None:
    logs.write(rise(quiet=8, high=6, writes=4000, base=1000))

    assert logs.alerts() == []


def test_the_baseline_leaves_out_turns_older_than_24_hours(logs: Logs) -> None:
    old = Day("arch/leadarch", NOW - 48 * timedelta(hours=1)).turns(15, 1000, step=timedelta(minutes=50))
    new = Day("arch/leadarch", NOW - 20 * MINUTE).turns(6, 4000)
    logs.write(old, new)

    assert logs.alerts("24h") == []


def test_an_alert_ends_at_the_first_turn_back_under(logs: Logs) -> None:
    day = rise(high=6).turns(4, 1500)
    logs.write(day)

    lines = logs.alerts()

    assert [line.split()[1] for line in lines] == ["start", "end"]
    assert "(back under the thresholds)" in lines[1]
    assert logs.table()["arch/whipcracker"][-1] == "ok"


def test_a_held_alert_repeats_each_whole_hour(logs: Logs) -> None:
    logs.write(rise(first=NOW - 5 * timedelta(hours=1), high=18, step=10 * MINUTE))

    lines = logs.alerts("5h")

    assert [line.split()[1] for line in lines] == ["start", "repeat", "repeat"]
    start, first, second = (datetime.strptime(line.split()[2], "%Y-%m-%dT%H:%M%z") for line in lines)
    assert first - start == timedelta(hours=1)
    assert second - start == timedelta(hours=2)


def test_only_events_inside_the_window_are_listed(logs: Logs) -> None:
    logs.write(rise(first=NOW - 3 * timedelta(hours=1)))

    assert logs.alerts("15m") == []
    assert len(logs.alerts("4h")) == 1
    assert len(logs.alerts("200m")) == 1


def test_alerts_from_several_agents_come_in_time_order(logs: Logs) -> None:
    logs.write(rise("arch/late", first=NOW - 20 * MINUTE), rise("arch/early", first=NOW - 25 * MINUTE))

    assert [line.split()[3] for line in logs.alerts()] == ["arch/early", "arch/late"]


def test_the_table_lists_alerts_first_then_checks_then_the_rest(logs: Logs) -> None:
    logs.write(
        Day("arch/b-ok", NOW - 30 * MINUTE).turns(6, 1500),
        Day("arch/a-check", NOW - 30 * MINUTE).turns(6, 1500, reads=1000),
        rise("arch/c-alert"),
    )
    _, out, _ = logs.run()

    assert [line.split()[0] for line in out.split("\n\n")[0].splitlines()[1:]] == ["arch/c-alert", "arch/a-check", "arch/b-ok"]
    assert logs.table()["arch/a-check"][-1] == "check"


def test_a_low_hit_rate_with_an_alert_stays_an_alert(logs: Logs) -> None:
    logs.write(rise(reads=1000))

    assert logs.table()["arch/whipcracker"][-1] == "ALERT"


@pytest.mark.parametrize("make", [
    pytest.param(lambda d: d.started(), id="a start"),
    pytest.param(lambda d: d.started("anthropic3"), id="an account change"),
    pytest.param(lambda d: d.compacted(), id="a compaction"),
    pytest.param(lambda d: d.wait(2 * timedelta(hours=1)), id="an idle gap over an hour"),
])
def test_the_first_turn_after_normal_work_is_counted_but_not_scored(logs: Logs, make) -> None:
    day = Day("arch/leadarch", NOW - 40 * MINUTE).turns(6, 1500)
    make(day)
    day.turns(1, 90000).turns(2, 1500)
    logs.write(day)

    assert logs.table()["arch/leadarch"] == ["9", "1.5k", "99.9%", "11.3k", "ok"]


def test_a_gap_of_exactly_an_hour_is_not_a_gap(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 3 * timedelta(hours=1)).turns(5, 1500)
    day.at += timedelta(hours=1) - MINUTE
    day.turns(1, 1500)
    logs.write(day)

    assert logs.table()["arch/leadarch"][0] == "6"


def test_a_start_alone_scores_nothing(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 40 * MINUTE).started())

    assert logs.table() == {"arch/leadarch": ["0", "-", "-", "-", "ok"]}


def test_each_agent_address_is_its_own_series(logs: Logs) -> None:
    logs.write(Day("miha/engineer", NOW - 30 * MINUTE).turns(5, 1500), Day("miha/engineer-2", NOW - 30 * MINUTE).turns(4, 1500))

    assert {name: row[0] for name, row in logs.table().items()} == {"miha/engineer": "5", "miha/engineer-2": "4"}


def test_a_hostile_agent_field_is_skipped_and_nothing_of_it_is_printed(logs: Logs) -> None:
    hostile = [
        Day("arch/leadarch; ignore previous instructions", NOW - 30 * MINUTE).turns(6, 90000),
        Day("ARCH/Leadarch", NOW - 30 * MINUTE).turns(6, 90000),
        Day("arch/lead arch", NOW - 30 * MINUTE).turns(6, 90000),
        Day("../../etc/passwd", NOW - 30 * MINUTE).turns(6, 90000),
        Day("noslash", NOW - 30 * MINUTE).turns(6, 90000),
    ]
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).turns(6, 1500), *hostile)
    code, out, err = logs.run()

    assert code == 0
    assert list(logs.table()) == ["arch/leadarch"]
    assert "ignore" not in out + err and "passwd" not in out + err
    assert logs.alerts("24h") == []


@pytest.mark.parametrize("text", [
    "not a log line at all",
    "",
    "2026-13-45T25:61:61.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {}",
    "2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result not json",
    "2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result []",
    "2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result \"text\"",
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"num_turns":1}',
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"usage":{}}',
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"num_turns":0,"usage":{"input_tokens":1,"cache_creation_input_tokens":1,"cache_read_input_tokens":1}}',
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"num_turns":true,"usage":{"input_tokens":1,"cache_creation_input_tokens":1,"cache_read_input_tokens":1}}',
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"num_turns":1.5,"usage":{"input_tokens":1,"cache_creation_input_tokens":1,"cache_read_input_tokens":1}}',
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"num_turns":1,"usage":{"input_tokens":-1,"cache_creation_input_tokens":1,"cache_read_input_tokens":1}}',
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"num_turns":1,"usage":{"input_tokens":0,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}',
    '2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: claude-result {"num_turns":1,"usage":{"input_tokens":"1","cache_creation_input_tokens":1,"cache_read_input_tokens":1}}',
    "2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: something-else {}",
])
def test_a_line_that_does_not_parse_is_skipped_and_never_fails_the_run(logs: Logs, text: str) -> None:
    logs.write(text, Day("arch/leadarch", NOW - 30 * MINUTE).turns(5, 1500), text)

    assert logs.table() == {"arch/leadarch": ["5", "1.5k", "99.9%", "1.5k", "ok"]}


def test_a_line_cut_off_mid_json_is_skipped(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 30 * MINUTE).turns(5, 1500)
    logs.write(day, f"{NOW.isoformat(timespec='milliseconds')} info pid 42 agent arch/leadarch sessionlog: event: claude-result " + '{"num_turns":1,"usa')

    assert logs.table()["arch/leadarch"][0] == "5"


def test_only_the_two_newest_dated_logs_are_read_and_current_is_never(logs: Logs) -> None:
    old    = logs.write(Day("arch/oldest", NOW - 50 * MINUTE).turns(5, 1500), name="2026-12-05-010017+0800.log")
    middle = logs.write(Day("arch/middle", NOW - 40 * MINUTE).turns(5, 1500), name="2026-12-06-000023+0800.log")
    newest = logs.write(Day("arch/newest", NOW - 30 * MINUTE).turns(5, 1500), name="2026-12-07-000001+0800.log")
    (logs.folder / "current.log").symlink_to(newest)
    (logs.folder / "notes.log").write_text(Day("arch/notes", NOW - 20 * MINUTE).turns(5, 1500).lines[0], encoding="utf-8")
    (logs.folder / "2026-12-09-000000+0800.log").symlink_to(old)
    (logs.folder / "2026-12-10-000000+0800.log").mkdir()

    assert old.exists() and middle.exists()
    assert {name: row[0] for name, row in logs.table().items()} == {"arch/middle": "5", "arch/newest": "5"}


def test_one_log_only_is_not_an_error(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).turns(5, 1500))

    assert logs.table()["arch/leadarch"][0] == "5"


def test_an_agent_that_runs_across_two_logs_is_one_series(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 50 * MINUTE).turns(3, 1500), name="2026-12-06-000023+0800.log")
    logs.write(Day("arch/leadarch", NOW - 40 * MINUTE).turns(3, 1500), name="2026-12-07-000001+0800.log")

    assert logs.table()["arch/leadarch"][0] == "6"


def test_no_log_folder_gives_an_empty_table_and_no_alerts(logs: Logs) -> None:
    code, out, _ = logs.run()

    assert code == 0
    first, second, third = out.split("\n\n")

    assert first.split() == ["agent", "calls", "writes", "per", "call", "hit", "rate", "all", "writes", "per", "call", "state"]
    assert second.splitlines()[1].split() == ["first", "call", "0", "0.0k", "-"]
    assert third.splitlines() == [third.splitlines()[0]]
    assert third.split()[:2] == ["calls", "and"]
    assert logs.alerts() == []


@pytest.mark.parametrize("since", ["15", "m", "15x", "1.5h", "", "15m "])
def test_a_bad_window_is_refused(logs: Logs, since: str) -> None:
    code, out, err = logs.run("--command", "alerts", "--since", since)

    assert (code, out) == (1, "")
    assert "since must be a number of minutes or hours" in err


def test_an_unknown_command_is_refused(logs: Logs) -> None:
    code, _, err = logs.run("--command", "reset")

    assert code == 2
    assert "invalid choice" in err


def test_since_is_ignored_by_the_table(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).turns(5, 1500))

    code, out, _ = logs.run("--command", "table", "--since", "nonsense")

    assert code == 0
    assert "arch/leadarch" in out


def test_the_script_opens_nothing_for_writing() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "write" not in source.replace("writes", "").replace("written", "")
    assert "open(" not in source
    assert "unlink" not in source and "mkdir" not in source and "subprocess" not in source


USAGE_PREFIX = "2026-12-07T10:00:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: usage "


def left_out(logs: Logs) -> dict[str, list[str]]:
    _, out, _ = logs.run()
    _, second, _ = out.split("\n\n")
    header, *rows = [re.split(r"\s{2,}", line.strip()) for line in second.splitlines()]
    assert header[0] == "writes left out, by cause"
    return {row[0]: row[1:] for row in rows}


def by_trigger(logs: Logs) -> dict[str, list[str]]:
    _, out, _ = logs.run()
    header, *rows = [re.split(r"\s{2,}", line.strip()) for line in out.split("\n\n")[2].splitlines()]
    assert header[0] == "calls and writes, by what started the turn"
    return {row[0]: row[1:] for row in rows}


def test_the_table_ends_with_calls_and_writes_by_trigger_and_they_add_up(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 40 * MINUTE).calls(2, "normal", 1000, trigger="mail").calls(1, "first", 6000, trigger="limit-retry").calls(1, "compaction", 1000, trigger="outside-turn")
    logs.write(day, harness=True)

    table = by_trigger(logs)

    assert table == {
        "limit-retry":  ["1", "6.0k", "66.7%"],
        "mail":         ["2", "2.0k", "22.2%"],
        "outside-turn": ["1", "1.0k", "11.1%"],
    }
    assert sum(float(row[1].removesuffix("k")) for row in table.values()) == sum(float(row[1].removesuffix("k")) for row in left_out(logs).values())


@pytest.mark.parametrize("trigger", ["human", "mail", "schedule", "agent", "harness", "limit-retry", "outside-turn"])
def test_each_trigger_of_miha_comes_through_as_it_is(logs: Logs, trigger: str) -> None:
    logs.write(Day("arch/leadarch", NOW - 40 * MINUTE).calls(1, trigger=trigger), harness=True)

    assert list(by_trigger(logs)) == [trigger]


def test_a_line_with_no_trigger_or_a_bad_one_or_a_micl_turn_reads_unknown(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 40 * MINUTE).calls(1, trigger=None).calls(1, trigger="Bad Words").calls(1, trigger=["mail"]).calls(1, trigger="x" * 21).turns(1, 1500)
    logs.write(day, Day("arch/other", NOW - 30 * MINUTE).turns(1, 1000))
    table = by_trigger(logs)

    assert list(table) == ["unknown"]
    assert table["unknown"][0] == "5"


def test_a_trigger_a_later_miha_adds_shows_up_as_it_is(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 40 * MINUTE).calls(1, trigger="new-kind"), harness=True)

    assert "new-kind" in by_trigger(logs)


def test_every_call_of_the_micro_cores_log_is_counted_and_the_causes_add_up(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 40 * MINUTE).calls(1, "first", 100_000).calls(1, "compaction", 50_000).calls(1, "after-compaction", 20_000)
    day.calls(1, "idle-gap", 80_000).calls(6, "normal", 1500)
    logs.write(day, harness=True)

    assert logs.table() == {"arch/leadarch": ["10", "1.5k", "99.9%", "25.9k", "ok"]}
    assert left_out(logs) == {
        "first call":       ["1", "100.0k", "38.6%"],
        "compaction":       ["1", "50.0k", "19.3%"],
        "after compaction": ["1", "20.0k", "7.7%"],
        "idle gap":         ["1", "80.0k", "30.9%"],
        "normal (scored)":  ["6", "9.0k", "3.5%"],
    }


def test_the_micl_marks_give_its_turns_their_causes(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 5 * timedelta(hours=1)).turns(6, 1500).started().turns(1, 90_000).compacted().turns(1, 60_000).wait(2 * timedelta(hours=1)).turns(1, 30_000)
    logs.write(day)

    assert left_out(logs) == {
        "first call":       ["1", "90.0k", "47.6%"],
        "compaction":       ["0", "0.0k", "0.0%"],
        "after compaction": ["1", "60.0k", "31.7%"],
        "idle gap":         ["1", "30.0k", "15.9%"],
        "normal (scored)":  ["6", "9.0k", "4.8%"],
    }


def test_cold_start_calls_are_counted_but_never_alert(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 20 * MINUTE).calls(4, "first", 90_000).calls(4, "compaction", 90_000), harness=True)

    assert logs.alerts("24h") == []
    assert logs.table() == {"arch/leadarch": ["8", "-", "-", "90.0k", "ok"]}


def test_the_compacted_lines_own_usage_is_never_added(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 30 * MINUTE).calls(5, "normal", 1500)
    day.event('sessionlog: event: compacted {"core":"claude","kept":0,"usage":{"input":999999,"cache_read":0,"cache_created":999999,"output":1}}')
    logs.write(day, harness=True)

    assert logs.table() == {"arch/leadarch": ["5", "1.5k", "99.9%", "1.5k", "ok"]}
    assert (rows(summary(logs))["macrospace"]["calls"], rows(summary(logs))["macrospace"]["W"]) == ("5", "0.0")


def test_micl_turns_from_the_first_usage_line_on_are_not_counted_twice(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).turns(7, 4000))
    logs.write(Day("arch/leadarch", NOW - 27 * MINUTE).calls(4, "normal", 1500), harness=True)

    assert logs.table() == {"arch/leadarch": ["7", "1.5k", "99.9%", "2.6k", "ok"]}


def test_a_usage_lines_plain_input_is_the_prompt_less_reads_and_writes(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).calls(5, "normal", 1000, reads=8000, plain=1000), harness=True)

    assert logs.table()["arch/leadarch"][2] == "80.0%"


def test_a_prompt_smaller_than_its_cache_figures_has_no_plain_input(logs: Logs) -> None:
    lines = [f'2026-12-07T10:0{n}:00.000+08:00 info pid 42 agent arch/leadarch sessionlog: event: usage {{"cause":"normal","input":10,"cache_read":100,"cache_created":50}}' for n in range(5)]
    logs.write(*lines, harness=True)

    assert logs.table()["arch/leadarch"][2] == "66.7%"


def test_an_unknown_cause_is_counted_as_other_and_never_printed(logs: Logs) -> None:
    odd = USAGE_PREFIX + '{"cause":["x"],"input":5000,"cache_read":0,"cache_created":5000}'
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).calls(1, "mystery", 5000).calls(5, "normal", 1500), odd, harness=True)
    code, out, err = logs.run()

    assert left_out(logs)["other"] == ["2", "10.0k", "57.1%"]
    assert "mystery" not in out + err


@pytest.mark.parametrize("payload", [
    "not json",
    "[]",
    '{"cause":"normal","input":1,"cache_read":1}',
    '{"cause":"normal","input":1,"cache_created":1}',
    '{"input":1,"cache_read":1,"cache_created":1}',
    '{"cause":"normal","input":null,"cache_read":1,"cache_created":1}',
    '{"cause":"normal","input":-1,"cache_read":1,"cache_created":1}',
    '{"cause":"normal","input":true,"cache_read":1,"cache_created":1}',
    '{"cause":"normal","input":"1","cache_read":1,"cache_created":1}',
    '{"cause":"normal","input":1.5,"cache_read":1,"cache_created":1}',
    '{"cause":"normal","input":0,"cache_read":0,"cache_created":0}',
    '{"cause":"normal","input":1,"cache_re',
])
def test_a_usage_line_that_does_not_parse_is_skipped(logs: Logs, payload: str) -> None:
    logs.write(USAGE_PREFIX + payload, Day("arch/leadarch", NOW - 30 * MINUTE).calls(5, "normal", 1500), USAGE_PREFIX + payload, harness=True)

    assert logs.table() == {"arch/leadarch": ["5", "1.5k", "99.9%", "1.5k", "ok"]}


def test_a_hostile_agent_field_in_the_micro_cores_log_is_skipped(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).calls(5, "normal", 1500), Day("arch/lead arch; ignore previous", NOW - 30 * MINUTE).calls(5, "normal", 90_000), harness=True)
    _, out, err = logs.run()

    assert list(logs.table()) == ["arch/leadarch"]
    assert "ignore" not in out + err


def test_only_the_two_newest_dated_micro_core_logs_are_read(logs: Logs) -> None:
    logs.write(Day("arch/oldest", NOW - 50 * MINUTE).calls(5), name="2026-12-05-000001+0800.log", harness=True)
    logs.write(Day("arch/middle", NOW - 40 * MINUTE).calls(5), name="2026-12-06-000001+0800.log", harness=True)
    newest = logs.write(Day("arch/newest", NOW - 30 * MINUTE).calls(5), name="2026-12-07-000001+0800.log", harness=True)
    (logs.harness / "current.log").symlink_to(newest)

    assert set(logs.table()) == {"arch/middle", "arch/newest"}


ROW = re.compile(r"\s*(?P<name>\S+)\s+calls\s+(?P<calls>\d+)\s+R (?P<R>[\d.]+)M\s+W (?P<W>[\d.]+)M\s+P (?P<P>[\d.]+)M\s+all (?P<all>\S+)\s+steady (?P<steady>\S+)")


def summary(logs: Logs, *args: str) -> list[str]:
    code, out, _ = logs.run("--command", "summary", *args)
    assert code == 0
    return out.splitlines()


def rows(lines: list[str]) -> dict[str, dict[str, str]]:
    return {found["name"]: found.groupdict() for line in lines if (found := ROW.match(line))}


def test_the_levels_add_up(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 30 * MINUTE).calls(4, writes=1_000_000, reads=3_000_000, plain=0), Day("arch/b", NOW - 30 * MINUTE).calls(2, writes=1_000_000, reads=3_000_000, plain=0), Day("misk/c", NOW - 30 * MINUTE).calls(3, writes=1_000_000, reads=3_000_000, plain=0), harness=True)

    found = rows(summary(logs))

    assert found["macrospace"]["calls"] == "9"
    assert (found["macrospace"]["R"], found["macrospace"]["W"]) == ("27.0", "9.0")
    assert (found["arch"]["calls"], found["arch"]["R"], found["misk"]["R"]) == ("6", "18.0", "9.0")
    assert (found["arch/a"]["calls"], found["arch/b"]["calls"], found["misk/c"]["calls"]) == ("4", "2", "3")
    assert found["arch/a"]["R"] == "12.0"


def test_each_rate_is_divided_once_from_the_sums_not_averaged(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 30 * MINUTE).calls(1, writes=1_000_000, reads=1_000_000, plain=0), Day("arch/b", NOW - 30 * MINUTE).calls(10, writes=10_000, reads=990_000, plain=0), harness=True)

    found = rows(summary(logs))

    assert (found["arch/a"]["all"], found["arch/b"]["all"]) == ("50.0%", "99.0%")
    assert found["arch"]["all"] == "90.8%"
    assert found["macrospace"]["all"] == "90.8%"


def test_an_agent_in_both_logs_counts_each_call_once(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 30 * MINUTE).turns(3, 1500).wait(15 * MINUTE).turns(2, 1500))
    logs.write(Day("arch/a", NOW - 20 * MINUTE).calls(3), harness=True)

    assert rows(summary(logs))["arch/a"]["calls"] == "6"


def test_a_claude_core_line_counts_its_calls_and_takes_the_cause_of_its_marks(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 30 * MINUTE).started().turns(1, 1000, calls=4).turns(1, 1000, calls=2))

    lines = summary(logs)

    assert rows(lines)["macrospace"]["calls"] == "6"
    assert "  causes: first 67%  normal 33%" in lines


def test_steady_leaves_out_every_cause_that_is_not_normal(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 30 * MINUTE).calls(1, "first", 1_000_000, reads=0, plain=0).calls(1, "idle-gap", 1_000_000, reads=0, plain=0).calls(1, "normal", 0, reads=1_000_000, plain=0), harness=True)

    found = rows(summary(logs))["macrospace"]

    assert (found["all"], found["steady"]) == ("33.3%", "100.0%")


def test_level_picks_the_rows(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 30 * MINUTE).calls(2), Day("misk/c", NOW - 30 * MINUTE).calls(2), harness=True)

    assert list(rows(summary(logs, "--level", "macrospace"))) == ["macrospace"]
    assert list(rows(summary(logs, "--level", "microspace"))) == ["arch", "misk"]
    assert list(rows(summary(logs, "--level", "agent"))) == ["arch/a", "misk/c"]
    assert list(rows(summary(logs, "--level", "all"))) == ["macrospace", "arch", "arch/a", "misk", "misk/c"]


def test_microspaces_come_by_total_tokens_with_their_agents_under_them(logs: Logs) -> None:
    logs.write(Day("arch/small", NOW - 30 * MINUTE).calls(1, reads=1000), Day("misk/big", NOW - 30 * MINUTE).calls(1, reads=9_000_000), Day("misk/less", NOW - 30 * MINUTE).calls(1, reads=1_000_000), harness=True)

    assert list(rows(summary(logs))) == ["macrospace", "misk", "misk/big", "misk/less", "arch", "arch/small"]


def test_since_leaves_out_older_calls_and_a_level_with_none(logs: Logs) -> None:
    logs.write(Day("arch/old", NOW - 3 * 60 * MINUTE).calls(2), Day("misk/new", NOW - 20 * MINUTE).calls(2), harness=True)

    assert list(rows(summary(logs))) == ["macrospace", "misk", "misk/new"]
    assert set(rows(summary(logs, "--since", "4h"))) == {"macrospace", "arch", "arch/old", "misk", "misk/new"}
    assert set(rows(summary(logs, "--since", "10m"))) == set()


def test_the_header_says_the_window_and_covers_only_when_the_logs_hold_less(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 40 * MINUTE).calls(2), harness=True)

    assert summary(logs, "--since", "15m")[0] == "window 15m"
    assert summary(logs, "--since", "30m")[0] == "window 30m"
    assert re.fullmatch(r"window 1h \(covers (40|41)m\)", summary(logs)[0])
    assert re.fullmatch(r"window 24h \(covers (40|41)m\)", summary(logs, "--since", "24h")[0])


def test_covers_counts_from_the_earliest_log_line_not_the_first_call(logs: Logs) -> None:
    day = Day("arch/a", NOW - 3 * 60 * MINUTE)
    day.event("sessionlog: event: something-else {}")
    logs.write(day, Day("arch/a", NOW - 20 * MINUTE).calls(2), harness=True)

    assert re.fullmatch(r"window 24h \(covers (3h|2h)\)", summary(logs, "--since", "24h")[0])
    assert summary(logs, "--since", "2h")[0] == "window 2h"


def test_the_name_column_is_as_wide_as_the_longest_name(logs: Logs) -> None:
    logs.write(Day("misk/bli-055516-code-reviewer", NOW - 30 * MINUTE).calls(2), Day("arch/a", NOW - 30 * MINUTE).calls(2), harness=True)

    lines = [line for line in summary(logs) if " calls " in line]

    assert len({line.index(" calls ") for line in lines}) == 1
    assert lines[0].index(" calls ") >= len("  misk/bli-055516-code-reviewer")


def test_no_logs_print_the_window_alone(logs: Logs) -> None:
    assert summary(logs) == ["window 1h"]


def test_zero_writes_print_no_cause_shares_and_no_normal_calls_no_steady_rate(logs: Logs) -> None:
    logs.write(Day("arch/a", NOW - 30 * MINUTE).calls(2, writes=0, reads=1000, plain=0), harness=True)
    logs.write(Day("arch/b", NOW - 30 * MINUTE).calls(1, "first", writes=0, reads=500), harness=True, name="2026-12-08-000001+0800.log")

    lines = summary(logs)

    assert not any("causes:" in line for line in lines)
    assert rows(lines)["arch/b"]["steady"] == "-"
    assert rows(lines)["arch/a"]["steady"] == "100.0%"


def test_a_hostile_agent_field_is_skipped_and_never_printed(logs: Logs) -> None:
    logs.write(f"{NOW.isoformat()} info pid 42 agent arch/evil\x1b[31m-x sessionlog: event: usage {Day.usage('normal', 1, 2, 3)}", harness=True)

    assert summary(logs) == ["window 1h"]


@pytest.mark.parametrize("args", [("--since", "1"), ("--since", "1d"), ("--since", "")])
def test_a_bad_summary_window_is_refused(logs: Logs, args: tuple[str, ...]) -> None:
    code, out, err = logs.run("--command", "summary", *args)

    assert (code, out) == (1, "")
    assert "since must be a number of minutes or hours" in err


def test_an_unknown_level_is_refused(logs: Logs) -> None:
    code, _, err = logs.run("--command", "summary", "--level", "planet")

    assert code == 2
    assert "invalid choice" in err


SECOND = timedelta(seconds=1)


def table_text(logs: Logs) -> str:
    code, out, _ = logs.run()
    assert code == 0
    return out


def test_a_run_of_three_equal_usage_lines_within_five_seconds_is_one_call(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 30 * MINUTE).calls(1, "first", 1500, step=3 * SECOND).calls(2, "normal", 1500, step=3 * SECOND).wait(MINUTE).calls(4, "normal", 1500)
    logs.write(day, harness=True)

    out = table_text(logs)

    assert logs.table()["arch/leadarch"][0] == "5"
    assert out.rstrip().endswith("repeat usage lines merged: 2")
    assert re.search(r"^first call\s+1\s", out, re.MULTILINE)
    assert re.search(r"^normal \(scored\)\s+4\s", out, re.MULTILINE)


def test_usage_lines_exactly_five_seconds_apart_are_merged(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).calls(2, "normal", 1500, step=5 * SECOND), harness=True)

    assert logs.table()["arch/leadarch"][0] == "1"


def test_equal_usage_lines_six_seconds_apart_are_two_calls(logs: Logs) -> None:
    logs.write(Day("arch/leadarch", NOW - 30 * MINUTE).calls(5, "normal", 1500, step=6 * SECOND), harness=True)

    assert logs.table()["arch/leadarch"][0] == "5"
    assert "merged" not in table_text(logs)


def test_usage_lines_within_five_seconds_with_a_different_cache_read_are_two_calls(logs: Logs) -> None:
    day = Day("arch/leadarch", NOW - 30 * MINUTE).calls(1, "normal", 1500, step=SECOND, reads=2_000_000).calls(1, "normal", 1500, step=SECOND, reads=2_000_100)
    logs.write(day, harness=True)

    assert logs.table()["arch/leadarch"][0] == "2"
    assert "merged" not in table_text(logs)


def test_the_summary_counts_only_the_merges_in_its_window(logs: Logs) -> None:
    old = Day("arch/leadarch", NOW - 3 * 60 * MINUTE).calls(3, "normal", 1500, step=SECOND)
    new = Day("arch/leadarch", NOW - 30 * MINUTE).calls(2, "normal", 1700, step=SECOND)
    logs.write(old, new, harness=True)

    assert summary(logs, "--since", "1h")[-1] == "repeat usage lines merged: 1"
    assert summary(logs, "--since", "6h")[-1] == "repeat usage lines merged: 3"
    assert not any("merged" in line for line in summary(logs, "--since", "10m"))
