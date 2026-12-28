# upgrade: agents-dir
# requires: fx-microharness >= 3.0.0

"""
Moves each agent store from `convos/` to `agents/`: every microspace's, the scratch microspaces' and the anonymous folders'.
The one-off data step of the agents rename; standard library only, run as `python3 -I agents-dir.py`.
"""

import argparse
import fcntl
import importlib.util
import json
import os
import shutil
import subprocess
import sys

from collections.abc import Iterable, Iterator
from dataclasses     import dataclass, field
from pathlib         import Path
from types           import ModuleType
from typing          import Self


type Argv = list[str] | None


def load_records() -> ModuleType:
    spec   = importlib.util.spec_from_file_location("upgrade_record", Path(__file__).with_name("_record.py"))
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[spec.name] = module                  # type: ignore[union-attr]
    spec.loader.exec_module(module)                  # type: ignore[union-attr]
    return module


records = load_records()
Status  = records.Status

NAME:      str                       = "agents-dir"
OLD:       str                       = "convos"
NEW:       str                       = "agents"
SKIPPED:   frozenset[str]            = frozenset({".git", "target", "node_modules", ".build", "tmp", ".microspace"})
DEPTH:     int                       = 4
LOCK:      str                       = "mica.lock"
IGNORED:   dict[str, str]            = {"convos/": "agents/", "/convos/": "/agents/", "convos": "agents", "/convos": "/agents"}
SCRIPT:    Path                      = Path(__file__).absolute()


@dataclass(frozen=True)
class Place:
    """
    Somewhere an agent store lives: a microspace (its `.microspace/` holds the store, and a `.gitignore`), or an anonymous folder
    """
    root:    Path
    base:    Path
    ignores: bool

    @classmethod
    def microspace(cls, root: Path) -> Self:
        return cls(root, root / ".microspace", True)

    @classmethod
    def anonymous(cls, root: Path) -> Self:
        return cls(root, root, False)

    @classmethod
    def from_path(cls, path: Path) -> Self | None:
        if (path / ".microspace").is_dir():
            return cls.microspace(path)
        if (path / OLD).is_dir() or (path / NEW).is_dir():
            return cls.anonymous(path)
        return None

    @property
    def old(self) -> Path:
        return self.base / OLD

    @property
    def new(self) -> Path:
        return self.base / NEW

    @property
    def locks(self) -> list[Path]:
        return sorted(self.old.glob(f"*/{LOCK}"))


@dataclass(frozen=True)
class Outcome:
    path:   Path
    status: Status
    detail: str = ""

    def text(self, dry_run: bool) -> str:
        match self.status:
            case Status.UPGRADED:     return ("would upgrade" if dry_run else "upgraded") + (f" ({self.detail})" if self.detail else "")
            case Status.CURRENT:      return "already current"
            case Status.SKIPPED_LIVE: return f"skipped: live session ({self.detail})"
            case Status.SKIPPED_BOTH: return f"skipped: both present ({self.detail})"
            case _:                   return f"failed: {self.detail}"


@dataclass(frozen=True)
class Held:
    agent:  str
    holder: str

    def __str__(self) -> str:
        return f"{self.agent}, {self.holder}"


@dataclass
class Locks:
    """
    Non-blocking exclusive flocks on agents' lock files, the probe miha takes; a lock held by a live session is listed instead
    """
    fds:  list[int]  = field(default_factory=list)
    held: list[Held] = field(default_factory=list)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        for fd in self.fds:
            os.close(fd)

    def take_all(self, files: Iterable[Path]) -> None:
        for file in files:
            fd = os.open(file, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                self.held.append(Held(file.parent.name, holder(file)))
            else:
                self.fds.append(fd)


def main(argv: Argv = None) -> int:
    args              = parse_args(argv)
    state             = Path(args.state) if args.state else records.user_state(os.environ, Path.home())
    places, outcomes  = discover(args, state)

    if args.all_quiet and (held := all_held(places)):
        print("live sessions hold agents; nothing was moved:")
        print("\n".join(f"  {path}: {agent}" for path, agent in held))
        print("quit them (and every other session), then run this again")
        return 1

    outcomes += [upgrade(place, args.dry_run) for place in places]
    report(outcomes, args.dry_run)
    if not args.dry_run:
        write_record(state, outcomes)
    return 1 if any(o.status.unfinished for o in outcomes) else 0


def parse_args(argv: Argv) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="agents-dir", description="Move each agent store from convos/ to agents/.")
    parser.add_argument("--microspace", action="append", default=[], metavar="PATH", help="a microspace (or an anonymous folder) to upgrade; repeatable")
    parser.add_argument("--root",       action="append", default=[], metavar="DIR",  help="a macrospace: upgrade every microspace beneath it; repeatable")
    parser.add_argument("--all-quiet",  action="store_true", help="move nothing anywhere unless no live session holds any agent")
    parser.add_argument("--dry-run",    action="store_true", help="say what would be done, and touch nothing")
    parser.add_argument("--state",      metavar="DIR", help="the user-level state directory (default: $XDG_STATE_HOME/fx-agents, else ~/.local/state/fx-agents)")
    return parser.parse_args(argv)


# MARK: Finding the stores

def discover(args: argparse.Namespace, state: Path) -> tuple[list[Place], list[Outcome]]:
    found:    dict[Path, Place] = {}
    failures: list[Outcome]     = []

    for path in map(absolute, args.microspace):
        if place := Place.from_path(path):
            found.setdefault(place.base.resolve(), place)
        else:
            failures.append(Outcome(path, Status.FAILED, "not a microspace, or an anonymous folder with an agent store"))
    for path in map(absolute, args.root):
        if not path.is_dir():
            failures.append(Outcome(path, Status.FAILED, "not a directory"))
        for root in microspaces(path, DEPTH):
            found.setdefault((place := Place.microspace(root)).base.resolve(), place)
    for root in microspaces(state / "scratch", 1):
        found.setdefault((place := Place.microspace(root)).base.resolve(), place)
    for root in subdirectories(state / "anonymous"):
        found.setdefault((place := Place.anonymous(root)).base.resolve(), place)

    return list(found.values()), failures


def absolute(text: str) -> Path:
    return Path(text).expanduser().absolute()


def microspaces(root: Path, depth: int) -> Iterator[Path]:
    if (root / ".microspace").is_dir():
        yield root
    if depth:
        for child in subdirectories(root):
            if child.name not in SKIPPED:
                yield from microspaces(child, depth - 1)


def subdirectories(root: Path) -> list[Path]:
    try:
        return sorted(c for c in root.iterdir() if c.is_dir() and not c.is_symlink())
    except OSError:
        return []


# MARK: Locks

def all_held(places: list[Place]) -> list[tuple[Path, Held]]:
    held: list[tuple[Path, Held]] = []
    for place in places:
        with Locks() as locks:
            locks.take_all(place.locks)
        held += [(place.root, agent) for agent in locks.held]
    return held


def holder(lock: Path) -> str:
    try:
        pid = int(json.loads(lock.read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return "holder unknown"
    return f"pid {pid}" + (f" ({command})" if (command := command_of(pid)) else "")


def command_of(pid: int) -> str:
    try:
        said = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout
    except OSError:
        return ""
    return Path(said.strip()).name


# MARK: Upgrading one place

def upgrade(place: Place, dry_run: bool) -> Outcome:
    if not place.old.is_dir():
        return Outcome(place.root, Status.CURRENT)
    if place.new.is_dir() and has_entries(place.new):
        return Outcome(place.root, Status.SKIPPED_BOTH, f"{place.old} and {place.new} both hold agents; merge them by hand")
    try:
        with Locks() as locks:
            locks.take_all(place.locks)
            if locks.held:
                return Outcome(place.root, Status.SKIPPED_LIVE, "; ".join(map(str, locks.held)))
            note = "" if dry_run else move(place)
    except OSError as error:
        return Outcome(place.root, Status.FAILED, str(error))
    return Outcome(place.root, Status.UPGRADED, note)


def has_entries(store: Path) -> bool:
    return any(entry.name != ".DS_Store" for entry in store.iterdir())


def move(place: Place) -> str:
    """
    One directory rename, so a store is never half moved; an empty `agents/` in the way is removed first
    """
    if place.new.is_dir():
        shutil.rmtree(place.new)
    place.old.rename(place.new)
    return extend_ignore(place) if place.ignores else ""


def extend_ignore(place: Place) -> str:
    """
    The `.gitignore` gains `agents/` beside the `convos/` line it already has; the old line stays
    """
    path = place.base / ".gitignore"
    try:
        text  = path.read_text(encoding="utf-8")
        lines = {line.strip() for line in text.splitlines()}
        if added := next((IGNORED[line] for line in IGNORED if line in lines and IGNORED[line] not in lines), None):
            path.write_text(text + ("" if text.endswith("\n") else "\n") + added + "\n", encoding="utf-8")
    except FileNotFoundError:
        pass
    except OSError as error:
        return f".gitignore not updated: {error}"
    return ""


# MARK: Reporting

def report(outcomes: list[Outcome], dry_run: bool) -> None:
    for outcome in outcomes:
        print(f"{outcome.path}: {outcome.text(dry_run)}")
        if outcome.status in (Status.SKIPPED_LIVE, Status.SKIPPED_BOTH):
            print(f"    to finish: python3 -I {SCRIPT} --microspace {outcome.path}")

    count = {status: sum(o.status is status for o in outcomes) for status in Status}
    print(f"{count[Status.UPGRADED]} {'would be upgraded' if dry_run else 'upgraded'}, {count[Status.CURRENT]} already current, "
          f"{count[Status.SKIPPED_LIVE] + count[Status.SKIPPED_BOTH]} skipped, {count[Status.FAILED]} failed")


def write_record(state: Path, outcomes: list[Outcome]) -> None:
    path  = records.Record.path_in(state, NAME)
    stamp = records.now()
    try:
        before = records.Record.from_path(path)
    except ValueError:
        before = records.Record(NAME, stamp)
    results = [records.Result(str(o.path), o.status, o.detail, stamp) for o in outcomes]
    before.after(results, stamp).to_path(path)


if __name__ == "__main__":
    raise SystemExit(main())
