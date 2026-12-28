#!/usr/bin/env -S uv run --script
"""
Stage queues for arch's backlog: every open item sits in one stage queue, each open for a priority and above, with a limit.
To be promoted into pbl-tools. pbl-tools stays the only writer of items (this calls it), except append_plan, which adds a line to an item's Plan section.
Usage: queues.py show [STAGE] | next STAGE | needs-human [ID [--clear]] | split ID REPO... | drop ID | move ID STAGE[-STATE] | size ID small|full [--note TEXT] | close ID | entrance QUEUE PRIORITY|ubermax | limit QUEUE none|N | board | snapshot | waits [--since TIME] [--until TIME] | migrate [--dry-run] | migrate-heavy | start ID | pass ID | fail ID | claim CODE/NAME | push ID [--note TEXT] | sweep | notify STAGE on|off | advance STAGE on|off | pull STAGE on|off | active STAGE on|off
"""

import argparse
import fcntl
import functools
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections     import Counter
from collections.abc import Callable, Sequence
from dataclasses     import dataclass, field, replace
from datetime        import datetime, timedelta
from itertools       import accumulate
from pathlib         import Path
from typing          import ClassVar, Self
from xml.sax.saxutils import escape

import _backlog as backlog
import _build_chart as build_chart
import _build_state as build_state


type Count    = int
type Index    = int
type Pixels   = float
type Priority = str
type Queue    = str
type Tag      = str

STAGES:     tuple[Queue, ...]    = backlog.QUEUE_STAGES
QUEUES:     tuple[Queue, ...]    = STAGES
HEAVY:      str                  = "heavy"
HEAVY_STAGES: frozenset[Queue]   = frozenset({"build", "test", "publish"})
MACRO_STAGES: dict[str, tuple[Queue, ...]] = {
    "Understand":  ("analyse", "review-analysis"),
    "Design":      ("design", "review-design"),
    "Make": ("code", "review-code", "build", "test", "review-test"),
    "Release":     ("publish", "install", "switch-over", "closed"),
}
# the user, 2026-12-11 20:14: closed is drawn as the last micro stage of Release, its columns always empty, so a closed item disappears
CLOSED:     Queue                = "closed"
MACRO_STARTS: frozenset[Queue] = frozenset(stages[0] for stages in MACRO_STAGES.values())
STATES:     tuple[str, ...]      = ("todo", "doing", "done")
CHECK_FILE: str                  = "check.txt"
SNAPSHOT_FILE: str               = "backlog-queues.json"
ON_USER:   str                  = "waiting on the user"
PAUSED:     str                  = "paused"
BELOW:      str                  = "below the gate"
RESUMED:    str                  = "resumed past the gate"
BUILDING:   str                  = "building"
BUILD_WAIT: str                  = "waiting for a build"
TEST_WAIT:  str                  = "waiting for a test run"
BUILD_STAGES: frozenset[Queue]   = frozenset({"code", "review-code", "build", "test", "review-test", "publish"})
HELD_TODO:  str                  = "held in a to do"
HELD_DOING: str                  = "held in a doing"
FREE_DONE:  str                  = "done, not waiting on the user"
BREACHES:   tuple[str, ...]      = (HELD_TODO, HELD_DOING, FREE_DONE)
HELD_REASONS: tuple[str, ...]    = (ON_USER, PAUSED)
FIRST_REASON: tuple[str, ...]    = (BUILDING, ON_USER, PAUSED, BELOW, BUILD_WAIT, TEST_WAIT)
FREE_WORDS: dict[str, str]       = {"todo": "can start", "doing": "in hand", "done": "to move on"}
PRIORITIES: tuple[Priority, ...] = ("immediate", "top", "high", "medium", "low", "none")
UBERMAX:    str                  = "ubermax"
OLD_TO_NEW: dict[str, Queue]     = {"design": "design", "code": "code", "review": "review-code", "test": "test", "release": "publish"}
ROOT:       Path                 = Path(__file__).resolve().parent
CONFIG:     Path                 = ROOT.parent.parent / ".macrospace"
INSTALLED:  Path                 = Path.home() / ".config" / "fx-agents" / "reported-scripts.local"
REPOS:      Path                 = ROOT.parent.parent
SWEEP_FILE: str                  = "sweep.json"
SWEEP_STALE: timedelta           = timedelta(minutes=2)
LOOP_TOLD:  str                  = "arch/coord-code"
LOOP_LINE:  str                  = "uv run --script docs/queues.py sweep"
READ_ONLY:  tuple[str, ...]      = ("show", "next", "waits", "check")
DONE_FOR:   timedelta            = timedelta(days=1)
UNTRIED:    Tag                  = "untried"
FULLY_OPEN: str                  = "fully open"
BARRIER:    str                  = 'stroke="#8e8e93" stroke-width="2"'
PRIORITY_COLORS: dict[str, str]  = {"immediate": "#ffffff", "top": "#cc2929", "high": "#ffd60a", "medium": "#30d158", "low": "#0a84ff", "none": "#636366"}
LIGHT_FILLS:     frozenset[str]  = frozenset({"immediate", "high", "medium"})
PARENT:     str                  = "parent-"
LOCK_FILE:  str                  = "queues.lock"
LOCK_WAIT:  float                = 5.0
WAIT_LOGGED: float               = 0.2
WAITS_FILE: str                  = "lock-waits.log"
MAIL_FAILURES: str               = "mail-failures.log"
NOTICES_FILE: str                = "notices.jsonl"
VOID:       str                  = "void"
BY_MOVE:    str                  = "move"
BY_STAGE_MOVE: str               = "stage-move"
BY_ADVANCE: str                  = "advance"
BY_SWEEP:   str                  = "sweep"
BY_PUSH:    str                  = "push"
PUSHED:     str                  = "pushed"
MAIL_OWED:  str                  = "the notice is still owed"
FLAGS_FILE: str                  = "agent-flags.jsonl"
AGENT_NAME                       = re.compile(r"^\d{4}-\d\d-\d\d-\d{6}[+-]\d{4}-(.+)$")
NUMBERED_ROLE                    = re.compile(r"(?!bli-)[a-z]+-\d+")
SWITCHES:   tuple[str, ...]      = ("notify", "advance", "pull", "active")
PULL_WORK:  dict[Queue, str]     = {"code": "lead-eng", "review-code": "lead-eng"}
PULL_ROLES: dict[Queue, str]     = {"code": r"lead-eng", "review-code": r"lead-eng"}
PULL_OVERRIDE: dict[str, str]    = {"arch": "arch/coord-code"}
ITEM_AGENT                       = re.compile(r"bli-(\d+)-(engineer|code-reviewer)")
ITEM_STAGES: dict[str, Queue]    = {"engineer": "code", "code-reviewer": "review-code"}
GATES:      frozenset[Queue]     = frozenset({"review-analysis", "review-design", "review-test"})
SEND_BACK:  dict[Queue, Queue]   = {"review-analysis": "analyse", "review-design": "design", "review-code": "code", "build": "code", "test": "code", "review-test": "test"}
RECIPIENTS: dict[Queue, str]     = {
    "analyse": "arch/coord-analysis", "review-analysis": "arch/coord-analysis",
    "design": "arch/coord-design", "review-design": "arch/coord-design",
    "code": "arch/coord-code", "review-code": "arch/coord-code", "build": "arch/coord-code", "test": "arch/coord-code", "review-test": "arch/coord-code",
    "publish": "arch/coord-release", "install": "arch/coord-release", "switch-over": "arch/coord-release",
}
GATE_RECIPIENTS: dict[Queue, str] = {"review-analysis": "arch/gate-analysis", "review-design": "arch/gate-design", "review-test": "arch/gate-test"}
HELD: dict[Path, object]         = {}
SIZES:      tuple[str, ...]      = ("small", "full")
SEVERAL:    str                  = "several repos"
REPO_COLORS: dict[str, str]      = {
    "arch": "#64d2ff", "miha": "#bf5af2", "micl": "#e5a3ff", "milo": "#7d7aff", "mitp": "#66d4cf", "mito": "#a3e635",
    "nmcp": "#c9b48f", "mipy": "#fff176", "mics": "#e9b872", "scki": "#2fb8a8", "macs": "#ff375f", "maha": "#5e5ce6",
    "navi": "#8fbcbb", "isos": "#ffd60a", "mama": "#ac8e68", "misk": "#f472b6", "logo": "#94a3b8",
}
NEEDS:      str                  = "needs-human"
BUILD_CHART_FILE: str            = "build-queue.svg"
PNG_WIDTH: int                   = 2000
PNG_TIMEOUT: int                 = 30
RENDER_PNG: bool                 = True
HEAT_UNREAD: int                 = -1  # default for `heat`: read it from the Mac when drawing (None means it could not be read)
STANDING:   str                  = "Full regression run across every repo"
PRIORITY_LINE                    = re.compile(r"^priorities:\s*\[(.*)\]", re.MULTILINE)


class QueueError(Exception): ...


def append_plan(path: Path, text: str) -> None:
    with backlog.item_lock(path.parent):
        _append_plan(path, text)


def _append_plan(path: Path, text: str) -> None:
    lines = path.read_text(encoding="utf-8").rstrip("\n").split("\n")
    if "## Plan" not in lines:
        lines += ["", "", "## Plan"]
    start = lines.index("## Plan")
    end   = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    while end > start + 1 and lines[end - 1] == "":
        end -= 1
    lines.insert(end, f"- {text}")
    if lines[start + 1] != "":
        lines.insert(start + 1, "")
    backlog.write_nofollow(path, "\n".join(lines) + "\n")


@dataclass(frozen=True)
class Paths:
    backlog:  Path
    controls: Path
    out:      Path
    builds:   Path
    build_controls: Path | None = None

    @classmethod
    def default(cls) -> Self:
        return cls(ROOT / "product-backlog", ROOT / "queues" / "queues.toml", ROOT / "queues", CONFIG / "queues" / "builds.json", CONFIG / "queues" / "build-queue.toml")

    @property
    def moves(self) -> Path:
        return self.out / "moves.jsonl"


def main(argv: Sequence[str]) -> int:
    args = parser().parse_args(argv)
    try:
        queues = Queues.from_paths(Paths(args.backlog, args.controls, args.out, args.builds, args.build_controls))
        match args.command:
            case "show":     print(queues.show(args.stage))
            case "next":     print(queues.next(args.stage))
            case "needs-human": print(queues.needs_human(args.item, args.clear))
            case "move":     print(queues.move(args.item, args.stage, args.note))
            case "note":     print(queues.note(args.item, args.text))
            case "size":     print(queues.size(args.item, args.size, args.note))
            case "close":    print(queues.close(args.item))
            case "split":    print(queues.split(args.item, args.repos))
            case "new":      print(backlog.file_with_pbl(queues.paths.backlog, "--title", args.title, "--slug", args.slug, *(["--priority", args.priority] if args.priority else []), *(["--tags", args.tags] if args.tags else [])))
            case "drop":     print(queues.drop(args.item))
            case "entrance": print(queues.set_control(args.queue, entrance=args.value))
            case "limit":    print(queues.set_control(args.queue, limit=args.value))
            case "board":    print(queues.draw(build_state.read_heat()))
            case "build-chart": print(queues.draw_build_chart(build_state.read_heat()))
            case "snapshot": print(queues.snapshot())
            case "waits":    print(queues.item_work(args.item, args.repos) if args.item else queues.moves.report_waits(args.since, args.until))
            case "migrate":  print(queues.migrate(args.dry_run))
            case "migrate-heavy": print(queues.migrate_heavy())
            case "start":    print(queues.start(args.item, args.note))
            case "pass":     print(queues.finish(args.item, args.note))
            case "fail":     print(queues.send_back(args.item, args.note))
            case "sweep":    print(run_sweep(queues, args.repos), end="")
            case "claim":    print(queues.claim(args.address, args.note))
            case "push":     print(queues.push(args.item, args.note))
            case "notify" | "advance" | "pull" | "active": print(queues.set_switch(args.queue, args.command, args.value))
            case "check":    print(run_check(queues, args.repos, args.quiet), end="" if args.quiet else "\n")
            case "watch":    print(run_watch(queues.paths, args.repos))
        if args.command not in ("check", "watch", "sweep"):
            print(footer(queues.paths.out / CHECK_FILE), end="")
        if args.command in READ_ONLY and (since := Heartbeat.from_path(queues.paths.out / SWEEP_FILE).down_since(datetime.now().astimezone())):
            print(f"the sweep loop is down since {since}: nothing has redrawn the chart or set stages from facts since then")
    except (QueueError, backlog.BacklogError) as error:
        print(f"queues.py: {error}", file=sys.stderr)
        return 1
    return 0


def write_atomically(path: Path, text: str) -> None:
    # each program its own temp file, so two drawing at once never move each other's away
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.unlink(missing_ok=True)
    backlog.write_nofollow(temp, text, exclusive=True)
    temp.replace(path)


def writer_comment() -> str:
    # 233838: two programs once drew this file; the comment says which one drew it, and from which code
    return f"<!-- drawn by {Path(__file__).name} {hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]} -->\n"


def render_png(svg: Path) -> None:
    """
    Render a chart beside itself as a PNG so an agent can look at it; a missing or failing image-tools leaves the SVG alone.
    """
    tool = shutil.which("image-tools")
    if not RENDER_PNG or tool is None:
        return
    temp = svg.with_name(f".{svg.stem}.{os.getpid()}.tmp.png")
    png  = svg.with_suffix(".png")
    try:
        done     = subprocess.run([tool, "convert", "--input", str(svg), "--output", str(temp), "--width", str(PNG_WIDTH)], capture_output=True, text=True, check=False, timeout=PNG_TIMEOUT)
        rendered = done.returncode == 0 and temp.exists()
    except subprocess.TimeoutExpired:
        rendered = False
    if rendered:
        temp.replace(png)
    else:
        png.unlink(missing_ok=True)
    temp.unlink(missing_ok=True)


def run_watch(paths: Paths, repos: Path) -> str:
    import _queue_watch as queue_watch
    queue_watch.Watcher(paths, repos).run()
    return ""


def run_check(queues: "Queues", repos: Path, quiet: bool = False) -> str:
    """
    074752: quiet prints nothing when all is well, so a scripted reminder wakes a coordinator only when there is a line
    """
    import _queue_check as queue_check
    check = queue_check.Check.from_queues(queues, repos, ROOT.parent, INSTALLED)
    lines = [*check.lines(quiet), *check.duty_lines() * quiet]
    return "".join(f"{line}\n" for line in lines) if quiet else "\n".join(lines) or "nothing looks behind"


def run_sweep(queues: "Queues", repos: Path) -> str:
    """
    093539: set the stages the facts prove, settle and deliver, redraw, write check.txt and the heartbeat; the answer is only the problems not printed before
    """
    import _queue_check as queue_check
    done  = queues.apply_facts(queue_check.Check.from_queues(queues, repos, ROOT.parent, INSTALLED).due_moves()).splitlines()
    done += queues.pass_over_off().splitlines()
    done += queues.flag_agents()
    after = queues.reloaded()
    after.draw(build_state.read_heat())
    lines = queue_check.Check.from_queues(after, repos, ROOT.parent, INSTALLED).lines(quiet=True)
    write_atomically(after.paths.out / CHECK_FILE, "".join(f"{line}\n" for line in lines))
    return Heartbeat.beat(after, repos, [*lines, *(line for line in done if line.endswith(MAIL_OWED))])


@dataclass(frozen=True)
class Heartbeat:
    """
    093539: sweep.json, the sweep's last run: when, how many items are ready but idle, and the problems it has printed
    """
    time:     str             = ""
    idle:     int             = 0
    oldest:   int | None      = None
    problems: tuple[str, ...] = ()
    repos:    str             = ""
    told:     str             = ""

    @classmethod
    def from_path(cls, path: Path) -> Self:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls(str(data.get("time", "")), int(data.get("idle", 0)), data.get("oldest"), tuple(data.get("problems", ())), str(data.get("repos", "")), str(data.get("told", "")))

    def to_json(self) -> str:
        return json.dumps({"time": self.time, "idle": self.idle, "oldest": self.oldest, "problems": list(self.problems), "repos": self.repos, "told": self.told}, indent=1, ensure_ascii=False) + "\n"

    def down_since(self, now: datetime) -> str:
        # a loop that never ran is not down: there is nothing to warn of until it is started
        if not self.time or now - (at := datetime.fromisoformat(self.time)) <= SWEEP_STALE:
            return ""
        return f"{at:%H:%M}"

    @classmethod
    def beat(cls, queues: "Queues", repos: Path, problems: list[str]) -> str:
        file       = queues.paths.out / SWEEP_FILE
        before     = cls.from_path(file)
        now        = datetime.now().astimezone()
        idle, aged = queues.idle(now)
        write_atomically(file, cls(now.isoformat(timespec="seconds"), idle, aged, tuple(problems), str(repos)).to_json())
        seen = {problem_key(line) for line in before.problems}
        return "".join(f"{line}\n" for line in problems if problem_key(line) not in seen)


def problem_key(line: str) -> str:
    # 161442: a rising age ("for 75 minutes", "is 31 minutes old") is the same problem, so it is printed once
    return re.sub(r"\b\d+ minutes\b", "N minutes", line)


def footer(path: Path) -> str:
    count = len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0
    return f"{count} items look behind: queues.py check\n" if count else ""


def parser() -> argparse.ArgumentParser:
    defaults = Paths.default()
    top      = argparse.ArgumentParser(prog="queues.py", description=__doc__)
    top.add_argument("--backlog", type=Path, default=defaults.backlog)
    top.add_argument("--controls", type=Path, default=defaults.controls, help="the macrospace's queues/queues.toml")
    top.add_argument("--out", type=Path, default=defaults.out, help="where moves.jsonl, backlog-board.html and backlog-queues.svg go")
    top.add_argument("--builds", type=Path, default=defaults.builds, help="the build queue's claims file")
    top.add_argument("--build-controls", type=Path, default=defaults.build_controls, help="the build queue's build-queue.toml")
    top.add_argument("--repos", type=Path, default=REPOS, help="the folder that holds the repos, for check and sweep")
    sub = top.add_subparsers(dest="command", required=True)
    sub.add_parser("watch", help="redraw the board and chart when the backlog changes, and check every five minutes; runs until stopped")
    sub.add_parser("check", help='list the items that look behind their facts or sit in the wrong column (the arch-coordinating skill, "Done" means waiting on the user); changes nothing; --quiet prints nothing when all is well').add_argument("--quiet", action="store_true")
    sub.add_parser("show", help="each queue by priority, its doing against its limit, and its entrance").add_argument("stage", nargs="?", choices=QUEUES)
    sub.add_parser("next", help="the items that may start now").add_argument("stage", choices=STAGES)
    flag = sub.add_parser("needs-human", help="list the items that need the user, by stage then priority; with an ID, flag it; with --clear, unflag it")
    flag.add_argument("item", nargs="?")
    flag.add_argument("--clear", action="store_true")
    move = sub.add_parser("move", help="move an item to any stage, forward, back or skipping")
    move.add_argument("item")
    move.add_argument("stage", help="STAGE or STAGE-STATE, such as code-doing; todo when no state is given")
    move.add_argument("--note", default="", help="a dated line for the item's Plan, added after the move")
    size = sub.add_parser("size", help="mark an item small (the lighter path) or full, with a note for its Plan")
    size.add_argument("item")
    size.add_argument("size", choices=SIZES)
    size.add_argument("--note", default="", help="why, for the item's Plan: the size and this text")
    note = sub.add_parser("note", help="add a dated line to an item's Plan")
    note.add_argument("item", help="the 6-digit id, the 14-digit id or the item's path")
    note.add_argument("text")
    cut = sub.add_parser("split", help="at code, file a child per repo; the parent stays at its least advanced child's stage")
    cut.add_argument("item")
    cut.add_argument("repos", nargs="+")
    new = sub.add_parser("new", help="file an item with a free 6-digit id (095056): use it, never pbl-tools new; prints the item's path")
    new.add_argument("--title", required=True)
    new.add_argument("--slug", default="-", help="the slug, or - to derive it from the title")
    new.add_argument("--priority")
    new.add_argument("--tags", help="tags separated by spaces or commas")
    sub.add_parser("drop", help="drop an item: status dropped, stage tag off").add_argument("item")
    sub.add_parser("close", help="close an item: status done, stage tag and untried tag off").add_argument("item")
    gate = sub.add_parser("entrance", help="open a queue for a priority and above, or close it")
    gate.add_argument("queue", choices=(*QUEUES, HEAVY))
    gate.add_argument("value", help="the lowest priority let in (immediate, top, high, medium, low, none), or ubermax (shown as closed; closed is accepted)")
    cap = sub.add_parser("limit", help="the size units allowed in doing: none, 0 or N")
    cap.add_argument("queue", choices=(*QUEUES, HEAVY))
    cap.add_argument("value", help="none, 0 or N")
    sub.add_parser("build-chart", help="redraw the build queue chart alone, build-queue.svg")
    sub.add_parser("board", help="write the JSON snapshot, then redraw the board and the chart from it")
    sub.add_parser("snapshot", help="write the JSON snapshot and redraw, then print a short summary of it: what the user sees on the chart")
    waits = sub.add_parser("waits", help="how long items wait in each stage's todo before its doing, from moves.jsonl: median and p90, by stage")
    waits.add_argument("item", nargs="?", help="an item's 6-digit id: instead of the table, each stage's time and its real work, from the item's moves, commits and build slots (105957)")
    waits.add_argument("--since", type=datetime.fromisoformat, help="only waits that ended at or after this date-time, with its offset")
    waits.add_argument("--until", type=datetime.fromisoformat, help="only waits that ended before this date-time, with its offset")
    for word, text in ("start", "todo to doing at the item's own stage"), ("pass", "doing to done at the item's own stage"), ("fail", "doing back to the earlier todo its stage names (reviews, build, test)"):
        each = sub.add_parser(word, help=text)
        each.add_argument("item")
        each.add_argument("--note", default="", help="a dated line for the item's Plan")
    pick = sub.add_parser("claim", help="take the top item of the caller's own repo from the stage its role pulls (lead-eng: code, then review-code; bli-ID-engineer: code; bli-ID-code-reviewer: review-code), to doing; needs pull on")
    pick.add_argument("address", help="the caller's address, CODE/NAME")
    pick.add_argument("--note", default="", help="a dated line for the item's Plan")
    push = sub.add_parser("push", help="the user's nudge: mark the item pushed (first among its priority, until it reaches doing), and tell its stage's owner again")
    push.add_argument("item", help="the 6-digit id, the 14-digit id or the item's path")
    push.add_argument("--note", default="", help="what the user said, for the item's Plan")
    sub.add_parser("sweep", help="set the stages that facts prove (forward only), advance every unheld done whose stage has advance on, send every owed notice, redraw, and write check.txt and sweep.json; prints only a problem not printed before")
    for word in SWITCHES:
        each = sub.add_parser(word, help=f"turn a stage's {word} on or off ({'on' if word == 'active' else 'off'} when absent)")
        each.add_argument("queue", choices=STAGES)
        each.add_argument("value", choices=("on", "off"))
    sub.add_parser("migrate-heavy", help="once: copy build-queue.toml's limit, enforce and entrance into queues.toml's [heavy] pool")
    sub.add_parser("migrate", help="once, from the waves to the stage queues").add_argument("--dry-run", action="store_true")
    return top


def earliest(stages: Sequence[tuple[Queue, str]]) -> tuple[Queue, str] | None:
    return min(stages, key=lambda stage: (STAGES.index(stage[0]), STATES.index(stage[1])), default=None)


def threshold(word: str) -> str:
    return UBERMAX if word == "closed" else word


def rank(priority: Priority) -> int:
    return PRIORITIES.index(priority) if priority in PRIORITIES else len(PRIORITIES)


def parse_limit(value: object) -> int | None:
    match value:
        case None | "none": return None
        case int() if value >= 0: return value
        case str() if value.isdigit(): return int(value)
    raise QueueError(f"a limit is none, 0 or N, not {value}")


def open_for_entrance(entrance: str | None) -> str:
    # build-queue's entrance holds back its priority and everything below; open-for lets in a priority and above
    if entrance is None:
        return "none"
    index = build_state.PRIORITIES.index(entrance)
    return UBERMAX if index == 0 else build_state.PRIORITIES[index - 1]


def stage_of(tags: Sequence[Tag]) -> tuple[Queue, str] | None:
    for tag in tags:
        name, _, state = tag.rpartition("-")
        if name in STAGES and state in STATES:
            return name, state
    return None


def parse_target(text: str) -> tuple[Queue, str]:
    name, _, state = text.rpartition("-")
    if name in STAGES and state in STATES:
        return name, state
    if text in STAGES:
        return text, "todo"
    raise QueueError(f"unknown stage {text}: the stages are {', '.join(STAGES)}")


def progress(item: backlog.Item) -> int:
    stage = stage_of(item.tags)
    return STAGES.index(stage[0]) * len(STATES) + STATES.index(stage[1]) if stage else -1


def sort_key(item: backlog.Item) -> tuple[int, bool, int, str]:
    """
    Highest priority first, then a pushed item, then the item further through the stages, then the older.
    """
    return rank(item.priority), PUSHED not in item.tags, -progress(item), item.full_id


def is_paused(item: backlog.Item) -> bool:
    return backlog.PAUSE in item.tags


def is_flagged(item: backlog.Item) -> bool:
    return NEEDS in item.tags


def sole_repo(item: backlog.Item) -> str:
    repos = [tag for tag in item.tags if tag in backlog.REPOS]
    return repos[0] if len(repos) == 1 and repos[0] != "all" else ""


def is_waiting_on_user(item: backlog.Item) -> bool:
    return is_flagged(item) and not is_paused(item)


def is_small(item: backlog.Item) -> bool:
    return backlog.SMALL in item.tags


def is_held(item: backlog.Item) -> bool:
    return is_flagged(item) or is_paused(item)


def following(item: backlog.Item, queue: Queue) -> Queue | None:
    # a small item skips review test (135628)
    if queue == STAGES[-1]:
        return None
    return "publish" if queue == "test" and is_small(item) else STAGES[STAGES.index(queue) + 1]


def landing(item: backlog.Item, queue: Queue | None, off: frozenset[Queue]) -> Queue | None:
    while queue in off:
        queue = following(item, queue)
    return queue


def column_breach(item: backlog.Item, below: bool = False, off: frozenset[Queue] = frozenset()) -> tuple[str, str] | None:
    # the user, 2026-12-06 18:29: a to do holds only items an agent can start (below the gate aside), and a done only items waiting on the user;
    # 18:24: an item already understood skips analysis, so a held one at analyse goes to review-analysis done
    # 18:46: nor does a doing hold a held item: one waiting on the user has done its stage, and a paused one goes back to the done before
    if not item.is_open or not (stage := stage_of(item.tags)):
        return None
    index = STAGES.index(stage[0])
    match stage[1]:
        case "todo" if is_held(item) and not below:                    return HELD_TODO, f"{STAGES[index - 1] if index else STAGES[1]}-done"
        case "doing" if is_flagged(item):                             return HELD_DOING, f"{stage[0]}-done"
        case "doing" if is_paused(item):                              return HELD_DOING, f"{STAGES[index - 1] if index else STAGES[1]}-done"
        case "done" if not is_held(item) and (target := landing(item, following(item, stage[0]), off)): return FREE_DONE, f"{target}-todo"
        case _:                                                        return None


def toml_value(value: object) -> str:
    match value:
        case bool(): return "true" if value else "false"
        case int():  return str(value)
    return json.dumps(value)


@dataclass(frozen=True)
class Control:
    open_for: str            = "none"
    limit:    int | None     = None
    extra:    dict[str, object] = field(default_factory=dict)

    def admits(self, priority: Priority) -> bool:
        return self.open_for != UBERMAX and rank(priority) <= rank(self.open_for)

    @property
    def notify(self) -> bool:
        return self.extra.get("notify") is True

    @property
    def advance(self) -> bool:
        return self.extra.get("advance") is True

    @property
    def pull(self) -> bool:
        return self.extra.get("pull") is True

    @property
    def active(self) -> bool:
        return self.extra.get("active") is not False

    @property
    def gate(self) -> str | None:
        match self.open_for:
            case "none":      return None
            case "ubermax":   return "closed"
            case "immediate": return "open for immediate only"
            case _:           return f"open for {self.open_for} and above"

    @property
    def short_gate(self) -> str | None:
        match self.open_for:
            case "none":                  return None
            case "ubermax":               return "closed"
            case "immediate":             return self.open_for
            case _:                       return f"{self.open_for} +"

    @property
    def board_note(self) -> str:
        return f"{self.gate or FULLY_OPEN} · {'no limit' if self.limit is None else f'limit {self.limit}'}"

    def describe(self) -> str:
        cap = "no limit" if self.limit is None else f"limit {self.limit}"
        return f"{cap} · {self.gate or FULLY_OPEN}"

    def to_toml(self, name: Queue) -> str:
        pairs = {"open-for": self.open_for, **({} if name in HEAVY_STAGES else {"limit": "none" if self.limit is None else self.limit}), **self.extra}
        return f"[{name}]\n" + "".join(f"{key} = {toml_value(value)}\n" for key, value in pairs.items())


@dataclass(frozen=True)
class Controls:
    queues: dict[Queue, Control]
    pool:   Control | None = None

    @classmethod
    def from_path(cls, path: Path) -> Self:
        data     = cls._read(path)
        if old := next((name for name, each in data.items() if "entrance" in each), None):
            raise QueueError(f"{path}: [{old}] says entrance; it is open-for now (a priority, or closed)")
        sections = {name: data.get(name, {}) for name in QUEUES}
        if limited := next((name for name in HEAVY_STAGES if sections[name].get("limit", "none") != "none"), None):
            raise QueueError(f"{path}: [{limited}] has a limit; the limit is the heavy pool's now ([{HEAVY}])")
        return cls({
            name: Control(threshold(str(each.get("open-for", "none"))), parse_limit(each.get("limit")), {key: value for key, value in each.items() if key not in ("open-for", "limit")})
            for name, each in sections.items()
        }, cls._pool(data.get(HEAVY)))

    @staticmethod
    def _pool(each: dict[str, object] | None) -> Control | None:
        if each is None:
            return None
        return Control(threshold(str(each.get("open-for", "none"))), parse_limit(each.get("limit", build_state.DEFAULT_LIMIT)), {key: value for key, value in each.items() if key not in ("open-for", "limit")})

    @staticmethod
    def _read(path: Path) -> dict[str, dict[str, object]]:
        return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def to_path(self, path: Path) -> None:
        pool = [self.pool.to_toml(HEAVY)] if self.pool else []
        backlog.write_nofollow(path, "\n".join([*(control.to_toml(name) for name, control in self.queues.items()), *pool]))

    def changed(self, queue: Queue, open_for: str | None, limit: str | None) -> Self:
        if queue in HEAVY_STAGES and limit is not None:
            raise QueueError(f"{queue} takes no limit of its own: the limit is the heavy pool's, set with queue-controls")
        now = self.queues[queue]
        if open_for is not None and threshold(open_for) not in (UBERMAX, *PRIORITIES):
            raise QueueError(f"a queue's threshold is ubermax (closed) or one of {', '.join(PRIORITIES)}, not {open_for}")
        new = Control(now.open_for if open_for is None else threshold(open_for), now.limit if limit is None else parse_limit(limit), now.extra)
        return replace(self, queues={**self.queues, queue: new})


@dataclass(frozen=True)
class Move:
    time:   str
    item:   str
    source: str
    target: str
    who:    str
    by:     str = ""

    @classmethod
    def from_json(cls, line: str) -> Self:
        data = json.loads(line)
        return cls(data["time"], data["item"], data["from"], data["to"], data["who"], data.get("by", ""))

    def to_json(self) -> str:
        return json.dumps({"time": self.time, "item": self.item, "from": self.source, "to": self.target, "who": self.who, "by": self.by})

    @property
    def is_back(self) -> bool:
        before, after = (stage_of([tag]) for tag in (self.source, self.target))
        return before is not None and after is not None and STAGES.index(after[0]) < STAGES.index(before[0])

    @property
    def stays(self) -> bool:
        # a push logs a move to the item's own state: it owes a new notice, but it is no arrival and no work
        return self.source == self.target


@dataclass(frozen=True)
class Moves:
    path:   Path
    parsed: dict[str, object] = field(default_factory=dict, compare=False, repr=False)

    def read(self) -> list[Move]:
        return list(self._parse()[0])

    def _parse(self) -> tuple[list[Move], dict[str, list[Move]]]:
        # every item's card asks about its moves, so parse the log once per change of the file (111341)
        if not self.path.exists():
            return [], {}
        stat = self.path.stat()
        key  = (stat.st_mtime_ns, stat.st_size)
        if self.parsed.get("key") != key:
            moves: list[Move] = [Move.from_json(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]
            index: dict[str, list[Move]] = {}
            for move in moves:
                index.setdefault(move.item, []).append(move)
            self.parsed.update(key=key, moves=moves, index=index)
        return self.parsed["moves"], self.parsed["index"]  # type: ignore[return-value]

    def of(self, item: str) -> list[Move]:
        return list(self._parse()[1].get(item, []))

    def append(self, move: Move) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        backlog.write_nofollow(self.path, move.to_json() + "\n", append=True)

    def entered_doing(self, item: str, queue: Queue) -> bool:
        # a put-back from doing to todo in the same queue means never started; a bounce from a later stage still resumes past the gate (122616)
        doing, todo = f"{queue}-doing", f"{queue}-todo"
        last        = next((move for move in reversed(self.of(item)) if move.target == doing or (move.source == doing and move.target == todo)), None)
        return last is not None and last.target == doing

    def backs(self, item: str) -> list[Move]:
        return [move for move in self.of(item) if move.is_back]

    def waits(self, since: datetime | None = None, until: datetime | None = None) -> dict[str, list[float]]:
        # a wait runs from an item's latest arrival at a stage's todo to its next move to that stage's doing
        waits: dict[str, list[float]] = {}
        for item, moves in self._parse()[1].items():
            arrived: dict[str, datetime] = {}
            for move in (each for each in moves if not each.stays):
                at = datetime.fromisoformat(move.time)
                if (stage := stage_of([move.target])) is not None and move.target.endswith("-todo"):
                    arrived[stage[0]] = at
                elif stage is not None and move.target.endswith("-doing") and move.source == f"{stage[0]}-todo" and stage[0] in arrived:
                    began = arrived.pop(stage[0])
                    if (since is None or at >= since) and (until is None or at < until):
                        waits.setdefault(stage[0], []).append((at - began).total_seconds())
        return waits

    def report_waits(self, since: datetime | None = None, until: datetime | None = None) -> str:
        lines = [f"{'stage':<16}{'waits':>6}{'median':>10}{'p90':>10}"]
        for queue, seconds in sorted(self.waits(since, until).items(), key=lambda pair: STAGES.index(pair[0])):
            ordered = sorted(seconds)
            median  = ordered[len(ordered) // 2] if len(ordered) % 2 else sum(ordered[len(ordered) // 2 - 1:len(ordered) // 2 + 1]) / 2
            p90     = ordered[min(len(ordered) - 1, math.ceil(0.9 * len(ordered)) - 1)]
            lines.append(f"{queue:<16}{len(ordered):>6}{median / 60:>8.1f} m{p90 / 60:>8.1f} m")
        return "\n".join(lines) if len(lines) > 1 else "no waits in that period"

    def closed_at(self) -> dict[str, datetime]:
        return {move.item: datetime.fromisoformat(move.time) for move in self.read() if move.target == "closed"}


@dataclass(frozen=True)
class Notice:
    item:  str
    at:    str
    moved: str
    sent:  str | None = None
    to:    str        = ""

    @classmethod
    def from_json(cls, line: str) -> Self:
        data = json.loads(line)
        return cls(data["item"], data["at"], data["moved"], data.get("sent"), data.get("to", ""))

    def to_json(self) -> str:
        return json.dumps({"item": self.item, "at": self.at, "moved": self.moved, "sent": self.sent, "to": self.to})

    @property
    def key(self) -> tuple[str, str, str, str]:
        return self.item, self.at, self.moved, self.to


@dataclass(frozen=True)
class Notices:
    path: Path

    def read(self) -> dict[tuple[str, str, str, str], Notice]:
        lines = self.path.read_text(encoding="utf-8").splitlines() if self.path.exists() else []
        return {notice.key: notice for line in lines if line for notice in [Notice.from_json(line)]}

    def owed(self) -> list[Notice]:
        return [notice for notice in self.read().values() if notice.sent is None]

    def write(self, notice: Notice) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        backlog.write_nofollow(self.path, notice.to_json() + "\n", append=True)


@dataclass(frozen=True)
class Lock:
    path: Path

    def __enter__(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle   = self.path.open("a", encoding="utf-8")
        started  = time.monotonic()
        deadline = started + LOCK_WAIT
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._log_wait(time.monotonic() - started, "got")
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    handle.close()
                    self._log_wait(time.monotonic() - started, "failed")
                    raise QueueError(f"another move holds {self.path} (waited {LOCK_WAIT:.0f} s): try again") from None
                time.sleep(0.02)
        HELD[self.path] = handle
        return self

    def _log_wait(self, waited: float, outcome: str) -> None:
        """
        095128: one line per wait over WAIT_LOGGED (and every failure), so the lock's real waits can be counted.
        """
        if waited < WAIT_LOGGED and outcome == "got":
            return
        try:
            with (self.path.parent / WAITS_FILE).open("a", encoding="utf-8") as log:
                log.write(f"{datetime.now().astimezone().isoformat(timespec='seconds')} {outcome} {waited:.2f}s pid={os.getpid()} {self.path.name}\n")
        except OSError:
            pass

    def __exit__(self, *exc: object) -> None:
        handle = HELD.pop(self.path)
        fcntl.flock(handle, fcntl.LOCK_UN)  # type: ignore[arg-type]
        handle.close()  # type: ignore[attr-defined]


def send_mail(address: str, subject: str, body: str, low: bool = False) -> bool:
    text = f"---\nsubject: {subject}\n---\n{body}\n"
    # 102750: an installed script runs with a fixed PATH that lacks ~/.cargo/bin, so fx-macromail could not start fx-microharness to list the conversations and every notice failed
    path = os.pathsep.join([os.environ.get("PATH", ""), str(Path.home() / ".cargo" / "bin"), str(Path.home() / ".local" / "bin")])
    try:
        done = subprocess.run(["fx-macromail", "send", *(["--low"] if low else []), "--address", address], input=text, capture_output=True, text=True, check=False, cwd=ROOT.parent, env={**os.environ, "PATH": path})
    except OSError as error:
        _log_mail_failure(address, subject, f"could not start fx-macromail: {error}")
        return False
    if done.returncode:
        _log_mail_failure(address, subject, f"exit {done.returncode}: {' '.join((done.stderr or done.stdout or '').split())[:300]}")
    return done.returncode == 0


def _log_mail_failure(address: str, subject: str, why: str) -> None:
    """
    103153: a notice that fails to send leaves the reason in one line of the log, so its cause need not be reproduced.
    """
    try:
        backlog.write_nofollow(ROOT / "queues" / MAIL_FAILURES, f"{datetime.now().astimezone().isoformat(timespec='seconds')} to {address} ({subject[:60]}): {why}\n", append=True)
    except OSError:
        pass


def locked(method: Callable[..., str]) -> Callable[..., str]:
    """
    Holds the one lock for a whole write, on a fresh read, then settles (advance, owed notices) and sends the notices once it is released.
    """
    @functools.wraps(method)
    def wrapper(self: "Queues", *args: object, **kwargs: object) -> str:
        path = self.paths.out / LOCK_FILE
        if path in HELD:
            return method(self, *args, **kwargs)
        with Lock(path):
            fresh  = self.reloaded()
            result = method(fresh, *args, **kwargs)
            after  = fresh.reloaded()
            lines  = after.settle()
        lines += after.deliver()
        if method.__name__ != "apply_facts":
            lines += after.catch_up()
        return "\n".join([result, *lines]) if lines else result
    return wrapper


Claim = build_state.Claim


@dataclass(frozen=True)
class Queues:
    paths:    Paths
    items:    tuple[backlog.Item, ...]
    controls: Controls
    moves:    Moves
    cache:    backlog.ItemCache = field(default_factory=backlog.ItemCache, compare=False, repr=False)
    claimed:  dict[str, str]    = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def from_paths(cls, paths: Paths, cache: backlog.ItemCache | None = None, moves: Moves | None = None) -> Self:
        cache = backlog.ItemCache() if cache is None else cache
        items = backlog.Backlog.from_dir(paths.backlog, cache).items
        controls = Controls.from_path(paths.controls)
        return cls(paths, items, controls, moves or Moves(paths.moves), cache, cls._claimed(paths, controls))

    @staticmethod
    def _claimed(paths: Paths, controls: Controls) -> dict[str, str]:
        claimed: dict[str, str] = {}
        for claim in Queues._build_state(paths, controls).claims:
            for name in claim.named:
                state = "todo" if claim.state == "waiting" else "doing"
                claimed[name] = "doing" if "doing" in (claimed.get(name), state) else "todo"
        return claimed

    def reloaded(self) -> Self:
        return type(self).from_paths(self.paths, self.cache, self.moves)

    def members(self, queue: Queue, state: str | None = None) -> list[backlog.Item]:
        found = [(item, self.view_of(item)) for item in self.items if item.is_open]
        return sorted((item for item, stage in found if stage and stage[0] == queue and state in (None, stage[1])), key=sort_key)

    def view_of(self, item: backlog.Item) -> tuple[Queue, str] | None:
        stage = stage_of(item.tags)
        if stage and stage[0] in HEAVY_STAGES and (state := self.claimed.get(item.id) or self.claimed.get(item.full_id)):
            return stage[0], state
        return stage

    def doing(self, queue: Queue, excluding: str = "") -> Count:
        return sum(not is_held(item) and not self.is_parent(item) and item.full_id != excluding for item in self.members(queue, "doing"))

    def resumed_past_gate(self) -> set[str]:
        return {item.full_id for queue in STAGES if self.controls.queues[queue].gate for item in self.members(queue, "todo") if not self.controls.queues[queue].admits(item.priority) and self.moves.entered_doing(item.full_id, queue)}

    def below_gate(self) -> set[str]:
        return {item.full_id for queue in STAGES if self.controls.queues[queue].gate for item in self.split_at_gate(queue, self.members(queue, "todo"))[1]}

    def split_at_gate(self, queue: Queue, items: list[backlog.Item]) -> tuple[list[backlog.Item], list[backlog.Item]]:
        control = self.controls.queues[queue]
        above   = [item for item in items if control.admits(item.priority) or self.moves.entered_doing(item.full_id, queue)]
        return above, [item for item in items if item not in above]

    def head(self, queue: Queue) -> str:
        todo = sum(not self.is_parent(item) for item in self.members(queue, "todo"))
        return f"{queue} · {todo} todo, {self.doing(queue)} doing / {self.controls.queues[queue].describe()}" + (" · off" if queue in self.off else "")

    def claims(self) -> list[Claim]:
        return list(self.build_state().claims)

    def build_state(self, heat: int | None = None) -> build_state.BuildState:
        return self._build_state(self.paths, self.controls, heat)

    @staticmethod
    def _build_state(paths: Paths, controls: Controls, heat: int | None = None) -> build_state.BuildState:
        pool = build_state.BuildControls.from_pool(controls.pool.open_for, controls.pool.limit, controls.pool.extra.get("enforce") is True) if controls.pool else None
        return build_state.BuildState.from_paths(paths.builds, paths.build_controls or paths.builds.with_name("build-queue.toml"), heat, pool)

    def claim_item(self, claim: Claim) -> backlog.Item | None:
        return next((item for item in self.items if claim.item in (item.id, item.full_id)), None)

    def claim_repo(self, claim: Claim) -> str:
        found = self.claim_item(claim)
        return repo_of(found) if found else SEVERAL

    def may_start(self, item: backlog.Item, queue: Queue) -> str:
        control = self.controls.queues[queue]
        if not control.active:
            return self._off_refusal(queue)
        if not (control.admits(item.priority) or self.moves.entered_doing(item.full_id, queue)):
            return f"the {queue} queue is {control.gate or FULLY_OPEN}, so {item.id} ({item.priority}) waits in todo"
        if control.limit is not None and self.doing(queue, item.full_id) >= control.limit:
            return f"{queue} has {self.doing(queue, item.full_id)} doing, at its {control.describe().split(' · ')[0]}, so {item.id} waits in todo"
        return ""

    @staticmethod
    def _off_refusal(queue: Queue) -> str:
        return f"{queue} is off: nothing starts here"

    def show(self, only: Queue | None) -> str:
        lines = []
        for queue in () if only == HEAVY else (only,) if only else STAGES:
            lines.append(self.head(queue))
            lines += [f"  {state:5} {item.id} {item.priority:9} {item.title}{self._mark(item)}" for state in STATES for item in self.members(queue, state)]
            lines += ["  (empty)"] * (not self.members(queue))
        if only in (None, HEAVY):
            controls = self.build_state().controls
            lines.append(f"{HEAVY} · limit {'none' if controls.limit is None else controls.limit}, {'enforced' if controls.enforce else 'not enforced'}, entrance {controls.entrance or 'open'}")
            lines += [f"  claim {claim.item} {claim.state}" for claim in self.claims()]
        return "\n".join(lines)

    def _mark(self, item: backlog.Item) -> str:
        return "  ◆" * self.is_parent(item) + "  »" * is_small(item) + "  (pushed)" * (PUSHED in item.tags) + "  (waiting on the user)" * is_waiting_on_user(item) + "  (paused)" * is_paused(item)

    def ready(self, queue: Queue) -> list[backlog.Item]:
        return [item for item in self.members(queue, "todo") if not is_held(item) and not self.is_parent(item) and not self.may_start(item, queue)]

    def startable(self, queue: Queue) -> list[backlog.Item]:
        control = self.controls.queues[queue]
        room    = None if control.limit is None else max(control.limit - self.doing(queue), 0)
        return self.ready(queue) if room is None else self.ready(queue)[:room]

    def next(self, queue: Queue) -> str:
        if queue in self.off:
            return self._off_refusal(queue)
        picked = self.startable(queue)
        return "\n".join(f"{item.id} {item.priority} {item.title}{' »' * is_small(item)}" for item in picked) or f"nothing may start in {queue}"

    @locked
    def needs_human(self, ident: str | None, clear: bool) -> str:
        if ident is None:
            return self._needing()
        item = self._find(ident)
        tags = [tag for tag in item.tags if tag != NEEDS] if clear else [*item.tags, NEEDS]
        if (NEEDS in item.tags) == (not clear):
            return f"{item.id}: already {'flagged' if not clear else 'clear'}"
        backlog.set_with_pbl(self.paths.backlog, item, "tags", "--set", " ".join(backlog.order_tags(tags)))
        return f"{item.id}: {'cleared' if clear else 'needs the user'}"

    def _needing(self) -> str:
        held  = [item for item in self.items if item.is_open and is_waiting_on_user(item)]
        rows  = [f"{'-'.join(stage_of(item.tags) or ('no stage',)):17} {item.id} {item.priority:9} {item.title}" for item in sorted(held, key=self._stage_order)]
        return "\n".join(rows) or "nothing is waiting on the user"

    @staticmethod
    def _stage_order(item: backlog.Item) -> tuple[int, int, bool, int, str]:
        stage = stage_of(item.tags)
        return (STAGES.index(stage[0]) if stage else len(STAGES), *sort_key(item))

    @locked
    def move(self, ident: str, target: str, note: str = "") -> str:
        return self._moved(ident, target, note, BY_MOVE)

    def _moved(self, ident: str, target: str, note: str, by: str) -> str:
        done = self._move(ident, target, by)
        return f"{done}\n{self.note(ident, note)}" if note else done

    @locked
    def start(self, ident: str, note: str = "", by: str = BY_STAGE_MOVE) -> str:
        queue = self._at(ident, "todo", "start")
        return self._moved(ident, f"{queue}-doing", note, by)

    @locked
    def finish(self, ident: str, note: str = "", by: str = BY_STAGE_MOVE) -> str:
        queue = self._at(ident, "doing", "pass")
        return self._moved(ident, f"{queue}-done", note, by)

    @locked
    def send_back(self, ident: str, note: str = "", by: str = BY_STAGE_MOVE) -> str:
        queue = self._at(ident, "doing", "fail")
        if queue not in SEND_BACK:
            raise QueueError(f"{self._find(ident).id} is at {queue}, which has nothing to send back to: use pass")
        return self._moved(ident, f"{SEND_BACK[queue]}-todo", note, by)  # _move walks on past an off stage

    def _at(self, ident: str, state: str, word: str) -> Queue:
        item  = self._find(ident)
        stage = stage_of(item.tags)
        if stage is None or stage[1] != state:
            raise QueueError(f"{item.id} is at {'-'.join(stage) if stage else 'no stage'}, not at a {state}: {word} needs it there")
        return stage[0]

    @locked
    def apply_facts(self, due: Sequence[tuple[str, str, str, str]]) -> str:
        # the facts were read outside the lock, so each move is made only if the item is still where they found it, and only as far as its stage admits
        lines: list[str] = []
        for ident, source, target, fact in due:
            fresh = self.reloaded()
            item  = fresh._find(ident)
            queue, state = parse_target(target)
            if "-".join(stage_of(item.tags) or ()) != source or is_held(item) or not fresh.controls.queues[queue].active or (state == "doing" and fresh.may_start(item, queue)):
                continue
            lines.append(fresh._moved(ident, target, f"{BY_SWEEP}: {fact}", BY_SWEEP))
        return "\n".join(lines)

    def catch_up(self) -> list[str]:
        # 093539: with the sweep loop down, a write sets the stages the facts prove itself, and tells coord-code once per outage
        file  = self.paths.out / SWEEP_FILE
        beat  = Heartbeat.from_path(file)
        if not (since := beat.down_since(datetime.now().astimezone())):
            return []
        import _queue_check as queue_check
        done = self.apply_facts(queue_check.Check.from_queues(self.reloaded(), Path(beat.repos or REPOS), ROOT.parent, INSTALLED).due_moves())
        return [*filter(None, done.splitlines()), self._tell_down(file, since)]

    @locked
    def push(self, ident: str, note: str = "") -> str:
        # 093539: a move to the item's own state gives its notice a new key, so settle owes its owner a new mail
        item  = self._find(ident)
        stage = stage_of(item.tags) if item.is_open else None
        if stage is None:
            raise QueueError(f"{item.id} is closed or at no stage: push needs it in a stage")
        if is_held(item):
            raise QueueError(f"{item.id} is held (paused or waiting on the user): clear the hold, then push")
        at = "-".join(stage)
        if stage[1] != "doing" and PUSHED not in item.tags:
            backlog.set_with_pbl(self.paths.backlog, item, "tags", "--set", " ".join(backlog.order_tags([*item.tags, PUSHED])))
        self._log(item, at, at, BY_PUSH)
        why  = self.may_start(item, stage[0]) if stage[1] == "todo" else ""
        done = f"{item.id}: pushed at {at}" + (f"; it can't start yet: {why}" if why else "")
        return f"{done}\n{self.note(ident, f'pushed: {note}')}" if note else done

    def _tell_down(self, file: Path, since: str) -> str:
        down = f"the sweep loop is down since {since}"
        with Lock(self.paths.out / LOCK_FILE):
            beat = Heartbeat.from_path(file)
            if beat.told == beat.time:
                return down
            write_atomically(file, replace(beat, told=beat.time).to_json())
        body = f"Its heartbeat, docs/queues/sweep.json, is from {since}. Until it runs again, each locked write sets the stages facts prove, but nothing redraws the chart or writes check.txt.\n\ncoord-code runs it as a 1m reminder, from arch's root: {LOOP_LINE}"
        if send_mail(LOOP_TOLD, down, body):
            return f"{down}: told {LOOP_TOLD}"
        with Lock(self.paths.out / LOCK_FILE):
            write_atomically(file, replace(Heartbeat.from_path(file), told="").to_json())
        return f"{down}: mail to {LOOP_TOLD} failed; the next write tries again"

    def idle_items(self, now: datetime) -> list[tuple[backlog.Item, Queue, int]]:
        # 102206: every item that may start now, its stage, and the minutes since it reached that todo
        ready = [(item, queue) for queue in STAGES for item in self.startable(queue)]
        since = [max((datetime.fromisoformat(move.time) for move in self.moves.of(item.full_id) if move.target == f"{queue}-todo" and not move.stays), default=datetime.fromtimestamp(item.path.stat().st_mtime).astimezone()) for item, queue in ready]
        return [(item, queue, int((now - at).total_seconds() // 60)) for (item, queue), at in zip(ready, since)]

    def idle(self, now: datetime) -> tuple[int, int | None]:
        # 093539: ready but idle is every item that may start now, and the oldest's minutes since it reached its todo
        found = self.idle_items(now)
        return len(found), (max(minutes for _, _, minutes in found) if found else None)

    @locked
    def set_switch(self, queue: Queue, switch: str, value: str) -> str:
        if switch not in SWITCHES or value not in ("on", "off") or queue not in STAGES:
            raise QueueError(f"a switch is {' or '.join(SWITCHES)}, on or off, for a stage")
        if switch == "active" and value == "off" and queue == STAGES[-1]:
            raise QueueError(f"{queue} is the last stage and cannot be switched off: an item would have nowhere to pass to")
        if switch == "pull" and queue not in PULL_WORK:
            raise QueueError(f"pull is for {' and '.join(PULL_WORK)} only, not {queue}")
        control = self.controls.queues[queue]
        replace(self.controls, queues={**self.controls.queues, queue: replace(control, extra={**control.extra, switch: value == "on"})}).to_path(self.paths.controls)
        moved = self._passed_on(queue) if switch == "active" and value == "off" else []
        return "\n".join([f"{queue} · {switch} {value}", *moved])

    @locked
    def pass_over_off(self) -> str:
        return "\n".join(line for queue in STAGES if queue in self.off for line in self._passed_on(queue, BY_SWEEP))

    def _passed_on(self, queue: Queue, by: str = BY_MOVE) -> list[str]:
        # 054810: what rests in a stage switched off passes on at once; a held item stays, and so does a doing
        waiting = [item.full_id for item in self.reloaded().items if item.is_open and stage_of(item.tags) in ((queue, "todo"), (queue, "done")) and not is_held(item)]
        return [line for ident in waiting if not (fresh := self.reloaded()).is_parent(fresh._find(ident)) for line in fresh._move(ident, f"{queue}-todo", by).splitlines()]

    @property
    def off(self) -> frozenset[Queue]:
        return frozenset(name for name, control in self.controls.queues.items() if not control.active)

    def settle(self) -> list[str]:
        if not any(control.notify or control.advance or control.pull for control in self.controls.queues.values()):
            return []
        lines:  list[str] = []
        queues: Queues    = self
        while line := next((line for item in queues.items if (line := queues._advanced(item))), ""):
            lines.append(line)
            queues = queues.reloaded()
        queues.reloaded()._owe()
        return lines

    def _advanced(self, item: backlog.Item) -> str:
        stage = stage_of(item.tags) if item.is_open else None
        if stage is None or stage[1] != "done" or is_held(item) or self.is_parent(item) or not self.controls.queues[stage[0]].advance:
            return ""
        if (queue := self._next_stage(item, stage[0])) is None:
            return ""
        return self._move(item.full_id, f"{queue}-todo", BY_ADVANCE).splitlines()[0]

    @staticmethod
    def _next_stage(item: backlog.Item, queue: Queue) -> Queue | None:
        if queue in GATES or queue == STAGES[-1]:
            return None
        return following(item, queue)

    def flagged_agents(self) -> list[tuple[str, backlog.Item, Queue]]:
        flagged: dict[str, tuple[backlog.Item, Queue]] = {}
        for item in self.items:
            stage = stage_of(item.tags)
            if stage is None or stage[1] != "doing" or item.status == "done":
                continue
            for move in self.moves.of(item.full_id):
                name = AGENT_NAME.match(move.who)
                if move.by == BY_STAGE_MOVE and name and NUMBERED_ROLE.fullmatch(name[1]):
                    flagged.setdefault(name[1], (item, stage[0]))
        return [(agent, item, queue) for agent, (item, queue) in flagged.items()]

    def flag_agents(self) -> list[str]:
        path  = self.paths.out / FLAGS_FILE
        known = {json.loads(line)["agent"] for line in path.read_text(encoding="utf-8").splitlines() if line} if path.exists() else set()
        lines = []
        for agent, item, queue in self.flagged_agents():
            if agent in known:
                continue
            address = RECIPIENTS[queue]
            body    = f"{agent} is working item {item.id} ({item.title}) in {queue}-doing, tagged {', '.join(item.tags)}. Item agents are named bli-ID-ROLE: find it with list-agents and have it replaced."
            if not send_mail(address, f"{item.id} agent {agent} has no bli- name", body, low=True):
                lines.append(f"{item.id}: mail to {address} failed; the flag for {agent} is still owed")
                continue
            backlog.write_nofollow(path, json.dumps({"agent": agent, "item": item.full_id, "to": address}) + "\n", append=True)
        return lines

    def _owe(self) -> None:
        notices = Notices(self.paths.out / NOTICES_FILE)
        known   = notices.read()
        for notice in self._current():
            if notice.key not in known:
                notices.write(notice)

    def _current(self) -> list[Notice]:
        return [Notice(item.full_id, f"{queue}-{state}", next((move.time for move in reversed(self.moves.of(item.full_id)) if move.target == f"{queue}-{state}"), ""), None, to) for item, queue, state, to in self._notable()]

    def _notable(self) -> list[tuple[backlog.Item, Queue, str, str]]:
        ready = [(item, queue, "todo", to) for queue in STAGES for item in self.startable(queue) if stage_of(item.tags) == (queue, "todo") and (to := self._told(item, queue))]
        gated = [(item, queue, "done", GATE_RECIPIENTS[queue]) for queue in GATE_RECIPIENTS if self.controls.queues[queue].notify for item in self.members(queue, "done") if not is_held(item) and not self.is_parent(item)]
        return ready + gated

    def _told(self, item: backlog.Item, queue: Queue) -> str:
        control = self.controls.queues[queue]
        if control.pull and queue in PULL_WORK and (code := sole_repo(item)):
            return PULL_OVERRIDE.get(code, f"{code}/{PULL_WORK[queue]}")
        return RECIPIENTS[queue] if control.notify else ""

    @locked
    def claim(self, address: str, note: str = "") -> str:
        code, _, name = address.partition("/")
        stages        = [queue for queue, role in PULL_ROLES.items() if re.fullmatch(role, name)]
        own           = ITEM_AGENT.fullmatch(name)
        if own:
            stages = [ITEM_STAGES[own[2]]]
        if not stages or code not in backlog.REPOS:
            raise QueueError(f"{address} can't claim: only CODE/lead-eng, CODE/bli-ID-engineer and CODE/bli-ID-code-reviewer pull")
        refusals = []
        for stage in stages:
            if stage in self.off:
                refusals.append(self._off_refusal(stage))
            elif not self.controls.queues[stage].pull:
                refusals.append(f"pull is off for {stage}")
            elif item := next((each for each in self.ready(stage) if sole_repo(each) == code and (own is None or each.id == own[1])), None):
                return self._take(item, stage, address, note)
        if len(refusals) == len(stages):
            raise QueueError(refusals[0])
        return "nothing to claim"

    def _take(self, item: backlog.Item, stage: Queue, address: str, note: str) -> str:
        return self._moved(item.full_id, f"{stage}-doing", f"claimed by {address}" + (f": {note}" if note else ""), BY_STAGE_MOVE)

    def deliver(self) -> list[str]:
        notices = Notices(self.paths.out / NOTICES_FILE)
        current = {notice.key for notice in self.reloaded()._current()}
        lines   = []
        for notice in notices.owed():
            try:
                if notice.key not in current and notice.sent is None:
                    self._void(notices, notice)
                elif line := self._deliver(notices, notice):
                    lines.append(line)
            except QueueError as error:
                # 095128: the move is already done; only this notice waits (it stays owed and catch-up sends it)
                lines.append(f"the move went through; the notice to {notice.to} is still owed ({error})")
        return lines

    def _void(self, notices: Notices, notice: Notice) -> None:
        with Lock(self.paths.out / LOCK_FILE):
            notices.write(replace(notice, sent=VOID))

    def _deliver(self, notices: Notices, notice: Notice) -> str:
        item = next((each for each in self.items if each.full_id == notice.item), None)
        if item is None:
            return ""
        with Lock(self.paths.out / LOCK_FILE):
            if notice.key not in {each.key for each in notices.owed()}:
                return ""
            notices.write(replace(notice, sent=datetime.now().astimezone().isoformat(timespec="seconds")))
        queue, _, state = notice.at.rpartition("-")
        address         = notice.to
        subject, ask    = self._wording(queue, state, address)
        if any(move.time == notice.moved and move.by == BY_PUSH for move in self.moves.of(item.full_id)):
            subject, ask = f"{subject} (the user pushed it)", f"the user pushed it. {ask}"
        if send_mail(address, f"{item.id} {subject}", f"{item.title} ({item.priority})\n\n{ask}"):
            return f"{item.id}: told {address} ({queue})"
        with Lock(self.paths.out / LOCK_FILE):
            notices.write(notice)
        return f"{item.id}: mail to {address} failed; the notice is still owed"

    @staticmethod
    def _wording(queue: Queue, state: str, address: str) -> tuple[str, str]:
        if state == "done":
            return f"{queue}: ready", "decide it at the gate"
        if address == RECIPIENTS[queue]:
            return f"{queue}: ready", "brief its agent; the agent calls `stage-move start`"
        return f"work waiting in {queue}", "claim it with stage-move --item next"

    def _landed(self, item: backlog.Item, queue: Queue, state: str, old: tuple[Queue, str] | None) -> tuple[Queue, str, list[Queue]]:
        """
        054810: where a move to an off stage really lands: on past it, or back past it when the item is ahead of it
        """
        off = self.off
        if queue not in off:
            return queue, state, []
        if state == "doing" or (state == "done" and old != (queue, "doing")):
            raise QueueError(f"{queue} is off: switch it on with queue-controls first")
        back   = state == "todo" and old is not None and STAGES.index(old[0]) > STAGES.index(queue)
        skipped: list[Queue] = []
        while queue in off:
            skipped.append(queue)
            if (queue := SEND_BACK.get(queue) if back else following(item, queue)) is None:
                raise QueueError(f"{skipped[-1]} is off and has nothing further {'back' if back else 'on'}: switch it on with queue-controls first")
        return queue, "todo", skipped

    def _move(self, ident: str, target: str, by: str = BY_MOVE) -> str:
        queue, state = parse_target(target)
        item         = self._find(ident)
        old          = stage_of(item.tags)
        queue, state, skipped = self._landed(item, queue, state, old)
        new          = f"{queue}-{state}"
        if old and f"{old[0]}-{old[1]}" == new:
            return f"{item.id}: already {new}"
        if state == "doing" and (why := self.may_start(item, queue)):
            raise QueueError(why)
        tags = [tag for tag in item.tags if not stage_of([tag]) and not (tag == PUSHED and state == "doing")] + [new]
        backlog.set_with_pbl(self.paths.backlog, item, "tags", "--set", " ".join(backlog.order_tags(tags)))
        source = f"{old[0]}-{old[1]}" if old else ""
        if state != "todo" and item.status == "todo":
            backlog.set_with_pbl(self.paths.backlog, item, "status", "--set", "doing")
        self._log(item, source, new, by)
        done = f"{item.id}: {source or 'no stage'} → {new}" + self._sync_parent(item, (queue, state), by)
        if skipped:
            done += f"\n{self.note(item.full_id, f'passed through {', '.join(skipped)} (off)')}"
        if new == "design-todo" and (passed := item.passed_designs):
            return f"{done}\nwarning: {item.id}'s Plan names a design that passed review ({', '.join(passed)}); it may belong at review-design-done"
        return done

    @locked
    def size(self, ident: str, size: str, note: str = "") -> str:
        if size not in SIZES:
            raise QueueError(f"a size is {' or '.join(SIZES)}")
        item = self._find(ident)
        if is_small(item) == (size == "small"):
            return f"{item.id}: already {size}"
        tags = [*item.tags, backlog.SMALL] if size == "small" else [tag for tag in item.tags if tag != backlog.SMALL]
        backlog.set_with_pbl(self.paths.backlog, item, "tags", "--set", " ".join(backlog.order_tags(tags)) or "-")
        if note:
            self.note(ident, f"{size}: {note}")
        return f"{item.id}: {size}"

    @locked
    def close(self, ident: str) -> str:
        return self._finish(ident, "done", "closed")

    @locked
    def drop(self, ident: str) -> str:
        return self._finish(ident, "dropped", "dropped")

    def _finish(self, ident: str, status: str, target: str) -> str:
        item = self._find(ident)
        if not item.is_open:
            raise QueueError(f"{item.id} is already {item.status}")
        old  = stage_of(item.tags)
        # the user, 2026-12-11 20:46: a finished item carries no untried mark
        tags = [tag for tag in item.tags if not stage_of([tag]) and tag != UNTRIED]
        backlog.set_with_pbl(self.paths.backlog, item, "tags", "--set", " ".join(backlog.order_tags(tags)) or "-")
        backlog.set_with_pbl(self.paths.backlog, item, "status", "--set", status)
        self._log(item, f"{old[0]}-{old[1]}" if old else "", target)
        closed = self._close_parent(item, status)
        return f"{item.id}: {target}" + (closed or self._sync_parent(item, None))

    def parent_of(self, item: backlog.Item) -> backlog.Item | None:
        wanted = next((tag.removeprefix(PARENT) for tag in item.tags if tag.startswith(PARENT)), None)
        return next((each for each in self.items if each.id == wanted), None) if wanted else None

    def children_of(self, parent: backlog.Item) -> list[backlog.Item]:
        return [each for each in self.items if each.is_open and f"{PARENT}{parent.id}" in each.tags]

    def is_parent(self, item: backlog.Item) -> bool:
        return bool(self.children_of(item))

    def least_advanced(self, parent: backlog.Item, changed: dict[str, tuple[Queue, str] | None] | None = None) -> tuple[Queue, str] | None:
        changed = changed or {}
        stages  = [stage for each in self.children_of(parent) if (stage := changed[each.full_id] if each.full_id in changed else stage_of(each.tags))]
        if (own := stage_of(parent.tags)) and self.unfiled_repos(parent):
            stages.append(own)
        return earliest(stages)

    def unfiled_repos(self, parent: backlog.Item) -> list[str]:
        # 110047: a repo tag with no child, open or closed, is work still to file; arch is the parent's own home and `all` names no repo
        filed = {tag for each in self.items if f"{PARENT}{parent.id}" in each.tags for tag in each.tags}
        return [tag for tag in parent.tags if tag in backlog.REPOS and tag not in ("arch", "all") and tag not in filed]

    def _sync_parent(self, child: backlog.Item, new: tuple[Queue, str] | None, by: str = BY_MOVE) -> str:
        parent = self.parent_of(child)
        if parent is None or not parent.is_open:
            return ""
        want, have = self.least_advanced(parent, {child.full_id: new}), stage_of(parent.tags)
        if want is None or want == have:
            return ""
        tags = [tag for tag in parent.tags if not stage_of([tag])] + [f"{want[0]}-{want[1]}"]
        backlog.set_with_pbl(self.paths.backlog, parent, "tags", "--set", " ".join(backlog.order_tags(tags)))
        if want[1] != "todo" and parent.status == "todo":
            backlog.set_with_pbl(self.paths.backlog, parent, "status", "--set", "doing")
        self._log(parent, f"{have[0]}-{have[1]}" if have else "", f"{want[0]}-{want[1]}", by)
        return f"\n{parent.id}: {have[0] + '-' + have[1] if have else 'no stage'} → {want[0]}-{want[1]} (its least advanced child)"

    def _close_parent(self, child: backlog.Item, final: str) -> str:
        parent = self.parent_of(child)
        if parent is None or not parent.is_open:
            return ""
        others = [each for each in self.items if each.full_id != child.full_id and f"{PARENT}{parent.id}" in each.tags]
        if any(each.is_open for each in others) or self.unfiled_repos(parent):
            return ""
        again = self.reloaded()
        if final == "dropped" and all(each.status == "dropped" for each in others):
            return "\n" + again.drop(parent.id)
        return "\n" + again.close(parent.id)

    @locked
    def split(self, ident: str, repos: Sequence[str]) -> str:
        parent = self._find(ident)
        if bad := [repo for repo in repos if repo not in backlog.REPOS] or ([] if repos else ["(none)"]):
            raise QueueError(f"split needs repo tags from {', '.join(backlog.REPOS)}, not {' '.join(bad)}")
        kinds  = [tag for tag in parent.tags if tag in backlog.KINDS]
        lines  = []
        have   = {tag for each in self.items if f"{PARENT}{parent.id}" in each.tags for tag in each.tags if tag in backlog.REPOS}
        for repo in repos:
            if repo in have:
                lines.append(f"{repo}: already has a child, skipped")
                continue
            tags  = " ".join(backlog.order_tags([*kinds, repo, f"{PARENT}{parent.id}", "code-todo"]))
            path  = self._file_child(f"{parent.title} ({repo})", parent.priority, tags)
            append_plan(path, f"Parent: [{parent.id}]({os.path.relpath(parent.path, path.parent)})")
            append_plan(parent.path, f"Child ({repo}): [{path.name[8:14]}]({os.path.relpath(path, parent.path.parent)})")
            lines.append(f"{path.name[8:14]}: {repo}, code-todo")
        made = len(repos) - len(have & set(repos))
        old  = stage_of(parent.tags)
        want = earliest([*(stage for each in self.children_of(parent) if (stage := stage_of(each.tags))), *[("code", "todo")] * bool(made)]) or old
        if want != old and want:
            tags = [tag for tag in parent.tags if not stage_of([tag])] + [f"{want[0]}-{want[1]}"]
            backlog.set_with_pbl(self.paths.backlog, parent, "tags", "--set", " ".join(backlog.order_tags(tags)))
        if want[1] != "todo" and parent.status == "todo":
            backlog.set_with_pbl(self.paths.backlog, parent, "status", "--set", "doing")
        self._log(parent, f"{old[0]}-{old[1]}" if old else "", "split")
        return "\n".join([f"{parent.id}: split into {made} children, at {'-'.join(want) if want else 'no stage'} (its least advanced child's stage)", *lines])

    def _file_child(self, title: str, priority: str, tags: str) -> Path:
        return backlog.file_with_pbl(self.paths.backlog, "--title", title, "--slug", "-", "--priority", priority, "--tags", tags)

    def _log(self, item: backlog.Item, source: str, target: str, by: str = BY_MOVE) -> None:
        self.moves.append(Move(datetime.now().astimezone().isoformat(timespec="seconds"), item.full_id, source, target, os.environ.get("MICA_AGENT", "unknown"), by))

    @locked
    def set_control(self, queue: Queue, entrance: str | None = None, limit: str | None = None) -> str:
        if queue == HEAVY:
            raise QueueError("the heavy pool's limit is set with queue-controls, and its claims belong to build-queue: queues.py only reads them")
        controls = self.controls.changed(queue, entrance, limit)
        self.paths.controls.parent.mkdir(parents=True, exist_ok=True)
        controls.to_path(self.paths.controls)
        return f"{queue} · {controls.queues[queue].describe()}"

    @locked
    def migrate_heavy(self) -> str:
        if self.controls.pool:
            raise QueueError(f"{self.paths.controls} already has [{HEAVY}]: nothing to migrate")
        old = self.paths.build_controls
        if old is None or not old.is_file():
            raise QueueError(f"no build-queue.toml at {old}: nothing to migrate")
        found = build_state.BuildControls.from_path(old)
        pool  = Control(open_for_entrance(found.entrance), found.limit, {"enforce": found.enforce})
        replace(self.controls, pool=pool).to_path(self.paths.controls)
        return f"{HEAVY} · {pool.describe()}, {'enforced' if found.enforce else 'not enforced'}, copied from {old}"

    def closed_lately(self) -> list[backlog.Item]:
        since  = datetime.now().astimezone() - DONE_FOR
        logged = self.moves.closed_at()
        return sorted((item for item in self.items if item.status == "done" and self._closed_when(item, logged) >= since), key=sort_key)

    @staticmethod
    def _closed_when(item: backlog.Item, logged: dict[str, datetime]) -> datetime:
        return logged.get(item.full_id) or datetime.fromtimestamp(item.path.stat().st_mtime).astimezone()

    def redraw(self, heat: int | None = HEAT_UNREAD) -> str:
        return self.reloaded().draw(heat)

    def draw_build_chart(self, heat: int | None = HEAT_UNREAD) -> str:
        if heat == HEAT_UNREAD:
            heat = build_state.read_heat()
        now   = datetime.now().astimezone()
        chart = build_chart.BuildChart.from_state(self.build_state(heat), now.strftime("%Y-%m-%d %H:%M%:z"), now.timestamp(), REPO_COLORS, PRIORITY_COLORS)
        self.paths.out.mkdir(parents=True, exist_ok=True)
        write_atomically(self.paths.out / BUILD_CHART_FILE, chart.to_svg())
        render_png(self.paths.out / BUILD_CHART_FILE)
        return f"wrote {self.paths.out / BUILD_CHART_FILE}"

    def draw(self, heat: int | None = HEAT_UNREAD) -> str:
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M%:z")
        file  = self.paths.out / SNAPSHOT_FILE
        self.paths.out.mkdir(parents=True, exist_ok=True)
        write_atomically(file, json.dumps(Snapshot.from_queues(self, stamp).to_json(), indent=1, ensure_ascii=False) + "\n")
        drawn = Snapshot.from_path(file)
        write_atomically(self.paths.out / "backlog-board.html", Board.from_snapshot(drawn).to_html())
        write_atomically(self.paths.out / "backlog-queues.svg", writer_comment() + Chart.from_snapshot(drawn).to_svg())
        render_png(self.paths.out / "backlog-queues.svg")
        self.draw_build_chart(heat)
        return f"wrote {file}, then {self.paths.out / 'backlog-board.html'}, {self.paths.out / 'backlog-queues.svg'} and {self.paths.out / BUILD_CHART_FILE}"

    def item_work(self, ident: str, repos: Path) -> str:
        import _queue_work as queue_work
        item  = self._find(ident)
        moves = [(datetime.fromisoformat(move.time), move.source, move.target) for move in self.moves.of(item.full_id)]
        work  = [*queue_work.commits(repos, item.id), *queue_work.held_slots(self.paths.builds.parent / "slots.jsonl", item.id)]
        return queue_work.report(f"{item.id} {item.title}", moves, lambda tag: stage_of([tag]), work, datetime.now().astimezone())

    def snapshot(self) -> str:
        self.redraw()
        file = self.paths.out / SNAPSHOT_FILE
        return Snapshot.from_path(file).summary(file)

    def migrate(self, dry_run: bool) -> str:
        notes: list[str] = []
        if "immediate" not in self._index_priorities():
            if not dry_run:
                raise QueueError("_index.md's priorities lack immediate: add it first, then migrate")
            notes.append("needs: _index.md's priorities lack immediate")
        for item in (item for item in self.items if item.is_open and (item.wave != "none" or not stage_of(item.tags) or item.status == "waiting")):
            queue, state, waits = (*stage_of(item.tags), False) if stage_of(item.tags) and item.wave == "none" else Migration.target(item)
            flagged      = waits or item.status == "waiting"
            keep         = [tag for tag in item.tags if tag not in backlog.WAVES and not backlog.stage_parts(tag) and not stage_of([tag])]
            tags         = backlog.order_tags([*keep, f"{queue}-{state}", *[NEEDS] * flagged])
            immediate    = item.wave == "immediate"
            notes.append(f"{item.id}: {item.wave} → {queue}-{state}{', priority immediate' * immediate}{', needs-human' * flagged}")
            if item.wave in ("uber", "later") and item.priority in ("top", "high"):
                notes.append(f"  the user: {item.id} is {item.priority} in {item.wave}; it would now start ahead of next items")
            if not dry_run:
                if immediate:
                    backlog.set_with_pbl(self.paths.backlog, item, "priority", "--set", "immediate")
                backlog.set_with_pbl(self.paths.backlog, item, "tags", "--set", " ".join(tags))
                if wanted := Migration.status_for(item.status, state):
                    backlog.set_with_pbl(self.paths.backlog, item, "status", "--set", wanted)
        notes += self._file_standing(dry_run)
        notes.append("closed items keep their wave tags, as history")
        return "\n".join(notes)

    def _file_standing(self, dry_run: bool) -> list[str]:
        if any(item.title == STANDING for item in self.items):
            return []
        if not dry_run:
            backlog.file_with_pbl(self.paths.backlog, "--title", STANDING, "--slug", "-", "--priority", "low", "--tags", "imp arch test-todo")
        return [f"standing item: {STANDING}, test-todo, priority low"]

    def _index_priorities(self) -> list[str]:
        index = self.paths.backlog / "_index.md"
        found = PRIORITY_LINE.search(index.read_text(encoding="utf-8")) if index.exists() else None
        return [name.strip() for name in found.group(1).split(",")] if found else []

    def _find(self, ident: str) -> backlog.Item:
        match [item for item in self.items if item.matches(ident) or Path(ident).resolve() == item.path.resolve()]:
            case [one]: return one
            case []:    raise QueueError(f"no item {ident}")
            case many:  raise QueueError(f"{ident} matches more than one item: {', '.join(item.full_id for item in many)}; use the 14-digit id")

    def note(self, ident: str, text: str) -> str:
        """
        095128: a note takes the item's own lock, never the queue lock, so it waits for no move.
        """
        item  = self._find(ident)
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M%:z")
        append_plan(item.path, f"{stamp}: {text}")
        return f"{item.id}: noted; {item.path.name} sha={hashlib.sha256(item.path.read_bytes()).hexdigest()[:12]}"


class Migration:
    OLD_ORDER: tuple[str, ...] = backlog.STAGES

    @staticmethod
    def status_for(status: str, state: str) -> str:
        """
        The status an item takes: waiting goes, and status follows the first doing.
        """
        match status, state:
            case "waiting", "todo": return "todo"
            case "waiting", _:      return "doing"
            case "todo", "todo":    return ""
            case "todo", _:         return "doing"
        return ""

    @classmethod
    def target(cls, item: backlog.Item) -> tuple[Queue, str, bool]:
        match item.wave:
            case "immediate" | "now": return cls._from_old_tags(item)
            case "next":              return cls._for_next(item)
        return "analyse", "todo", False

    @classmethod
    def _from_old_tags(cls, item: backlog.Item) -> tuple[Queue, str, bool]:
        found = {name: state for tag in item.tags if (parts := backlog.stage_parts(tag)) for name, state in [parts]}
        if not found:
            return "design", "todo", False
        for name in (name for name in cls.OLD_ORDER if name in found):
            if (state := found[name]) != "done":
                if name == "design" and item.designs and not all(item.review_of(design) == "passed" for design in item.designs):
                    return "review-design", "todo", False
                return OLD_TO_NEW[name], state, False
        return "publish", "done", True

    @staticmethod
    def _for_next(item: backlog.Item) -> tuple[Queue, str, bool]:
        if not item.designs:
            return "analyse", "todo", False
        if all(item.review_of(design) == "passed" for design in item.designs):
            return "review-design", "done", True
        return "review-design", "todo", False


@dataclass(frozen=True)
class Entry:
    id:       str
    full_id:  str
    title:    str
    priority: Priority
    status:   str
    repo:     str
    repos:    tuple[str, ...]
    stage:    Queue | None
    state:    str | None
    file:     str
    parent:   str | None              = None
    reasons:  tuple[str, ...]         = ()
    marks:    tuple[tuple[str, str], ...] = ()
    parts:    tuple[str, ...]         = ()

    @classmethod
    def from_item(cls, item: backlog.Item, queues: Queues, reasons: tuple[str, ...], claims: list[Claim]) -> Self:
        stage  = stage_of(item.tags)
        parent = queues.parent_of(item)
        marks  = [("↩", f"back from {backs[-1].source.rsplit('-', 1)[0]} · round {len(backs) + 1}")] if (backs := queues.moves.backs(item.full_id)) else []
        marks += [("»", "small: lighter path")] * is_small(item)
        parts  = tuple(f"{each.id} {' '.join(each_stage)}" for each in queues.children_of(item) if (each_stage := stage_of(each.tags)))
        marks += [("◆", f"parent: {', '.join(parts)}")] * bool(parts)
        marks += [("⚙", "build waiting" if claim.state == "waiting" else "build") for claim in claims if claim.item in (item.id, item.full_id)]
        return cls(
            item.id, item.full_id, item.title, item.priority, item.status, repo_of(item), tuple(tag for tag in item.tags if tag in backlog.REPOS),
            stage[0] if stage else None, stage[1] if stage else None, item.path.name, parent.full_id if parent else None, reasons, tuple(marks), parts,
        )

    @classmethod
    def from_json(cls, data: dict[str, object]) -> Self:
        fields = {key.replace("-", "_"): value for key, value in data.items()}
        return cls(**{**fields, "repos": tuple(fields["repos"]), "reasons": tuple(fields["reasons"]), "marks": tuple(tuple(mark) for mark in fields["marks"]), "parts": tuple(fields.get("parts", ()))})  # type: ignore[arg-type]

    def to_json(self) -> dict[str, object]:
        return {key.replace("_", "-"): list(map(list, value)) if key == "marks" else list(value) if isinstance(value, tuple) else value for key, value in self.__dict__.items()}

    @property
    def is_flagged(self) -> bool:
        return ON_USER in self.reasons

    @property
    def is_paused(self) -> bool:
        return PAUSED in self.reasons

    @property
    def is_held(self) -> bool:
        return self.is_flagged or self.is_paused

    @property
    def label(self) -> str:
        return f"{self.stage} {self.state}".replace("todo", "to do") if self.stage else "no stage"

    @property
    def first_reason(self) -> str:
        return next((reason for reason in FIRST_REASON if reason in self.reasons), "")


@dataclass(frozen=True)
class StageView:
    name:     Queue
    open_for: str
    limit:    int | None
    gate:     str | None
    note:     str
    states:   dict[str, tuple[str, ...]]
    active:   bool = True

    @classmethod
    def from_json(cls, data: dict[str, object]) -> Self:
        return cls(str(data["name"]), str(data["open-for"]), data["limit"], data["gate"], str(data["note"]), {state: tuple(data[state]) for state in STATES}, data.get("active") is not False)  # type: ignore[arg-type]

    def to_json(self) -> dict[str, object]:
        return {"name": self.name, "open-for": self.open_for, "limit": self.limit, "gate": self.gate, "note": self.note, "active": self.active, **{state: list(ids) for state, ids in self.states.items()}}


@dataclass(frozen=True)
class BuildView:
    item:  str
    state: str
    repo:  str


@dataclass(frozen=True)
class Snapshot:
    stamp:   str
    stages:  tuple[StageView, ...]
    items:   dict[str, Entry]
    flagged: tuple[str, ...]
    closed:  tuple[str, ...]
    builds:  tuple[BuildView, ...]
    pulse:   str = ""

    @classmethod
    def from_queues(cls, queues: Queues, stamp: str) -> Self:
        claims  = queues.claims()
        running = {number for claim in claims if claim.state != "waiting" for number in claim.named}
        queued  = {number for claim in claims if claim.state == "waiting" for number in claim.named}
        below   = queues.below_gate()
        resumed = queues.resumed_past_gate()
        stages  = tuple(StageView(queue, (control := queues.controls.queues[queue]).open_for, control.limit, control.short_gate, cls._note(control), {state: tuple(item.full_id for item in queues.members(queue, state)) for state in STATES}, control.active) for queue in STAGES)
        flagged = sorted((item for item in queues.items if item.is_open and is_waiting_on_user(item)), key=sort_key)
        lately  = queues.closed_lately()
        shown   = {item.full_id: item for item in (*(item for queue in STAGES for item in queues.members(queue)), *flagged, *lately)}
        shown  |= {parent.full_id: parent for item in list(shown.values()) if (parent := queues.parent_of(item))}
        reasons = lambda item: cls._reasons(item, item.full_id in below, item.full_id in resumed, {item.id, item.full_id}, running, queued)
        items   = {full_id: Entry.from_item(item, queues, reasons(item), claims) for full_id, item in sorted(shown.items())}
        builds  = tuple(BuildView(claim.item, claim.state, queues.claim_repo(claim)) for claim in claims)
        return cls(stamp, stages, items, tuple(item.full_id for item in flagged), tuple(item.full_id for item in lately), builds, cls._pulse(queues, claims))

    @staticmethod
    def _pulse(queues: Queues, claims: list[Claim]) -> str:
        # 093539: one line to glance at; ready but idle 0 means everything goes as fast as it can
        now          = datetime.now().astimezone()
        idle, oldest = queues.idle(now)
        limit        = queues.build_state().controls.limit
        held         = sum(claim.state != "waiting" for claim in claims)
        ready        = f"ready but idle: {idle}" + (f" (oldest {oldest} min)" if idle else "")
        builds       = f"builds: held {held}" + (", no limit" if limit is None else f" of {limit}") + f", waiting {len(claims) - held}"
        return f"data as of {now:%H:%M} · {ready} · {builds}"

    @staticmethod
    def _reasons(item: backlog.Item, below: bool, resumed: bool, names: set[str], running: set[str], queued: set[str]) -> tuple[str, ...]:
        stage    = stage_of(item.tags) if item.is_open else None
        stage    = stage if stage and stage[0] in BUILD_STAGES else None
        building = bool(stage and names & running)
        waits    = bool(stage and not building and not is_held(item) and names & queued)
        breach   = column_breach(item, below)
        return (*[ON_USER] * is_waiting_on_user(item), *[PAUSED] * is_paused(item), *[BELOW] * below, *[RESUMED] * resumed, *[BUILDING] * building, *[TEST_WAIT if stage and stage[0] == "test" else BUILD_WAIT] * waits, *(breach[:1] if breach else ()))

    @staticmethod
    def _note(control: Control) -> str:
        return "off · " * (not control.active) + (control.short_gate or FULLY_OPEN) + (f" · limit {control.limit}" if control.limit is not None else "")

    @classmethod
    def from_path(cls, path: Path) -> Self:
        return cls.from_json(json.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def from_json(cls, data: dict[str, object]) -> Self:
        return cls(
            str(data["stamp"]),
            tuple(StageView.from_json(stage) for stage in data["stages"]),  # type: ignore[attr-defined]
            {full_id: Entry.from_json(entry) for full_id, entry in data["items"].items()},  # type: ignore[attr-defined]
            tuple(data["waiting-on-user"]),  # type: ignore[arg-type]
            tuple(data["closed-last-day"]),  # type: ignore[arg-type]
            tuple(BuildView(**build) for build in data["builds"]),  # type: ignore[attr-defined]
            str(data.get("pulse", "")),
        )

    def to_json(self) -> dict[str, object]:
        return {
            "stamp":            self.stamp,
            "reasons":          [ON_USER, PAUSED, BELOW, RESUMED, BUILDING, BUILD_WAIT, TEST_WAIT, *BREACHES],
            "stages":           [stage.to_json() for stage in self.stages],
            "waiting-on-user": list(self.flagged),
            "closed-last-day":  list(self.closed),
            "builds":           [build.__dict__ for build in self.builds],
            "pulse":            self.pulse,
            "items":            {full_id: entry.to_json() for full_id, entry in self.items.items()},
        }

    def stage(self, name: Queue) -> StageView:
        return next(stage for stage in self.stages if stage.name == name)

    def entries(self, ids: Sequence[str]) -> list[Entry]:
        return [self.items[full_id] for full_id in ids]

    def summary(self, file: Path) -> str:
        lines = [f"as of {self.stamp}, from {file}"]
        lines += [f"{stage.name:<16} " + " · ".join(self._state_summary(stage, state) for state in STATES) for stage in self.stages]
        lines += ["builds: " + (", ".join(f"{build.item} {'waiting' if build.state == 'waiting' else 'building'}" for build in self.builds) or "none")]
        breaks = Counter(reason for entry in self.items.values() for reason in entry.reasons if reason in BREACHES)
        lines += [f"in the wrong column: {', '.join(f'{breaks[reason]} {reason}' for reason in BREACHES if breaks[reason])}: queues.py check"] if breaks else []
        return "\n".join(lines)

    def _state_summary(self, stage: StageView, state: str) -> str:
        entries = [entry for entry in self.entries(stage.states[state]) if not entry.parts]
        counts  = Counter(entry.first_reason for entry in entries)
        parts   = [f"{counts[reason]} {reason or FREE_WORDS[state]}" for reason in ("", *FIRST_REASON) if counts[reason]]
        return f"{'to do' if state == 'todo' else state} {len(entries)}" + (f" ({', '.join(parts)})" if parts else "")


@dataclass(frozen=True)
class Board:
    stamp:   str
    legend:  tuple[str, ...]
    waiting: tuple[Count, tuple[str, ...]]
    columns: tuple[tuple[str, str, tuple[tuple[Count, str], ...]], ...]
    closed:  str
    builds:  tuple[str, ...]
    panels:  tuple[str, ...] = ()

    @classmethod
    def from_queues(cls, queues: Queues, stamp: str) -> Self:
        return cls.from_snapshot(Snapshot.from_queues(queues, stamp))

    @classmethod
    def from_snapshot(cls, snap: Snapshot) -> Self:
        columns = tuple((stage.name, stage.note, tuple((len(stage.states[state]), cls._cards(snap, stage, state)) for state in STATES)) for stage in snap.stages)
        flagged = snap.entries(snap.flagged)
        builds  = tuple(cls._build(build) for build in snap.builds)
        panels  = tuple(cls._panel(entry) for _, entry in sorted(snap.items.items()))
        present = {entry.repo for entry in snap.items.values()} | {build.repo for build in snap.builds}
        legend  = tuple(repo for repo in (*REPO_COLORS, SEVERAL) if repo in present)
        return cls(snap.stamp, legend, (len(flagged), cls._strip(flagged, snap)), columns, cls._chips(snap.entries(snap.closed), snap), builds, panels)

    @staticmethod
    def _color(repo: str) -> str:
        return REPO_COLORS.get(repo, "#8e8e93")

    @classmethod
    def _strip(cls, entries: list[Entry], snap: Snapshot) -> tuple[str, ...]:
        order  = [f"{queue} {state}".replace("todo", "to do") for queue in STAGES for state in STATES]
        labels = sorted({entry.label for entry in entries}, key=lambda label: order.index(label) if label in order else len(order))
        return tuple(f'<div class="row"><h3>{html.escape(label)}</h3>{cls._chips([entry for entry in entries if entry.label == label], snap)}</div>' for label in labels)

    @classmethod
    def _cards(cls, snap: Snapshot, stage: StageView, state: str) -> str:
        entries = snap.entries(stage.states[state])
        if state != "todo" or not stage.gate:
            return cls._chips(entries, snap)
        above = [entry for entry in entries if BELOW not in entry.reasons]
        below = [entry for entry in entries if BELOW in entry.reasons]
        return cls._chips(above, snap) + (f'<div class="gate">+{len(below)} below the gate</div>{cls._chips(below, snap)}' if below else "")

    @classmethod
    def _chips(cls, entries: list[Entry], snap: Snapshot) -> str:
        groups: dict[str, list[str]] = {}
        for entry in entries:
            parent = snap.items.get(entry.parent) if entry.parent else None
            groups.setdefault(cls._chip(parent) if parent else "", []).append(cls._chip(entry))
        return '<div class="chips">' + "".join((f'<span class="group">{head}{"".join(chips)}</span>' if head else "".join(chips)) for head, chips in groups.items()) + "</div>"

    @classmethod
    def _build(cls, build: BuildView) -> str:
        return f'<div class="row"><span class="chip" style="--repo:{cls._color(build.repo)}">{html.escape(build.item)}</span><span class="note">{"waiting" if build.state == "waiting" else "building"}</span></div>'

    @classmethod
    def _chip(cls, entry: Entry) -> str:
        look  = " waiting" * entry.is_flagged + " held" * entry.is_paused
        marks = "".join(f'<small class="{"back" if sign == "↩" else "mark"}">{sign}</small>' for sign, _ in entry.marks)
        return f'<a class="chip{look}" style="--repo:{cls._color(entry.repo)}" href="#i{entry.full_id}" title="{html.escape(entry.title, quote=True)}">{entry.id}{marks}</a>'

    @classmethod
    def _panel(cls, entry: Entry) -> str:
        repos = " ".join(f'<span class="repo" style="color:{cls._color(tag)}">{tag}</span>' for tag in entry.repos)
        words = [ON_USER] * entry.is_flagged + [PAUSED] * entry.is_paused + [text for _, text in entry.marks]
        where = entry.label if entry.stage else entry.status
        return (
            f'<div class="info" id="i{entry.full_id}"><b>{entry.id}</b> {html.escape(entry.title)}<br>'
            f'<span class="p">{entry.priority}</span> · {html.escape(where)} {repos}'
            f'{"<br>" + html.escape(" · ".join(words)) if words else ""}<br>'
            f'<a href="../product-backlog/{entry.file}">open the item</a> · <a href="#">close</a></div>'
        )

    def to_html(self) -> str:
        head   = f'<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Backlog board</title><style>{BOARD_CSS}</style>'
        top    = f'<header><h1>Backlog board</h1><span class="stamp">as of {html.escape(self.stamp)}</span></header>'
        legend = "".join(f'<span><i style="background:{self._color(repo)}"></i>{html.escape(repo)}</span>' for repo in self.legend)
        marks  = '<span><b class="ring"></b>waiting on the user</span><span><b class="faded"></b>paused</span><span><b class="dash"></b>gate</span><span><b>»</b>small: lighter path</span>'
        count, rows = self.waiting
        strip  = f'<section class="strip"><h2>Waiting on the user <span class="stamp">{count}</span></h2>{"".join(rows)}</section>'
        labels = {"todo": "to do", "doing": "doing", "done": "done"}
        stages = "".join(
            f'<section class="stage{" review" * name.startswith("review-")}"><h2>{html.escape(name.replace("-", " "))}</h2><p class="note">{html.escape(note)}</p>'
            + "".join(f'<h3><i style="background:{Chart.FILLS[state]}"></i>{labels[state]} <span>{count}</span></h3>{cards}' for state, (count, cards) in zip(STATES, states))
            + "</section>"
            for name, note, states in self.columns
        )
        closed = f'<section class="stage"><h2>closed · last day</h2>{self.closed}</section>'
        build  = f'<section class="stage"><h2>build</h2>{"".join(self.builds)}</section>'
        return f'<!doctype html><html><head>{head}</head><body>{top}<div class="legend">{legend}{marks}</div>{strip}<main>{stages}{closed}{build}</main>{"".join(self.panels)}</body></html>\n'


BOARD_CSS = (
    "body{background:#1c1c1e;color:#f2f2f7;font:13px -apple-system,Helvetica,Arial,sans-serif;margin:16px}"
    "header{display:flex;gap:4px 12px;align-items:baseline;justify-content:space-between}h1{font-size:20px;font-weight:600;margin:0}.stamp{color:#8e8e93;font-size:12px}"
    ".legend{display:flex;flex-wrap:wrap;gap:4px 14px;margin:10px 0 14px;color:#aeaeb2;font-size:12px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}"
    ".legend b{display:inline-block;width:18px;height:12px;border-radius:3px;margin-right:5px;vertical-align:-2px;background:#3a3a3c}.legend .ring{position:relative}"
    '.legend .ring::after{content:"";position:absolute;top:-2px;right:-2px;width:6px;height:6px;border-radius:50%;background:#f2f2f7}.legend .faded{background:#636366}'
    ".legend .dash{height:0;background:none;border-top:2px dashed #ff9f0a;vertical-align:3px}"
    ".strip{background:#2c2c2e;border-radius:10px;padding:10px 12px;margin-bottom:14px}.strip h2{margin-bottom:6px}.row{display:flex;gap:10px;align-items:flex-start;margin:4px 0}"
    ".row h3{width:120px;flex:none;margin:3px 0}.row .chips{flex:1;min-width:0}"
    "@media (max-width:600px){body{margin:10px}.row{display:block}.row h3{width:auto}header{flex-wrap:wrap}}"
    "main{display:flex;gap:10px;overflow-x:auto;align-items:flex-start}"
    "section.stage{flex:none;width:176px;background:#2c2c2e;border-radius:10px;padding:10px}section.review{width:132px;margin-left:-4px}"
    "h2{font-size:14px;font-weight:600;margin:0}.note{color:#8e8e93;font-size:11px;margin:2px 0 8px}"
    "h3{font-size:11px;font-weight:500;color:#aeaeb2;margin:10px 0 5px}h3 i{display:inline-block;width:12px;height:3px;border-radius:1px;margin-right:6px;vertical-align:3px}h3 span{color:#8e8e93}"
    ".chips{display:flex;flex-wrap:wrap;gap:4px}"
    ".chip{background:#3a3a3c;color:#f2f2f7;border-radius:4px;padding:2px 5px 2px 7px;font:11px ui-monospace,Menlo,monospace;text-decoration:none;box-shadow:inset 3px 0 0 var(--repo);position:relative}"
    '.chip.waiting::after{content:"";position:absolute;top:-2px;right:-2px;width:6px;height:6px;border-radius:50%;background:#f2f2f7;box-shadow:0 0 0 1.5px #1c1c1e}.chip.held{background:#636366;box-shadow:inset 3px 0 0 color-mix(in srgb,var(--repo) 45%,#fff)}.strip .chip.waiting::after{display:none}'
    ".gate{border-top:2px dashed #ff9f0a;color:#ff9f0a;font-size:11px;margin:8px 0 5px;padding-top:3px}"
    ".group{display:flex;flex-wrap:wrap;gap:4px;width:100%;border-left:3px solid #636366;padding-left:4px}small{font-size:9px;margin-left:2px}.p{color:#98989d}.back{color:#ff453a}"
    ".info{display:none;position:fixed;bottom:12px;left:12px;right:12px;background:#3a3a3c;border:1px solid #636366;border-radius:6px;padding:10px;font-size:14px}.info:target{display:block}.info a{color:#0a84ff}"
)


def repo_of(item: backlog.Item) -> str:
    repos = [tag for tag in item.tags if tag in backlog.REPOS]
    return repos[0] if len(repos) == 1 and repos[0] in REPO_COLORS else SEVERAL


@dataclass(frozen=True)
class Column:
    name:   str
    counts: tuple[Counter[str], ...]
    gate:   str | None
    below:  Counter[str] = field(default_factory=Counter)
    held:   tuple[Counter[str], ...] = (Counter(), Counter(), Counter())
    resumed:  Counter[str] = field(default_factory=Counter)
    limit:    int | None = None
    active:   bool = True

    @property
    def entrance_words(self) -> list[str]:
        if not self.active:
            return ["off"]
        gate  = self.gate or ""
        words = gate.removesuffix(" +") + " and above" if gate.endswith(" +") else gate + " only" * (gate == "immediate")
        return [*[words] * bool(gate), *[f"limit {self.limit}"] * (self.limit is not None)]

    @property
    def total(self) -> Count:
        return sum(sum(counter.values()) for counter in (*self.counts, *self.held, self.below))

    @property
    def admitted(self) -> Count:
        return self.total - sum(self.below.values())


@dataclass(frozen=True)
class Chart:
    stamp:    str
    columns:  tuple[Column, ...]
    pulse:    str = ""

    PLOT:    ClassVar[int]      = 400
    ROOT:    ClassVar[int]      = 428
    CANVAS:  ClassVar[int]      = 486
    TOP:     ClassVar[int]      = 100
    STEP:    ClassVar[int]      = 10
    BRACKET: ClassVar[int]      = 26
    WIDTH:   ClassVar[int]      = 14
    SLICE:   ClassVar[int]      = 12
    GAP:     ClassVar[int]      = 10
    EDGE:    ClassVar[int]      = 8
    FILLS:   ClassVar[dict[str, str]] = {"todo": "#636366", "doing": "#0a84ff", "done": "#30d158"}
    BACK:    ClassVar[str]      = "#1c1c1e"

    @classmethod
    def from_queues(cls, queues: Queues, stamp: str) -> Self:
        return cls.from_snapshot(Snapshot.from_queues(queues, stamp))

    @classmethod
    def from_snapshot(cls, snap: Snapshot) -> Self:
        closed = Column(CLOSED, (Counter(), Counter(), Counter()), None)
        return cls(snap.stamp, (*(cls._column(snap, stage) for stage in snap.stages), closed), snap.pulse)

    @staticmethod
    def _column(snap: Snapshot, stage: StageView) -> Column:
        ranked   = lambda entries: Counter(entry.priority for entry in entries)
        states   = {state: [entry for entry in snap.entries(stage.states[state]) if not entry.parts] for state in STATES}
        above    = {state: [entry for entry in entries if BELOW not in entry.reasons] for state, entries in states.items()}
        below    = [entry for entry in states["todo"] if BELOW in entry.reasons]
        counts   = tuple(ranked([entry for entry in above[state] if not entry.is_held]) for state in STATES)
        held     = tuple(ranked([entry for entry in above[state] if entry.is_held]) for state in STATES)
        resumed  = ranked([entry for entry in above["todo"] if RESUMED in entry.reasons and not entry.is_held])
        return Column(stage.name, counts, stage.gate, ranked(below), held, resumed, stage.limit, stage.active)

    def to_svg(self) -> str:
        placed = self._placed()
        last   = placed[-1]
        right  = last[2] + len(last[0].counts) * (self.WIDTH + 2) - 2 + self.GAP
        width  = right + 14
        parts  = [self._grid(self.left, right), self._scale(self.left, "end", -4), self._stamp()]
        parts += [self._divider(x, column.name in MACRO_STARTS) for column, index, x in placed if index]
        parts += [self._brackets(placed)]
        parts += [self._stage(column, x) for column, _, x in placed]
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{self.HEIGHT}" viewBox="0 0 {width} {self.HEIGHT}" font-family="-apple-system, Helvetica, Arial, sans-serif">'
            '<style>.stamp{fill:#8e8e93;font-size:8px}'
            '.axis{fill:#8e8e93;font-size:8px}.label{fill:#aeaeb2;font-size:10px;text-anchor:middle}'
            '.macro{fill:#aeaeb2;font-size:10px;text-anchor:middle}.count{font-size:8px;text-anchor:middle}.entrance{fill:#8e8e93;font-size:7px;text-anchor:middle}.off{fill:#636366}</style>'
            f'{self._defs(width)}<rect width="{width}" height="{self.HEIGHT}" fill="{self.BACK}" rx="10"/>{"".join(parts)}</svg>\n'
        )

    def _defs(self, width: int) -> str:
        clip  = f'<clipPath id="plot"><rect x="0" y="{self.BASE - self.PLOT}" width="{width}" height="{self.PLOT + 20}"/></clipPath>'
        hatch = f'<pattern id="hatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="4" stroke="{self.BACK}" stroke-width="1.2"/></pattern>'
        return f"<defs>{clip}{hatch}</defs>"

    def _brackets(self, placed: list[tuple[Column, int, int]]) -> str:
        spans = {column.name: (x, x + len(column.counts) * (self.WIDTH + 2) - 2) for column, _, x in placed}
        sizes = {column.name: (column.admitted, column.total) for column, _, _ in placed}
        y     = self.BASE - self.PLOT - 20
        parts: list[str] = []
        for name, stages in MACRO_STAGES.items():
            if ends := [spans[stage] for stage in stages if stage in spans]:
                left, right = ends[0][0] - 4, ends[-1][1] + 4
                parts.append(f'<path d="M{left} {y + 5}V{y}H{right}V{y + 5}" fill="none" {BARRIER}/><text x="{(left + right) / 2}" y="{y - 5}" class="macro">{escape(name)} ({self._of([sizes[stage] for stage in stages if stage in sizes])})</text>')
        return "".join(parts)

    @staticmethod
    def _of(sizes: list[tuple[Count, Count]]) -> str:
        # the user, 2026-12-06 20:01: x of y, where x leaves out only the items waiting below their queue's entrance
        return f"{sum(admitted for admitted, _ in sizes)} of {sum(total for _, total in sizes)}"

    def _placed(self) -> list[tuple[Column, int, int]]:
        placed: list[tuple[Column, int, int]] = []
        x = self.left + self.GAP
        for index, column in enumerate(self.columns):
            x += 22 * bool(index)
            placed.append((column, index, x))
            x += len(column.counts) * (self.WIDTH + 2) - 2
        return placed

    def _divider(self, x: int, macro: bool) -> str:
        look = BARRIER if macro else 'stroke="#3a3a3c" stroke-width="1"'
        return f'<line x1="{x - 11}" y1="{self.BASE - self.PLOT}" x2="{x - 11}" y2="{self.BASE + 8}" {look}/>'

    @property
    def BASE(self) -> int:
        return self.ROOT + self.BRACKET

    @property
    def HEIGHT(self) -> int:
        return self.CANVAS + self.BRACKET

    @property
    def step(self) -> Count:
        return self.STEP

    @property
    def top(self) -> Count:
        return self.TOP

    @property
    def unit(self) -> Pixels:
        return self.PLOT / self.top

    @property
    def label_width(self) -> int:
        return 5 * len(str(self.top))

    @property
    def left(self) -> int:
        return self.EDGE + self.label_width + 6

    def _scale(self, x: float, anchor: str, tick: int) -> str:
        ticks = "".join(f'<line x1="{x}" y1="{y}" x2="{x + tick}" y2="{y}" stroke="#48484a" stroke-width="1"/><text x="{x + 1.5 * tick}" y="{y + 3}" class="axis" text-anchor="{anchor}">{value}</text>' for value, y in ((value, self.BASE - value * self.unit) for value in range(0, self.top + 1, self.step)))
        return f'<line x1="{x}" y1="{self.BASE - self.PLOT}" x2="{x}" y2="{self.BASE}" stroke="#48484a" stroke-width="1"/>{ticks}'

    def _grid(self, left: int, right: int) -> str:
        return "".join(f'<line x1="{left}" y1="{self.BASE - value * self.unit}" x2="{right}" y2="{self.BASE - value * self.unit}" stroke="#2c2c2e" stroke-width="1"/>' for value in range(self.step, self.top + 1, self.step))

    def _stamp(self) -> str:
        return f'<text x="{self.EDGE + 4}" y="{self.HEIGHT - 9}" class="stamp">{escape(self.pulse or self.stamp)}</text>'

    def _stage(self, column: Column, x: int) -> str:
        span   = len(column.counts) * (self.WIDTH + 2) - 2
        words  = column.name.replace("-", " ").split(" ", 1)
        dim    = "" if column.active else " off"
        parts  = [f'<text x="{x + span / 2}" y="{self.BASE + 18 + 12 * line}" class="label{dim}">{escape(word)}</text>' for line, word in enumerate(words)]
        parts += [f'<text x="{x + span / 2}" y="{self.BASE - self.PLOT - 10 + 8 * line}" class="entrance{dim}">{escape(text)}</text>' for line, text in enumerate(column.entrance_words)]
        for index, (state, count) in enumerate(zip(STATES, column.counts)):
            parts.append(self._column_svg(column.name, state, count, x + index * (self.WIDTH + 2), column.below if index == 0 else Counter(), column.gate is not None and index == 0, column.held[index], column.resumed if index == 0 else Counter()))
        return "".join(parts) if column.active else f'<g opacity="0.4">{"".join(parts)}</g>'

    @staticmethod
    def _order(count: Counter[str], below: Counter[str], held: Counter[str], resumed: Counter[str] | None = None) -> tuple[list[tuple[str, Count, str]], Count]:
        resumed = resumed or Counter()
        order   = [(priority, below[priority], "below") for priority in reversed(PRIORITIES) if below[priority]]
        kept   = len(order)
        # the user, 2026-12-06 21:19: priority first, top down, with each priority's held items just below its moving ones (131908)
        order += [(priority, number, mark) for priority in reversed(PRIORITIES) for number, mark in ((held[priority], "held"), (count[priority] - resumed[priority], ""), (resumed[priority], "resumed")) if number]
        return order, kept

    def _stack(self, numbers: list[Count]) -> tuple[list[tuple[Pixels, Pixels]], Index | None]:
        heights = [number * self.unit for number in numbers]
        tops    = list(accumulate(heights))
        spans   = [(top - height, height) for top, height in zip(tops, heights)]
        if not tops or tops[-1] <= self.PLOT:
            return spans, None
        # the user, 2026-12-06 20:29: cut the segment that crosses the top short, leaving a slice for each segment above it (122456);
        # a lower segment is cut instead when the slices need its room
        cut  = next(index for index, top in enumerate(tops) if top + self.SLICE * (len(tops) - 1 - index) > self.PLOT)
        roof = float(self.PLOT - self.SLICE * (len(tops) - 1 - cut))
        return spans[:cut] + [(spans[cut][0], roof - spans[cut][0])] + [(roof + self.SLICE * step, float(self.SLICE)) for step in range(len(tops) - 1 - cut)], cut

    def _fit(self, mark: str, number: Count) -> str:
        # an outlined bar's stroke leaves WIDTH - 1.5 clear inside; a count of 3 digits or more is squeezed to fit
        return f' textLength="{self.WIDTH - 3}" lengthAdjust="spacingAndGlyphs"' if mark == "below" and len(str(number)) >= 3 else ""

    def _column_svg(self, queue: str, state: str, count: Counter[str], x: int, below: Counter[str], gated: bool, held: Counter[str] | None = None, resumed: Counter[str] | None = None) -> str:
        held        = held or Counter()
        total       = sum(count.values()) + sum(below.values()) + sum(held.values())
        order, kept = self._order(count, below, held, resumed)
        spans, cut  = self._stack([number for _, number, _ in order])
        parts: list[str] = [f'<rect x="{x}" y="{self.BASE + 1}" width="{self.WIDTH}" height="2" rx="1" fill="#48484a"/>']
        for (priority, number, mark), (bottom, height) in zip(order, spans):
            words = {"held": " held, waiting on the user or paused", "resumed": f" {RESUMED}: it entered doing before", "below": f" {BELOW}: blocked until the gate opens"}.get(mark, "")
            shape = f'x="{x}" y="{self.BASE - (bottom + height)}" width="{self.WIDTH}" height="{height - 1}" rx="1.5"'
            title = f"<title>{escape(queue)} {state}: {escape(priority)} {number}{words} (column total {total})</title>"
            match mark:
                case "held":  parts.append(f'<rect {shape} fill="{PRIORITY_COLORS[priority]}"/><rect {shape} fill="url(#hatch)">{title}</rect>')
                case "below": parts.append(f'<rect {shape} fill="none" stroke="{PRIORITY_COLORS[priority]}" stroke-width="1.5">{title}</rect>')
                case _:       parts.append(f'<rect {shape} fill="{PRIORITY_COLORS[priority]}">{title}</rect>')
        counts = "" if cut is None else "".join(
            f'<text x="{x + self.WIDTH / 2}" y="{self.BASE - bottom - height + self.SLICE / 2 + 3}" class="count" fill="{self.BACK if mark != "below" and priority in LIGHT_FILLS else "#f2f2f7"}"{self._fit(mark, number)}>{number}</text>'
            for (priority, number, mark), (bottom, height) in list(zip(order, spans))[cut:]
        )
        gate = spans[kept][0] if kept < len(spans) else sum(spans[-1]) if spans else 0.0
        return f'<g clip-path="url(#plot)">{"".join(parts)}</g>{self._gate_line(x, gate) if gated and below else ""}{counts}'

    def _gate_line(self, x: int, height: Pixels) -> str:
        y    = float(self.BASE - min(height, self.PLOT))
        line = f'x1="{x - 3}" y1="{y}" x2="{x + self.WIDTH + 3}" y2="{y}"'
        return f'<line {line} stroke="{self.BACK}" stroke-width="4"/><line {line} class="gate" {BARRIER}/>'



if __name__ == "__main__":  # pragma: no cover
    import _queues as queues  # the copy imported as __main__ would load a second time

    sys.exit(queues.main(sys.argv[1:]))
