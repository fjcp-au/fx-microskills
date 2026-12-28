"""
The records of one-off upgrades, under $(user-state)/upgrades/, one JSON file per upgrade script; every script in this folder
writes them the same way, and the installer reads them to know what is still pending. Standard library only.
"""

import json
import re

from collections.abc import Iterable, Mapping
from dataclasses     import dataclass
from datetime        import datetime
from enum            import StrEnum
from pathlib         import Path
from typing          import Self


type Name    = str
type Stamp   = str
type Version = tuple[int, ...]

FORMAT:    str             = "fx-agents-upgrade"
VERSION:   int             = 1
STATE_DIR: str             = "fx-agents"
FOLDER:    str             = "upgrades"
HEADER:    re.Pattern[str] = re.compile(r"(?m)^# upgrade:\s*(?P<name>[\w-]+)\s*\n# requires:\s*(?P<program>[\w-]+)\s*>=\s*(?P<version>\d+(?:\.\d+)*)\s*$")


class Status(StrEnum):
    UPGRADED     = "upgraded"
    CURRENT      = "current"
    SKIPPED_LIVE = "skipped-live"
    SKIPPED_BOTH = "skipped-both"
    FAILED       = "failed"

    @property
    def unfinished(self) -> bool:
        return self in (Status.SKIPPED_LIVE, Status.SKIPPED_BOTH, Status.FAILED)


def user_state(environ: Mapping[str, str], home: Path) -> Path:
    """
    The user-level state directory of the suite: $XDG_STATE_HOME/fx-agents, else ~/.local/state/fx-agents
    """
    base = Path(state) if (state := environ.get("XDG_STATE_HOME")) else home / ".local" / "state"
    return base / STATE_DIR


def now() -> Stamp:
    return datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")


def numbers(version: str) -> Version:
    return tuple(int(n) for n in re.findall(r"\d+", version.split("-")[0]))


@dataclass(frozen=True)
class Result:
    """
    What one upgrade did to one place (a microspace, or an anonymous folder), and when
    """
    path:   str
    status: Status
    detail: str
    stamp:  Stamp

    @classmethod
    def from_json(cls, data: dict[str, str]) -> Self:
        return cls(data["path"], Status(data["status"]), data["detail"], data["stamp"])

    def to_json(self) -> dict[str, str]:
        return {"path": self.path, "status": self.status.value, "detail": self.detail, "stamp": self.stamp}


@dataclass(frozen=True)
class Record:
    """
    Where one upgrade stands: complete when no place it has met is skipped or failed. A record that is missing counts as incomplete
    """
    name:    Name
    stamp:   Stamp
    results: tuple[Result, ...] = ()

    @classmethod
    def path_in(cls, state: Path, name: Name) -> Path:
        return state / FOLDER / f"{name}.json"

    @classmethod
    def from_path(cls, path: Path) -> Self:
        """
        Raises ValueError for a file that isn't a record this version reads
        """
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["format"] != FORMAT or data["version"] != VERSION:
                raise ValueError(f"{path} isn't a version {VERSION} {FORMAT} record")
            return cls(data["name"], data["stamp"], tuple(Result.from_json(r) for r in data["results"]))
        except (OSError, KeyError, TypeError) as error:
            raise ValueError(f"{path} can't be read as a record: {error!r}") from error

    def to_path(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "format":  FORMAT,
            "version": VERSION,
            "name":    self.name,
            "state":   "complete" if self.complete else "incomplete",
            "stamp":   self.stamp,
            "results": [r.to_json() for r in self.results],
        }
        temporary = path.with_suffix(".json.part")
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)

    @property
    def complete(self) -> bool:
        return not any(r.status.unfinished for r in self.results)

    def after(self, results: Iterable[Result], stamp: Stamp) -> Self:
        """
        The record once this run's results are in: a place seen again replaces its old result, except that an upgrade done
        earlier isn't forgotten when this run only finds it current; places that no longer exist drop out
        """
        kept = {r.path: r for r in self.results if Path(r.path).exists()}
        for result in results:
            if result.status is Status.CURRENT and kept.get(result.path, result).status is Status.UPGRADED:
                continue
            kept[result.path] = result
        return type(self)(self.name, stamp, tuple(sorted(kept.values(), key=lambda r: r.path)))


@dataclass(frozen=True)
class Upgrade:
    """
    One script of this folder, with what it declares in its first lines: a name and the program version that must be installed
    """
    name:    Name
    script:  Path
    program: str
    minimum: Version

    @classmethod
    def from_script(cls, script: Path) -> Self:
        """
        Raises ValueError for a script without the header (`# upgrade: NAME` then `# requires: REPO >= VERSION`)
        """
        if not (found := HEADER.search(script.read_text(encoding="utf-8"))):
            raise ValueError(f"{script.name} has no `# upgrade:` and `# requires:` header")
        return cls(found["name"], script, found["program"], numbers(found["version"]))

    def met_by(self, installed: str | None) -> bool:
        return installed is not None and numbers(installed) >= self.minimum
