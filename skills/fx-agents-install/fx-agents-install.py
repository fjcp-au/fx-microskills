#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# dependencies    = []
# ///

"""
Install the fx-agents suite from its GitHub releases, without its source: each repo's latest release,
checked against its SHA256SUMS, put where the home laptop's own builds go.
"""

import argparse
import hashlib
import html
import importlib.util
import itertools
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile

from dataclasses import dataclass, field
from datetime    import UTC, datetime, timedelta
from enum        import StrEnum
from functools   import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib     import Path
from types       import ModuleType
from typing      import Any, Self


type RepoName  = str
type Code      = str
type Version   = str
type AssetName = str
type Minutes   = int

OWNER:        str             = "fjcp-au"
SUMS:         AssetName       = "SHA256SUMS"
TARGET:       str             = "aarch64-apple-darwin"
SHIPPED:      tuple[str, ...] = ("microspace.toml", "SYSTEM-PROMPT.md")
# follows microprotocol's INSTALLER_LINKS (microprotocol-sandbox/src/links.rs), less the names retired below: a new name goes into both; so the installer's links need no [toolbox.links] lines
# microprotocol's list still carries the retired names until its own change for 063610 lands
# RETIRED_LINKS moved to fx-agentic-wow (063610): a managed link of one of these names is removed, never a real folder or a checkout's link
RETIRED_LINKS: tuple[str, ...] = ("reported-scripts", "roles")
# the SHIPPED files link to current/<name>, like the others, and only once a release carries them
CONFIG_LINKS: tuple[str, ...] = ("AGENTS.md", "rules", "skills", "safe-scripts", "unsafe-scripts", *SHIPPED)
PORT:         int             = 8793
HTTPS_PORT:   int             = 443
SERVE_PATH:   str             = "/fx-agents-install"
BUNDLE_ID:    str             = "au.fjcp.fx-isoscope"
TAILSCALES:   tuple[str, ...] = ("/usr/local/bin/tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
METADATA:     re.Pattern[str] = re.compile(r"\._.*|\.DS_Store")
VERSION:      re.Pattern[str] = re.compile(r"\b\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?\b")
HEADER:       re.Pattern[str] = re.compile(r"(?:# |<!-- )\S+ \S+ shipped (?:defaults|system prompt), sha256 ([0-9a-f]{64})\b")
CONFIG_DIR:   str             = "fx-agents"
STATE_DIR:    str             = "fx-agents"
CHECK_DATA:   str             = "--check-data"
CHECK_LIMIT:  int             = 60
INSTALL_WAIT: int             = 600
USB_DIR:      str             = "usb"
PROFILE:      re.Pattern[str] = re.compile(r"unable to install|provision|profile|not registered", re.IGNORECASE)
LACKS_FLAG:   re.Pattern[str] = re.compile(r"unexpected argument|unrecognized arguments|unknown (?:option|argument)|no such option", re.IGNORECASE)
UNCHECKED:    str             = f"not checked: no {CHECK_DATA} yet"
DATA_SUFFIXES: tuple[str, ...] = (".txt", ".md", ".json", ".toml")
CHECK_CLASHES: str             = "--check-clashes"
SPACE_DEPTH:  int             = 3
SPACE_SKIPS:  tuple[str, ...] = ("target", "node_modules", "tmp", "z_archive")
LAUNCHER:     str             = "fx-last-known-good.py"
LKG_NAME:     str             = "last-known-good"
LKG_SKILLS:   str             = "lkg-skills"
WHEELS:       str             = "wheels.txt"
HOLD_HOURS:   int             = 24
CHANGED:      str             = "production-changed"
LAUNCHED:     str             = "launcher-started"

BOOTSTRAP = f"""\
bootstrap, once, on a laptop without the source:
  gh auth login
  brew install uv            (or: curl -LsSf https://astral.sh/uv/install.sh | sh)
  mkdir -p ~/Downloads/fx-agents-install && cd ~/Downloads/fx-agents-install
  gh release download --repo {OWNER}/fx-microskills --pattern fx-agents-install.py --pattern {SUMS} --clobber
  shasum -a 256 --check --ignore-missing {SUMS}
  uv run fx-agents-install.py --all

afterwards, run the installed copy:
  uv run ~/.config/fx-agents/skills/fx-agents-install/fx-agents-install.py --all
"""


class Failure(Exception):
    """
    A step that can't go on, in words for the user
    """


class Kind(StrEnum):
    RUST   = "rust"
    APP    = "app"
    WHEEL  = "wheel"
    SKILLS = "skills"
    IPA    = "ipa"


class Edits(StrEnum):
    UNEDITED   = "unedited"
    EDITED     = "edited"
    HEADERLESS = "headerless"


@dataclass(frozen=True)
class Defaults:
    """
    A file fx-microharness ships for the user config folder (its defaults, its system prompt): the first line's sha256 covers
    the bytes after that line, so an edit shows
    """
    content: bytes

    @classmethod
    def from_path(cls, path: Path) -> Self:
        return cls(path.read_bytes())

    @property
    def edits(self) -> Edits:
        head, _, body = self.content.partition(b"\n")
        if not (found := HEADER.match(head.decode("utf-8", "replace"))):
            return Edits.HEADERLESS
        return Edits.UNEDITED if hashlib.sha256(body).hexdigest() == found.group(1) else Edits.EDITED


@dataclass(frozen=True)
class Entry:
    code: Code
    repo: RepoName
    kind: Kind
    app:      str             = ""
    cli:      str             = ""
    commands: tuple[str, ...] = ()
    shipped:  bool            = False

    def cli_asset(self, version: Version) -> AssetName:
        """
        An app's command-line companion tarball, installed with it when its release has one
        """
        return f"{self.cli}-{version}.tar.gz"

    @property
    def slug(self) -> str:
        return f"{OWNER}/{self.repo}"

    def asset(self, version: Version, names: frozenset[AssetName]) -> AssetName | None:
        """
        The asset's name, as the design's table gives it; an .ipa's also carries its build number
        """
        if self.kind is Kind.IPA:
            pattern = re.compile(rf"{self.app}-{re.escape(version)}-[\w.]+\.ipa")
            return max((n for n in names if pattern.fullmatch(n)), default=None)

        wanted = {
            Kind.RUST:   f"{self.repo}-{version}-{TARGET}.tar.gz",
            Kind.APP:    f"{self.app}-{version}.zip",
            Kind.WHEEL:  f"{self.repo.replace('-', '_')}-{version}-py3-none-any.whl",
            Kind.SKILLS: f"{self.repo}-{version}.tar.gz",
        }[self.kind]
        return wanted if wanted in names else None


CATALOGUE: tuple[Entry, ...] = (
    Entry("miha", "fx-microharness", Kind.RUST,  shipped=True),
    Entry("mito", "fx-microtoolbox", Kind.RUST),
    Entry("micl", "fx-microclaude",  Kind.RUST),
    Entry("milo", "fx-microloop",    Kind.RUST),
    Entry("mics", "fx-microscope",   Kind.RUST),
    Entry("maha", "fx-macroharness", Kind.RUST),
    Entry("nmcp", "fx-nanomcp",      Kind.RUST),
    Entry("mipy", "fx-microproxy",   Kind.RUST),
    Entry("macs", "fx-macroscope",   Kind.APP,   app="FXMacroscope", cli="fx-macroscope-cli", commands=("macs",)),
    Entry("navi", "fx-nanovisor",    Kind.APP,   app="FXNanovisor"),
    Entry("mama", "fx-macromail",    Kind.WHEEL),
    Entry("misk", "fx-microskills",  Kind.SKILLS),
    Entry("isos", "fx-isoscope",     Kind.IPA,   app="FXIsoscope"),
)

INSTALLABLE: tuple[Entry, ...] = tuple(e for e in CATALOGUE if e.kind is not Kind.IPA)
ISOSCOPE:    Entry             = next(e for e in CATALOGUE if e.kind is Kind.IPA)


@dataclass(frozen=True)
class Layout:
    """
    Where everything goes, under a home directory: the real one, or a --prefix for testing;
    the user config folder under $XDG_CONFIG_HOME when that is set, as fx-microharness has it
    """
    home:        Path
    isolated:    bool        = False
    config_home: Path | None = None
    state_home:  Path | None = None

    @classmethod
    def from_environment(cls) -> Self:
        return cls(Path.home(),
                   config_home = Path(config) if (config := os.environ.get("XDG_CONFIG_HOME")) else None,
                   state_home  = Path(state)  if (state  := os.environ.get("XDG_STATE_HOME"))  else None)

    @property
    def cargo_bin(self) -> Path:
        return self.home / ".cargo" / "bin"

    @property
    def local_bin(self) -> Path:
        return self.home / ".local" / "bin"

    @property
    def applications(self) -> Path:
        return self.home / "Applications"

    @property
    def skills_share(self) -> Path:
        return self.home / ".local" / "share" / "fx-microskills"

    @property
    def agents_share(self) -> Path:
        return self.home / ".local" / "share" / "fx-agents"

    @property
    def lkg(self) -> Path:
        """
        Last known good: a complete copy of the suite beside production, which no release touches but a promotion
        """
        return self.agents_share / LKG_NAME

    @property
    def wheels(self) -> Path:
        return self.agents_share / "wheels"

    @property
    def launcher_link(self) -> Path:
        return self.local_bin / "fx-last-known-good"

    @property
    def record(self) -> Path:
        return self.state / "install-record.json"

    @property
    def audit(self) -> Path:
        return self.state / "audit"

    @property
    def config(self) -> Path:
        return (self.config_home or self.home / ".config") / CONFIG_DIR

    @property
    def state(self) -> Path:
        return (self.state_home or self.home / ".local" / "state") / STATE_DIR

    @property
    def archives(self) -> Path:
        """
        Where the installer keeps what a new version can't read, one dated folder per run; no program deletes from it
        """
        return self.state / "archive"

    @property
    def upgrade_scripts(self) -> Path:
        """
        The one-off upgrade scripts of the installed skills: always the copy the user config folder links to
        """
        return self.config / "skills" / "fx-agents-install" / "upgrades"

    @property
    def own(self) -> Path:
        """
        The iPhone's install page; this script keeps no record of what it installed
        """
        return self.home / ".local" / "share" / "fx-agents-install"

    def check_env(self) -> dict[str, str]:
        """
        What a program's --check-data sees: the real environment, or under a --prefix its home alone
        """
        if not self.isolated:
            return dict(os.environ)
        return {k: v for k, v in os.environ.items() if k not in ("XDG_CONFIG_HOME", "XDG_STATE_HOME")} | {"HOME": str(self.home)}

    def uv_env(self) -> dict[str, str]:
        if not self.isolated:
            return dict(os.environ)
        return os.environ | {
            "UV_TOOL_DIR":     str(self.home / ".local" / "share" / "uv" / "tools"),
            "UV_TOOL_BIN_DIR": str(self.home / ".local" / "bin"),
        }


@dataclass(frozen=True)
class Installed:
    """
    What is installed now, as found on disk (never a record of past installs): a version, or why there is none
    """
    version: Version | None   = None
    why:     str              = "not installed"
    missing: tuple[str, ...]  = ()

    @classmethod
    def found(cls, version: Version, missing: tuple[str, ...] = ()) -> Self:
        return cls(version, "", missing)

    @classmethod
    def unknown(cls, reason: str) -> Self:
        return cls(None, f"unknown ({reason})")

    def is_current(self, release: Release) -> bool:
        """
        The release's version, with its commands and config too
        """
        return self.version == release.version and not self.missing

    def __str__(self) -> str:
        if self.version is None:
            return self.why
        return self.version + (f", without {', '.join(self.missing)}" if self.missing else "")


@dataclass(frozen=True)
class Release:
    entry:  Entry
    tag:    str
    assets: frozenset[AssetName]

    @property
    def version(self) -> Version:
        return self.tag.removeprefix("v")

    @classmethod
    def from_github(cls, entry: Entry, version: Version | None = None) -> Self:
        """
        The repo's latest release, which gh's release view gives when no tag is named, or the release of the named version
        """
        tag  = [f"v{version.removeprefix('v')}"] if version else []
        data = json.loads(run(["gh", "release", "view", "--repo", entry.slug, "--json", "tagName,assets", *tag]))
        return cls(entry, data["tagName"], frozenset(a["name"] for a in data["assets"]))

    def asset(self) -> AssetName:
        if not (name := self.entry.asset(self.version, self.assets)):
            raise Failure(f"{self.entry.repo} {self.tag} has no {self.entry.kind} asset; it isn't published yet")
        if SUMS not in self.assets:
            raise Failure(f"{self.entry.repo} {self.tag} has no {SUMS}")
        return name

    def download(self, into: Path, name: AssetName | None = None) -> Path:
        """
        The asset (or the named one), downloaded and checked against the release's SHA256SUMS before anything uses it
        """
        name = self.asset() if name is None else name
        run(["gh", "release", "download", self.tag, "--repo", self.entry.slug, "--dir", str(into),
             "--pattern", name, "--pattern", SUMS, "--clobber"])
        verify(into / name, into / SUMS)
        return into / name


def main() -> int:
    args   = parse_args()
    layout = Layout(Path(args.prefix).resolve(), isolated=True) if args.prefix else Layout.from_environment()

    try:
        if not shutil.which("gh"):
            raise Failure("gh isn't installed\n\n" + BOOTSTRAP)
        match args:
            case _ if args.list:         return list_versions(layout)
            case _ if args.seed:         return seed(layout, args.dry_run)
            case _ if args.serve_iphone: return serve_iphone(layout, args.minutes)
            case _ if args.usb_iphone:   return usb_iphone(layout, args.device)
            case _ if args.pins or args.versions_file: return install_versions(layout, args.pins, args.versions_file, args.force, args.check)
            case _ if args.all:          return install(INSTALLABLE, layout, args.force)
            case _:                      return install(select(args.repos), layout, args.force)
    except Failure as failure:
        print(f"ERROR: {failure}", file=sys.stderr)
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog            = "fx-agents-install",
        description     = "Install the fx-agents suite from each repo's latest GitHub release.",
        epilog          = f"repos: {', '.join(f'{e.code} ({e.repo})' for e in INSTALLABLE)}\n\n{BOOTSTRAP}",
        formatter_class = argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("repos", nargs="*", metavar="REPO", help="install just these, by address (miha) or repo name (fx-microharness)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all",          action="store_true", help="install the latest release of every repo")
    group.add_argument("--list",         action="store_true", help="show each repo's installed version beside its latest")
    group.add_argument("--serve-iphone", action="store_true", help="serve the latest FXIsoscope to an iPhone on the tailnet, while this runs")
    group.add_argument("--usb-iphone",   action="store_true", help="install the latest FXIsoscope on an iPhone connected by USB cable (needs Xcode)")
    group.add_argument("--seed-last-known-good", dest="seed", action="store_true", help="make last known good, a copy of what is installed now, built from the releases' own files; production is not touched")
    parser.add_argument("--version", action="append", dest="pins", default=[], metavar="REPO=VERSION", help="install this version of the repo instead of its latest, e.g. --version macs=1.284.1; repeat it for several repos")
    parser.add_argument("--versions-file", metavar="FILE", help="install the versions this file names, one `repo = version` line each (blank lines and # comments are skipped), to put a whole suite back")
    parser.add_argument("--check",   action="store_true", help="with --version or --versions-file: only check that each named release and its files are on GitHub, and show what is installed; change nothing")
    parser.add_argument("--force",   action="store_true", help="reinstall even what is up to date")
    parser.add_argument("--dry-run", action="store_true", help="with --seed-last-known-good: say what would be copied, and copy nothing")
    parser.add_argument("--minutes", type=int, default=30, help="how long --serve-iphone serves (default 30; Ctrl-C stops it sooner)")
    parser.add_argument("--device",  metavar="ID", help="with --usb-iphone: which phone, by name, UDID or CoreDevice identifier, when several are connected")
    parser.add_argument("--prefix",  metavar="DIR", help="install under DIR instead of the home directory (for testing)")
    args = parser.parse_args()

    if bool(args.repos) + args.all + args.list + args.serve_iphone + args.usb_iphone + args.seed + bool(args.pins or args.versions_file) != 1:
        parser.error("give REPO names, or one of --all, --list, --serve-iphone, --usb-iphone, --seed-last-known-good, or --version / --versions-file (name each repo as REPO=VERSION)")
    if args.dry_run and not args.seed:
        parser.error("--dry-run goes with --seed-last-known-good")
    if args.check and not (args.pins or args.versions_file):
        parser.error("--check goes with --version or --versions-file")
    if args.device and not args.usb_iphone:
        parser.error("--device goes with --usb-iphone")
    if args.minutes < 1:
        parser.error("--minutes must be at least 1")
    return args


def select(names: list[str]) -> list[Entry]:
    by_name = {key: e for e in CATALOGUE for key in (e.code, e.repo)}

    if unknown := [n for n in names if n not in by_name]:
        raise Failure(f"unknown repo {', '.join(unknown)}; choose from {', '.join(e.code for e in INSTALLABLE)}")
    if ISOSCOPE in (chosen := [by_name[n] for n in names]):
        raise Failure(f"{ISOSCOPE.repo} goes to an iPhone, not this Mac: use --usb-iphone or --serve-iphone")
    return chosen


# MARK: Installing named versions

def install_versions(layout: Layout, pairs: list[str], file: str | None, force: bool, check: bool = False) -> int:
    """
    Installs the named versions, but only when every named release and its files are on GitHub: otherwise nothing is changed; with check, only says whether they are
    """
    versions = named_versions(pairs, file)
    entries  = select(list(versions))
    wanted   = dict(zip((entry.repo for entry in entries), versions.values()))
    found:    dict[RepoName, Release] = {}
    missing:  list[str]               = []

    if len(wanted) != len(versions):
        raise Failure("a repo is named more than once")
    for entry in entries:
        try:
            found[entry.repo] = (release := Release.from_github(entry, wanted[entry.repo]))
            release.asset()
        except Failure as failure:
            missing.append(f"{entry.repo} {wanted[entry.repo]}: {failure}")
    if missing:
        raise Failure("nothing was installed, because these releases are not all there:\n  " + "\n  ".join(missing))
    if check:
        for entry in entries:
            print(f"{entry.repo} {found[entry.repo].version}: on GitHub with its files (installed: {look(entry, layout)})")
        return 0
    return install(entries, layout, force, found)


def named_versions(pairs: list[str], file: str | None) -> dict[str, Version]:
    """
    The repo = version pairs of --version and of the file, by the name each was given under; a repo named twice is refused
    """
    lines = [*pairs, *(read_lines(file) if file else [])]
    found: dict[str, Version] = {}

    for line in lines:
        name, _, version = (part.strip() for part in line.partition("="))
        if not name or not version or "=" in version:
            raise Failure(f"{line!r} is not REPO=VERSION")
        found[name] = version
    if len(found) != len(lines):
        raise Failure("a repo is named more than once")
    return found


def read_lines(file: str) -> list[str]:
    """
    The lines of a versions file that name a version: blank lines and # comments are left out
    """
    try:
        text = Path(file).read_text(encoding="utf-8")
    except OSError as error:
        raise Failure(f"can't read {file}: {error.strerror}") from None
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


# MARK: Installing

def install(entries: list[Entry] | tuple[Entry, ...], layout: Layout, force: bool, named: dict[RepoName, Release] | None = None) -> int:
    failures = []
    archive  = Archive.at(layout)
    changed  = False
    promoted = False

    for entry in entries:
        try:
            installed = look(entry, layout)
            release = named[entry.repo] if named else Release.from_github(entry)
            if installed.is_current(release) and not force:
                print(f"{entry.repo}: {release.version} is up to date")
                continue
            with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
                asset = release.download(Path(tmp))
                if not promoted:
                    promoted = True
                    promote_if_due(layout)
                check = check_data(release, asset, layout)
                taken = archive.take(check.findings, release, layout)
                done  = INSTALLERS[entry.kind](asset, release, layout)
            changed = True
            said = "; ".join(filter(None, (f"archived {taken.archived} the new version can't read" if taken.archived else "", check.note)))
            print(f"{entry.repo}: installed {release.version} (was {installed}): {done}{f'; {said}' if said else ''}")
        except Failure as failure:
            failures.append(entry.repo)
            print(f"{entry.repo}: FAILED: {failure}", file=sys.stderr)

    failures += pending_upgrades(layout)

    if changed:
        stamp(layout, CHANGED)
        report_readable(layout)
    if archive.kept:
        print(f"\narchived under {archive.root}: its MANIFEST.md lists each file; the fx-agents-install skill says how to bring back what's worth keeping")
    if archive.renamed:
        print(f"\nkept {len(archive.renamed)} broken secrets file(s) in place, renamed *.broken-STAMP (contents not read): {', '.join(map(str, archive.renamed))}")
    if failures:
        print(f"\nfailed: {', '.join(failures)}", file=sys.stderr)
        return 1
    return 0


# MARK: Last known good

@dataclass(frozen=True)
class Record:
    """
    When production last changed and when the launcher last started last known good, from the install record
    """
    changed:  datetime | None = None
    launched: datetime | None = None

    @classmethod
    def from_path(cls, path: Path) -> Self:
        data = read_record(path)
        return cls(moment(data.get(CHANGED)), moment(data.get(LAUNCHED)))


@dataclass(frozen=True)
class Root:
    """
    An install folder: production's own paths are fixed, this one holds the same kinds of thing under one folder
    """
    path: Path

    @property
    def bin(self) -> Path:
        return self.path / "bin"

    @property
    def apps(self) -> Path:
        return self.path / "Applications"

    @property
    def uv(self) -> Path:
        return self.path / "uv"

    @property
    def skills(self) -> Path:
        return self.path / "skills"

    @property
    def defaults(self) -> Path:
        return self.path / "defaults"

    @property
    def launch(self) -> Path:
        return self.path / "launch"

    def uv_env(self, layout: Layout) -> dict[str, str]:
        return layout.uv_env() | {"UV_TOOL_DIR": str(self.uv), "UV_TOOL_BIN_DIR": str(self.uv / "bin")}

    def programs(self) -> list[Path]:
        """
        What --check-data is asked of: the programs, not their aliases (links to a sibling); uv's own commands are links by nature, so a broken
        one is kept: it is a program that has nothing behind it
        """
        own = (p for p in self.bin.iterdir() if p.is_file() and not p.is_symlink()) if self.bin.is_dir() else ()
        uvs = (self.uv / "bin").iterdir() if (self.uv / "bin").is_dir() else ()
        return sorted((*own, *uvs))


@dataclass(frozen=True)
class Readable:
    unreadable: tuple[str, ...] = ()
    unchecked:  tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.unreadable

    def __str__(self) -> str:
        skipped = f" (not checked: {', '.join(self.unchecked)})" if self.unchecked else ""
        if self.ok:
            return f"last known good can read today's data{skipped}"
        return f"last known good can NOT read today's data: {'; '.join(self.unreadable)}{skipped}"


def now() -> datetime:
    return datetime.now(UTC)


def moment(text: Any) -> datetime | None:
    try:
        found = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def read_record(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def stamp(layout: Layout, key: str) -> None:
    """
    The record keeps whatever else is in it; the launcher writes its own key the same way
    """
    layout.record.parent.mkdir(parents=True, exist_ok=True)
    layout.record.write_text(json.dumps(read_record(layout.record) | {key: now().isoformat()}, indent=2) + "\n", encoding="utf-8")


def seed(layout: Layout, dry_run: bool) -> int:
    """
    Makes last known good from what is installed now; nothing of production is copied or stopped
    """
    if layout.lkg.exists():
        raise Failure(f"{layout.lkg} is already there; to start again, delete that folder and the links {layout.launcher_link} and "
                      f"{layout.skills_share / LKG_NAME} (and the folder {layout.skills_share / LKG_SKILLS}), then run this again")
    if dry_run:
        for entry in INSTALLABLE:
            installed = look(entry, layout)
            print(f"{entry.repo}: " + (f"would copy {installed.version}" if installed.version else f"{installed.why}, would be left out"))
        print(f"would copy the launcher, and link {layout.launcher_link} and {layout.skills_share / LKG_NAME} (to {layout.skills_share / LKG_SKILLS})")
        print("dry run: nothing was copied or changed")
        return 0

    for note in refresh_root(layout):
        print(note)
    if Record.from_path(layout.record).changed is None:
        stamp(layout, CHANGED)
    print(f"last known good is in {layout.lkg}; to use it, quit FXMacroscope and run {layout.launcher_link.name}")
    return 0


def promote_if_due(layout: Layout) -> None:
    """
    Before a release replaces production: production is copied over last known good when it has been used a day without trouble
    """
    if not promotion_due(layout):
        return
    try:
        refresh_root(layout)
    except Failure as failure:
        print(f"last known good was left as it was: {failure}", file=sys.stderr)
        return
    print("last known good now holds what production did before this release")


def promotion_due(layout: Layout) -> bool:
    """
    A day since production changed, an audit-log day after the change with something in it, and the launcher not run since
    """
    record = Record.from_path(layout.record)
    if not layout.lkg.is_dir() or (changed := record.changed) is None or now() - changed < timedelta(hours=HOLD_HOURS):
        return False
    if record.launched and record.launched > changed:
        return False
    day = changed.astimezone().date().isoformat()
    return any(f.stem > day and f.stat().st_size > 0 for f in layout.audit.glob("*.jsonl"))


def refresh_root(layout: Layout) -> list[str]:
    """
    Built beside, checked against the data, then renamed in: a failure leaves the old last known good as it was
    """
    live = Root(layout.lkg)
    found = probe(["pgrep", "-a", "-f", str(live.path)], timeout=10)
    if found is None or found.returncode >= 2:
        raise Failure(f"could not tell whether a process is running from {live.path}")
    if found.returncode == 0:
        raise Failure(f"a process is running from {live.path}; quit it first")
    new = Root(live.path.with_name(f"{live.path.name}.new"))
    try:
        notes = build_root(layout, new)
    except Failure:
        shutil.rmtree(new.path, ignore_errors=True)
        raise
    old = live.path.with_name(f"{live.path.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    if live.path.exists():
        live.path.rename(old)
    new.path.rename(live.path)
    try:
        install_uv_tools(layout, live)
        readable = check_root(live, layout)
        if not readable.ok:
            raise Failure(f"the copy can't read today's data, so it wasn't kept: {'; '.join(readable.unreadable)}")
    except Failure:
        shutil.rmtree(live.path, ignore_errors=True)
        if old.exists():
            old.rename(live.path)
        raise
    shutil.rmtree(old, ignore_errors=True)
    link_last_known_good(layout)
    return [*notes, str(readable)]


def install_uv_tools(layout: Layout, root: Root) -> None:
    """
    uv writes absolute paths into its tools, so they are installed where they will stay, after the folder is in place
    """
    for wheel in read_lines(str(root.uv / WHEELS)) if (root.uv / WHEELS).is_file() else []:
        run(["uv", "tool", "install", "--force", wheel], env=root.uv_env(layout))


def link_last_known_good(layout: Layout) -> None:
    """
    mitp follows last-known-good only to a folder straight inside the skills folder, so the skills move there
    """
    root = Root(layout.lkg)
    if root.skills.is_dir():
        layout.skills_share.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(layout.skills_share / LKG_SKILLS, ignore_errors=True)
        shutil.move(root.skills, layout.skills_share / LKG_SKILLS)
        point(layout.skills_share / LKG_NAME, Path(LKG_SKILLS))
    layout.local_bin.mkdir(parents=True, exist_ok=True)
    point(layout.launcher_link, root.launch)


def build_root(layout: Layout, root: Root) -> list[str]:
    """
    Each installed program's own release files, downloaded again and checked against SHA256SUMS: never production's folders, which can hold
    a development build; one that doesn't match is named and left out
    """
    shutil.rmtree(root.path, ignore_errors=True)
    root.path.mkdir(parents=True)
    notes: list[str] = []

    for entry in INSTALLABLE:
        installed = look(entry, layout)
        if installed.version is None:
            notes.append(f"{entry.repo}: {installed.why}, left out")
            continue
        try:
            release = Release.from_github(entry, installed.version)
            with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
                COPIERS[entry.kind](release.download(Path(tmp)), release, layout, root)
            notes.append(f"{entry.repo}: {release.version}")
        except Failure as failure:
            notes.append(f"{entry.repo} {installed.version}: left out: {failure}")

    if not (launcher := Path(__file__).with_name(LAUNCHER)).is_file():
        raise Failure(f"{launcher} isn't beside this script")
    place(launcher, root.launch)
    return notes


def copy_binaries(asset: Path, release: Release, layout: Layout, root: Root) -> None:
    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        unpacked = unpack(asset, Path(tmp))
        shipped  = shipped_in(asset, Path(tmp)) if release.entry.shipped else []
        place_programs(asset, [p for p in unpacked if p not in shipped and not is_data(p)], root.bin)
        for path in shipped:
            root.defaults.mkdir(parents=True, exist_ok=True)
            place(path, root.defaults / path.name, mode=0o644)


def copy_app(asset: Path, release: Release, layout: Layout, root: Root) -> None:
    root.apps.mkdir(parents=True, exist_ok=True)
    run(["ditto", "-x", "-k", str(asset), str(root.apps)])
    warn_skipped(asset, strip_metadata(root.apps))
    if not (root.apps / f"{release.entry.app}.app").is_dir():
        raise Failure(f"{asset.name} holds no {release.entry.app}.app")
    if release.entry.cli:
        if (name := release.entry.cli_asset(release.version)) not in release.assets:
            raise Failure(f"{release.entry.repo} {release.tag} has no {name}; it isn't published yet")
        with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
            install_programs(release.download(Path(tmp), name), root.bin)


def copy_wheel(asset: Path, release: Release, layout: Layout, root: Root) -> None:
    layout.wheels.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(asset, kept := layout.wheels / asset.name)
    root.uv.mkdir(parents=True, exist_ok=True)
    with (root.uv / WHEELS).open("a", encoding="utf-8") as wheels:
        wheels.write(f"{kept}\n")


def copy_unpacked(asset: Path, target: Path, marker: str) -> None:
    """
    A failed copy leaves nothing of the tarball in last known good
    """
    try:
        unpack(asset, target)
        if not (target / marker).is_file():
            raise Failure(f"{asset.name} has no {marker} at its top level")
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise


def copy_skills(asset: Path, release: Release, layout: Layout, root: Root) -> None:
    copy_unpacked(asset, root.skills, "AGENTS.md")


COPIERS = {
    Kind.RUST:   copy_binaries,
    Kind.APP:    copy_app,
    Kind.WHEEL:  copy_wheel,
    Kind.SKILLS: copy_skills,
}


def check_root(root: Root, layout: Layout) -> Readable:
    """
    Each program's --check-data against the real data: what it can't read, and which have no such flag yet
    """
    unreadable, unchecked = [], []

    for program in root.programs():
        if not program.exists():
            unchecked.append(f"{program.name} (nothing behind it)")
            continue
        result = probe_data([str(program)], layout)
        match result.returncode if result else None:
            case None:
                unreadable.append(f"{program.name} wouldn't run, or took over {CHECK_LIMIT} seconds")
            case 0:
                pass
            case 1:
                unreadable.append(f"{program.name} can't read {len([line for line in result.stdout.splitlines() if line.strip()])} of your files")
            case 2 if LACKS_FLAG.search(result.stderr):
                unchecked.append(program.name)
            case code:
                unreadable.append(f"{program.name} failed (exit {code})")
    return Readable(tuple(unreadable), tuple(unchecked))


def report_readable(layout: Layout) -> None:
    """
    After a production install: whether last known good, still the old programs, can read the data the new ones have just worked on
    """
    if (root := Root(layout.lkg)).path.is_dir():
        found = check_root(root, layout)
        print(found, file=sys.stdout if found.ok else sys.stderr)


# MARK: Pending upgrades

def pending_upgrades(layout: Layout) -> list[str]:
    """
    Runs each one-off upgrade script of the installed skills whose record isn't complete and whose program is installed at the version it
    needs, with every other session quit or not: the script itself refuses while any session holds an agent. Returns those that failed
    """
    if not (kit_path := layout.upgrade_scripts / "_record.py").is_file():
        return []
    kit    = load_module("upgrade_record", kit_path)
    failed = []

    for script in sorted(layout.upgrade_scripts.glob("[!_]*.py")):
        try:
            upgrade = kit.Upgrade.from_script(script)
        except ValueError as error:
            print(f"{script.name}: FAILED: {error}", file=sys.stderr)
            failed.append(f"upgrade {script.stem}")
            continue
        if due(upgrade, kit, layout) and not run_upgrade(upgrade, layout):
            failed.append(f"upgrade {upgrade.name}")
    return failed


def load_module(name: str, path: Path) -> ModuleType:
    spec   = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[name] = module
    spec.loader.exec_module(module)                  # type: ignore[union-attr]
    return module


def due(upgrade: Any, kit: ModuleType, layout: Layout) -> bool:
    try:
        done = kit.Record.from_path(kit.Record.path_in(layout.state, upgrade.name)).complete
    except ValueError:
        done = False
    entry = next((e for e in CATALOGUE if e.repo == upgrade.program), None)
    return not done and entry is not None and upgrade.met_by(look(entry, layout).version)


def run_upgrade(upgrade: Any, layout: Layout) -> bool:
    """
    Exit 0 is done, and exit 1 with nothing on stderr is a refusal or a skip, which the script's own words explain and the next run retries;
    anything else is a failure
    """
    command = ["-I", str(upgrade.script), "--all-quiet",
               *(arg for root in macrospaces(layout) for arg in ("--root", str(root))),
               *(("--state", str(layout.state)) if layout.isolated else ())]
    done    = subprocess.run([sys.executable, *command], capture_output=True, text=True, check=False)

    print(f"{upgrade.name}: pending upgrade, run")
    for line in (done.stdout + done.stderr).splitlines():
        print(f"    {line}")
    if done.returncode == 0:
        return True
    if done.returncode == 1 and not done.stderr:
        print(f"{upgrade.name}: not finished; once every session is quit, run: python3 {shlex.join(command)}")
        return True
    print(f"{upgrade.name}: FAILED: exit {done.returncode}", file=sys.stderr)
    return False


def macrospaces(layout: Layout) -> list[Path]:
    """
    The macrospace above where this runs, and the one above a checkout the user config folder still links into (before link_config moves it)
    """
    starts = [Path.cwd(), *(link.resolve() for name in CONFIG_LINKS if (link := layout.config / name).is_symlink() and not managed(link, layout))]
    found  = (next((f for f in (start, *start.parents) if (f / ".macrospace").is_dir()), None) for start in starts)
    return list(dict.fromkeys(f for f in found if f))


# MARK: Archiving what the new version can't read

@dataclass(frozen=True)
class Finding:
    """
    One line of a program's --check-data: a file it can't read, and why
    """
    path:   Path
    reason: str

    @classmethod
    def from_line(cls, line: str) -> Self:
        data = json.loads(line)
        if not (path := Path(os.path.normpath(data["path"]))).is_absolute():
            raise ValueError(f"{data['path']!r} isn't an absolute path")
        return cls(path, str(data["reason"]))


@dataclass(frozen=True)
class Check:
    findings: tuple[Finding, ...] = ()
    note:     str                = ""


@dataclass(frozen=True)
class Kept:
    path:    Path
    program: str
    reason:  str


SECRETS = "secrets"


def stays_put(path: Path) -> bool:
    """
    A file under a secrets folder is renamed where it is, so the folder's sandbox deny keeps hiding it
    """
    return SECRETS in path.parent.parts


@dataclass(frozen=True)
class Taken:
    archived: int
    renamed:  int


@dataclass
class Archive:
    """
    One dated folder per install run, made when something is first moved into it; a file in a secrets folder is renamed in place instead
    """
    root:    Path
    kept:    list[Kept] = field(default_factory=list)
    renamed: list[Path] = field(default_factory=list)

    @classmethod
    def at(cls, layout: Layout) -> Self:
        return cls(layout.archives / utc_stamp())

    def broken_name(self, path: Path) -> Path:
        return path.with_name(f"{path.name}.broken-{self.root.name}")

    def take(self, findings: tuple[Finding, ...], release: Release, layout: Layout) -> Taken:
        """
        Moves exactly what was listed, each under its original absolute path, and rewrites the manifest; the guard runs first, so a bad list moves nothing
        A file under a folder named secrets stays there, renamed, so the folder's sandbox deny still hides it; a taken new name fails the install
        """
        for finding in findings:
            guard(finding.path, layout)
            if finding.path.name == SECRETS or (stays_put(finding.path) and finding.path.is_dir() and not finding.path.is_symlink()):
                raise Failure(f"{CHECK_DATA} lists the folder {finding.path}; renaming it would take it out of its sandbox deny, so nothing was moved")
            if stays_put(finding.path) and ((new := self.broken_name(finding.path)).is_symlink() or new.exists()):
                raise Failure(f"can't keep {finding.path} in place: {new} already exists; nothing was moved")

        moved = renamed = 0
        try:
            for finding in findings:
                if not finding.path.exists() and not finding.path.is_symlink():
                    print(f"warning: {finding.path} is gone; left out of the archive", file=sys.stderr)
                    continue
                if stays_put(finding.path):
                    new = self.broken_name(finding.path)
                    os.link(finding.path, new, follow_symlinks=False)
                    os.unlink(finding.path)
                    self.renamed.append(new)
                    renamed += 1
                    continue
                (destination := self.root / finding.path.relative_to("/")).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(finding.path, destination)
                self.kept.append(Kept(finding.path, f"{release.entry.repo} {release.version}", finding.reason))
                moved += 1
        except OSError as error:
            raise Failure(f"can't {'rename' if stays_put(finding.path) else 'archive'} {finding.path}: {error}") from None
        finally:
            if self.kept:
                self.write_manifest()
        return Taken(moved, renamed)

    def write_manifest(self) -> None:
        rows   = [("Original path", "Program and version", "Reason"), *((str(k.path), k.program, k.reason) for k in self.kept)]
        cells  = [[cell.replace("|", "\\|").replace("\n", " ") for cell in row] for row in rows]
        widths = [max(len(row[i]) for row in cells) for i in range(3)]
        line   = lambda row: "| " + " | ".join(cell.ljust(width) for cell, width in zip(row, widths)) + " |"
        table  = [line(cells[0]), "| " + " | ".join("-" * width for width in widths) + " |", *map(line, cells[1:])]
        intro  = ("The installer moved each file below here from its original absolute path (the same path, under this folder), because the new "
                  "version of its program can't read it. No program deletes from an archive. To bring back what's worth keeping, follow the "
                  "migration section of the fx-agents-install skill.")
        (self.root / "MANIFEST.md").write_text("\n".join(["# Archived by fx-agents-install", "", intro, "", *table, ""]), encoding="utf-8")


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%d%H%M%S")


def guard(path: Path, layout: Layout) -> None:
    """
    Never the home folder or what holds it, and never the archive or what holds that
    """
    if layout.home.is_relative_to(path) or layout.archives.is_relative_to(path) or path.is_relative_to(layout.archives):
        raise Failure(f"{CHECK_DATA} lists {path}, which holds your home folder or the archive; nothing was moved")


def check_data(release: Release, asset: Path, layout: Layout) -> Check:
    """
    Asks the new program what it can't read, before anything switches to it: --check-data prints a JSON line for each such file
    and exits 0 (all current), 1 (it listed some) or 2 (it couldn't check); a program without the flag yet is installed as before
    """
    if (checker := CHECKERS.get(release.entry.kind)) is None:
        return Check()

    findings: list[Finding] = []
    lacking = False
    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        if not (commands := checker(release, asset, Path(tmp))):
            return Check(note=UNCHECKED)
        for command in commands:
            found = asked(command, release, layout)
            lacking = lacking or found is None
            findings.extend(found or ())
    return Check(tuple(findings), UNCHECKED if lacking else "")


def asked(command: list[str], release: Release, layout: Layout) -> tuple[Finding, ...] | None:
    """
    What one program listed, or None if it has no such flag yet
    """
    name   = f"{release.entry.repo} {release.version}'s {Path(command[0]).name} {CHECK_DATA}"
    result = probe_data(command, layout)
    if result is None:
        raise Failure(f"{name} wouldn't run, or took over {CHECK_LIMIT} seconds; nothing was installed")
    if result.returncode == 2 and CHECK_DATA in result.stderr and LACKS_FLAG.search(result.stderr):
        return None
    match result.returncode:
        case 0:
            return ()
        case 1:
            return listed(result.stdout, name)
        case code:
            raise Failure(f"{name} failed (exit {code}): {result.stderr.strip()[:200]}; nothing was installed")


def listed(output: str, name: str) -> tuple[Finding, ...]:
    try:
        found = tuple(Finding.from_line(line) for line in output.splitlines() if line.strip())
    except (ValueError, KeyError, TypeError) as error:
        raise Failure(f"{name} gave a line it can't read ({error}); nothing was installed") from None
    if not found:
        raise Failure(f"{name} exited 1 but listed nothing; nothing was installed")
    return found


def is_data(path: Path) -> bool:
    """
    A text or data file in a tarball (prompt-hashes.txt, say): neither run as a program nor installed
    """
    return path.suffix in DATA_SUFFIXES


def rust_programs(release: Release, asset: Path, tmp: Path) -> list[list[str]]:
    """
    Every program in the tarball (not its aliases or shipped files), each made executable as it is when installed; all are asked,
    since a command-line program that lacks the flag just rejects it, and its code needn't hold the flag's name as a literal string
    """
    programs = [p for p in unpack(asset, tmp, warn=False) if p.is_file() and not p.is_symlink() and p.name not in SHIPPED and not is_data(p)]
    for path in programs:
        path.chmod(0o755)
    return [[str(p)] for p in programs]


def app_programs(release: Release, asset: Path, tmp: Path) -> list[list[str]]:
    """
    The app's own binary inside its bundle
    """
    run(["ditto", "-x", "-k", str(asset), str(tmp)])
    plist = tmp / f"{release.entry.app}.app" / "Contents" / "Info.plist"
    try:
        name = Path(str(plistlib.loads(plist.read_bytes())["CFBundleExecutable"])).name
    except (ValueError, KeyError, OSError):
        return []
    return runnable([plist.parent / "MacOS" / name])


def wheel_programs(release: Release, asset: Path, tmp: Path) -> list[list[str]]:
    return [["uv", "tool", "run", "--from", str(asset), release.entry.repo]]


def runnable(binaries: list[Path]) -> list[list[str]]:
    """
    The binaries that mention the flag, as commands: an app without it would just launch, so one that doesn't is never run
    """
    return [[str(b)] for b in binaries if b.is_file() and CHECK_DATA.removeprefix("--").encode() in b.read_bytes()]


CHECKERS = {
    Kind.RUST:  rust_programs,
    Kind.APP:   app_programs,
    Kind.WHEEL: wheel_programs,
}


def install_binaries(asset: Path, release: Release, layout: Layout) -> str:
    """
    The programs into ~/.cargo/bin; the files fx-microharness ships beside them (microspace.toml and SYSTEM-PROMPT.md)
    go to the user config folder instead
    """
    if not release.entry.shipped:
        return install_programs(asset, layout.cargo_bin)

    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        unpacked = unpack(asset, Path(tmp))
        shipped  = shipped_in(asset, Path(tmp))
        done     = place_programs(asset, [p for p in unpacked if p not in shipped and not is_data(p)], layout.cargo_bin)
        placed   = [line for path in shipped for line in install_shipped(path, layout.config)]
        return "; ".join((done, *placed))


def shipped_in(asset: Path, folder: Path) -> list[Path]:
    """
    The shipped files the tarball carries, each checked; a release that leaves them to microskills carries none
    """
    return [checked(asset, path) for name in SHIPPED if os.path.lexists(path := folder / name)]


def checked(asset: Path, shipped: Path) -> Path:
    if not shipped.is_file() or shipped.is_symlink():
        raise Failure(f"{asset.name} has no {shipped.name}")
    if Defaults.from_path(shipped).edits is not Edits.UNEDITED:
        raise Failure(f"{asset.name}'s {shipped.name} doesn't match its header; nothing was installed")
    return shipped


def install_programs(asset: Path, bin_dir: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        return place_programs(asset, unpack(asset, Path(tmp)), bin_dir)


def place_programs(asset: Path, programs: list[Path], bin_dir: Path) -> str:
    """
    Every file at the tarball's top level, aliases (links to a sibling) included, into bin_dir
    """
    if odd := [p.name for p in programs if p.is_dir() or (p.is_symlink() and "/" in os.readlink(p))]:
        raise Failure(f"{asset.name} holds more than programs at its top level: {', '.join(odd)}")
    bin_dir.mkdir(parents=True, exist_ok=True)
    for path in programs:
        place(path, bin_dir / path.name)
    return f"{', '.join(p.name for p in programs)} into {bin_dir}"


def install_shipped(shipped: Path, folder: Path) -> list[str]:
    """
    Written when missing, replaced when unedited; an edited or headerless one is the user's, kept and reported;
    a link (to microskills' file) is left alone
    """
    target = folder / shipped.name
    if target.is_symlink():
        return [f"{shipped.name} is a link: left alone"]
    local  = f"{shipped.stem}.local{shipped.suffix}"
    match Defaults.from_path(target).edits if target.exists() else None:
        case None | Edits.UNEDITED:
            folder.mkdir(parents=True, exist_ok=True)
            place(shipped, target, mode=0o644)
            return [f"{shipped.name} into {folder}"]
        case Edits.EDITED:
            advice = f"it's edited: move your changes into {local}"
        case _:
            advice = f"it has no shipped header: move your changes into {local}"
    print(f"warning: kept {target}, not the release's; {advice}", file=sys.stderr)
    return [f"kept {target} ({advice})"]


def install_cli(release: Release, layout: Layout) -> str:
    """
    An app's commands into ~/.local/bin (where uv tool puts its own), after the app
    """
    if (name := release.entry.cli_asset(release.version)) not in release.assets:
        raise Failure(f"{release.entry.repo} {release.tag} has no {name}; it isn't published yet")

    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        done = install_programs(release.download(Path(tmp), name), layout.local_bin)

    if str(layout.local_bin) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"warning: {layout.local_bin} isn't on PATH, so its commands won't be found", file=sys.stderr)
    return f"; {done}"


def install_app(asset: Path, release: Release, layout: Layout) -> str:
    """
    Unzipped beside the old bundle, then swapped in by rename; a running copy keeps going until relaunched
    """
    app     = release.entry.app
    staging = layout.applications / f".{app}.fx-agents-install"
    layout.applications.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    try:
        run(["ditto", "-x", "-k", str(asset), str(staging)])
        warn_skipped(asset, strip_metadata(staging))
        if not (bundle := staging / f"{app}.app").is_dir():
            raise Failure(f"{asset.name} holds no {app}.app")
        running = is_running(target := layout.applications / f"{app}.app")
        swap(bundle, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    commands = install_cli(release, layout) if release.entry.cli else ""
    if running:
        reason = " (its folder pickers won't work until you do)" if app == "FXMacroscope" else " to use the new one"
        return f"{target}{commands}; {app} is running the old version: relaunch it{reason}"
    return f"{target} (relaunch {app} to use it){commands}"


def is_running(bundle: Path) -> bool:
    """
    Whether a process was launched from the bundle's executable; a failed or missing pgrep counts as not running
    """
    return attempt(["pgrep", "-f", f"{bundle}/Contents/MacOS/"], timeout=10) is not None


def install_wheel(asset: Path, release: Release, layout: Layout) -> str:
    run(["uv", "tool", "install", "--force", str(asset)], env=layout.uv_env())
    return f"{asset.name} with uv tool install"


def install_skills(asset: Path, release: Release, layout: Layout) -> str:
    """
    A new versioned directory, then current moved to it, then the global config's links pointed at current
    """
    share   = layout.skills_share
    staging = share / f".{release.version}.part"
    share.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    unpack(asset, staging)
    if not (staging / "AGENTS.md").is_file():
        shutil.rmtree(staging)
        raise Failure(f"{asset.name} has no AGENTS.md at its top level")

    shutil.rmtree(target := share / release.version, ignore_errors=True)
    staging.rename(target)
    try:
        note = check_clashes(target, layout)
    except Failure:
        shutil.rmtree(target, ignore_errors=True)
        raise
    point(share / "current", Path(release.version))
    return f"{target}, current; " + link_config(layout) + (f"; {note}" if note else "")


def check_clashes(target: Path, layout: Layout) -> str:
    """
    Before anything is linked: the harness's --check-clashes over the macrospace's microspaces, as the links would stand after the install;
    a name clash the new version brings (one the installed version doesn't already have) refuses the install
    """
    env = layout.check_env()
    if not (harness := shutil.which("fx-microharness", path=env.get("PATH"))):
        return "not checked for name clashes: no fx-microharness"
    if not (spaces := [space for root in macrospaces(layout) for space in microspaces(root)]):
        return ""

    command = [harness, CHECK_CLASHES, *(arg for space in spaces for arg in ("--microspace", str(space)))]
    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        staged = stage_config(Path(tmp), target, layout)
        before = clash_lines(probe(command, env, CHECK_LIMIT))
        after  = clash_lines(probe(command, env | {"XDG_CONFIG_HOME": str(staged)}, CHECK_LIMIT), (str(staged / layout.config.name), str(layout.config)))
    if before is None or after is None:
        return "not checked for name clashes: the check didn't run"
    if new := sorted(after - before):
        raise Failure(f"{CHECK_CLASHES} finds name clashes the new version brings; nothing was linked:\n  " + "\n  ".join(new))
    return ""


def clash_lines(result: subprocess.CompletedProcess[str] | None, rename: tuple[str, str] = ("", "")) -> set[str] | None:
    """
    The ROOT: MESSAGE lines of one --check-clashes (exit 0 is none, 1 is some), or None if it didn't run or lacks the flag;
    rename turns the staged config folder's path in a line back into the real one, so the two runs' lines compare
    """
    if result is None or result.returncode not in (0, 1):
        return None
    old, new = rename
    return {line.strip().replace(old, new) if old else line.strip() for line in result.stdout.splitlines() if line.strip()}


def stage_config(base: Path, target: Path, layout: Layout) -> Path:
    """
    A stand-in XDG config home made of links to the user config folder, with the entries link_config would move pointing into the new version
    """
    staged = base / layout.config.name
    staged.mkdir()
    for item in layout.config.iterdir() if layout.config.is_dir() else ():
        (staged / item.name).symlink_to(item)
    for name in relinked(layout, target):
        (staged / name).unlink(missing_ok=True)
        (staged / name).symlink_to(source(target, name))
    return base


def microspaces(macrospace: Path) -> list[Path]:
    """
    The microspaces under a macrospace, a few levels down, passing hidden folders and build output
    """
    def walk(folder: Path, depth: int) -> list[Path]:
        found = [folder] if (folder / ".microspace").is_dir() else []
        if depth == SPACE_DEPTH:
            return found
        subs = (p for p in sorted(folder.iterdir()) if p.is_dir() and not p.is_symlink() and not p.name.startswith(".") and p.name not in SPACE_SKIPS)
        return found + [space for sub in subs for space in walk(sub, depth + 1)]
    return walk(macrospace, 0)


def relinked(layout: Layout, release: Path) -> list[str]:
    """
    The config entries link_config points at the release: any link, a checkout's too, but not a real file or folder
    """
    return [name for name in CONFIG_LINKS if (name not in SHIPPED or source(release, name).exists()) and not left_alone(layout.config / name)]


def source(release: Path, name: str) -> Path:
    """
    Where a config entry's target lives in a release: at its top level
    """
    return release / name


def left_alone(link: Path) -> str:
    if not link.exists() or link.is_symlink():
        return ""
    if link.name in SHIPPED and link.is_file() and Defaults.from_path(link).edits is not Edits.HEADERLESS:
        return ""
    return f"{link.name} (not a link)"


def saved_before_link(link: Path) -> str:
    """
    A shipped file the user edited is copied aside before the link replaces it; an earlier copy is never overwritten
    """
    if link.is_symlink() or not link.is_file() or Defaults.from_path(link).edits is not Edits.EDITED:
        return ""
    copy = link.with_name(f"{link.name}.before-link")
    numbers = itertools.count(2)
    while copy.exists():
        copy = link.with_name(f"{link.name}.before-link.{next(numbers)}")
    shutil.copy2(link, copy)
    return f"{link.name} was edited: your copy is {copy.name}"


def off_release(layout: Layout) -> dict[str, str]:
    """
    The config links that lead anywhere but into the installed release (a checkout's), each with its target
    """
    links = ((name, layout.config / name) for name in CONFIG_LINKS)
    return {name: os.readlink(link) for name, link in links if link.is_symlink() and not managed(link, layout)}


def link_config(layout: Layout) -> str:
    """
    Each user config link points at current, a link into a checkout too; only a real file or folder is the user's own and left alone
    """
    folder = layout.config
    folder.mkdir(parents=True, exist_ok=True)
    moved = off_release(layout)
    linked, left, saved = [], [], []
    current = layout.skills_share / "current"
    unlinked = drop_retired_links(layout)

    for name in CONFIG_LINKS:
        link = folder / name
        if not source(current, name).exists() and name in SHIPPED:
            continue
        if reason := left_alone(link):
            left.append(reason)
        else:
            if note := saved_before_link(link):
                saved.append(note)
            point(link, source(current, name))
            linked.append(name)

    return "; ".join(part for part in (
        f"linked {', '.join(linked)}" if linked else "",
        f"unlinked {', '.join(unlinked)} (moved to fx-agentic-wow)" if unlinked else "",
        f"moved off a checkout: {', '.join(f'{name} (was {target})' for name, target in moved.items())}" if moved else "",
        f"left alone {', '.join(left)}" if left else "",
        f"saved {', '.join(saved)}" if saved else "",
    ) if part)


def drop_retired_links(layout: Layout) -> list[str]:
    """
    Removes the retired links that point into the installed releases; a real folder or a link elsewhere stays
    """
    dropped = [name for name in RETIRED_LINKS if (link := layout.config / name).is_symlink() and managed(link, layout)]
    for name in dropped:
        (layout.config / name).unlink()
    return dropped


def managed(link: Path, layout: Layout) -> bool:
    target = Path(os.path.normpath(link.parent / os.readlink(link)))
    return target.is_relative_to(layout.skills_share)


def unpack(asset: Path, into: Path, warn: bool = True) -> list[Path]:
    """
    The data filter refuses absolute paths, .., devices and links leading out of the directory;
    macOS metadata (AppleDouble ._ files, .DS_Store) is skipped, never installed
    """
    skipped: list[str] = []

    def keep(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo | None:
        if METADATA.fullmatch(Path(member.name).name):
            skipped.append(member.name)
            return None
        return tarfile.data_filter(member, path)

    try:
        with tarfile.open(asset) as tar:
            tar.extractall(into, filter=keep)
    except (tarfile.TarError, OSError) as error:
        raise Failure(f"can't unpack {asset.name}: {error}") from None
    if warn:
        warn_skipped(asset, skipped)
    return sorted(into.iterdir())


def strip_metadata(directory: Path) -> list[str]:
    """
    The macOS metadata files an unzip left, removed
    """
    found = sorted(p for p in directory.rglob("*") if METADATA.fullmatch(p.name) and not p.is_dir())
    for path in found:
        path.unlink()
    return [str(p.relative_to(directory)) for p in found]


def warn_skipped(asset: Path, names: list[str]) -> None:
    if names:
        print(f"warning: skipped macOS metadata in {asset.name}: {', '.join(names)}", file=sys.stderr)


def place(source: Path, target: Path, mode: int = 0o755) -> None:
    """
    By rename, never by writing over: macOS kills a signed binary whose file changes in place
    """
    staged = target.with_name(f".{target.name}.part")
    staged.unlink(missing_ok=True)
    if source.is_symlink():
        staged.symlink_to(os.readlink(source))
    else:
        shutil.copyfile(source, staged)
        staged.chmod(mode)
    staged.replace(target)


def point(link: Path, target: Path) -> None:
    staged = link.with_name(f".{link.name}.part")
    staged.unlink(missing_ok=True)
    staged.symlink_to(target)
    staged.replace(link)


def swap(new: Path, target: Path) -> None:
    old = target.with_name(f".{target.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        target.rename(old)
    new.rename(target)
    shutil.rmtree(old, ignore_errors=True)


def verify(path: Path, sums: Path) -> None:
    listed = {
        name.lstrip("*"): digest.lower()
        for line in sums.read_text(encoding="utf-8").splitlines()
        if (parts := line.split(maxsplit=1)) and len(parts) == 2
        for digest, name in [parts]
    }
    if (expected := listed.get(path.name)) is None:
        raise Failure(f"{SUMS} doesn't list {path.name}")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise Failure(f"{path.name} doesn't match its sum in {SUMS}; nothing was installed")


INSTALLERS = {
    Kind.RUST:   install_binaries,
    Kind.APP:    install_app,
    Kind.WHEEL:  install_wheel,
    Kind.SKILLS: install_skills,
}


# MARK: Looking at what is installed

def look(entry: Entry, layout: Layout) -> Installed:
    return LOOKERS[entry.kind](entry, layout)


def program_version(entry: Entry, layout: Layout) -> Installed:
    """
    The main binary's --version, whose first version-shaped word is the version ("microscope 1.7.4 (microprotocol ...)")
    """
    if not (binary := layout.cargo_bin / entry.repo).exists():
        return Installed()
    if (said := attempt([str(binary), "--version"], timeout=15)) is None:
        return Installed.unknown(f"{binary.name} --version failed")
    if not (found := VERSION.search(said)):
        return Installed.unknown(f"{binary.name} --version said {said.strip()[:40]!r}")
    if not entry.shipped:
        return Installed.found(found.group())
    missing = () if (layout.config / SHIPPED[0]).exists() else (f"its shipped defaults in {layout.config}",)
    return Installed.found(found.group(), missing)


def app_version(entry: Entry, layout: Layout) -> Installed:
    if not (plist := layout.applications / f"{entry.app}.app" / "Contents" / "Info.plist").exists():
        return Installed()
    try:
        version = str(plistlib.loads(plist.read_bytes())["CFBundleShortVersionString"])
    except (ValueError, KeyError, OSError):
        return Installed.unknown(f"{entry.app}.app's Info.plist has no version")
    return Installed.found(version, tuple(c for c in entry.commands if not (layout.local_bin / c).exists()))


def tool_version(entry: Entry, layout: Layout) -> Installed:
    if (tools := attempt(["uv", "tool", "list"], env=layout.uv_env())) is None:
        return Installed.unknown("uv tool list failed")
    if found := re.search(rf"(?m)^{re.escape(entry.repo)} v(\S+)", tools):
        return Installed.found(found.group(1))
    return Installed()


def skills_version(entry: Entry, layout: Layout) -> Installed:
    """
    The version current points at, with a config link that leads off the release counted as missing, so the install relinks it
    """
    if (current := layout.skills_share / "current").is_symlink():
        return Installed.found(os.readlink(current), tuple(off_release(layout)))
    return Installed()


LOOKERS = {
    Kind.RUST:   program_version,
    Kind.APP:    app_version,
    Kind.WHEEL:  tool_version,
    Kind.SKILLS: skills_version,
}


# MARK: Listing

def list_versions(layout: Layout) -> int:
    """
    Each repo's installed version beside its latest; only a real version can be out of date
    """
    rows = [("repo", "kind", "installed", "latest", "")]

    for entry in INSTALLABLE:
        installed = look(entry, layout)
        try:
            release = Release.from_github(entry)
        except Failure:
            rows.append((entry.repo, entry.kind, str(installed), "no release", ""))
            continue
        stale = installed.version is not None and not installed.is_current(release)
        rows.append((entry.repo, entry.kind, str(installed), release.version, "update available" if stale else ""))

    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    for row in rows:
        print(("  ".join(cell.ljust(width) for cell, width in zip(row, widths)) + "  " + row[4]).rstrip())
    return 0


# MARK: The iPhone

@dataclass(frozen=True)
class Build:
    name:    AssetName
    version: str
    number:  str
    size:    int
    icon:    bytes | None

    @classmethod
    def from_ipa(cls, ipa: Path) -> Self:
        with zipfile.ZipFile(ipa) as archive:
            names = archive.namelist()
            if not (plists := [n for n in names if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]):
                raise Failure(f"{ipa.name} has no app in it")
            info  = plistlib.loads(archive.read(plists[0]))
            icons = sorted(n for n in names if re.fullmatch(r"Payload/[^/]+\.app/AppIcon[^/]*\.png", n))
            icon  = archive.read(icons[-1]) if icons else None
        if info.get("CFBundleIdentifier") != BUNDLE_ID:
            raise Failure(f"{ipa.name} is {info.get('CFBundleIdentifier')!r}, not {BUNDLE_ID}")
        return cls(ipa.name, str(info["CFBundleShortVersionString"]), str(info["CFBundleVersion"]), ipa.stat().st_size, icon)


class Handler(SimpleHTTPRequestHandler):
    """
    Static and read-only, with the types iOS insists on (a manifest must be text/xml), no caching and no listings
    """
    extensions_map = {
        ".plist": "text/xml; charset=utf-8",
        ".ipa":   "application/octet-stream",
        ".html":  "text/html; charset=utf-8",
        ".png":   "image/png",
        "":       "application/octet-stream",
    }

    def list_directory(self, path):  # the base class's signature
        self.send_error(404)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, must-revalidate")
        super().end_headers()


def serve_iphone(layout: Layout, minutes: Minutes) -> int:
    """
    The latest FXIsoscope, its manifest and its install page, served over the tailnet only while this runs
    """
    tailscale = tailscale_path()
    base      = f"https://{tailnet_host(tailscale)}{SERVE_PATH}"
    public    = layout.own / "iphone"
    release   = Release.from_github(ISOSCOPE)

    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        ipa   = release.download(Path(tmp))
        build = Build.from_ipa(ipa)
        publish(build, ipa, public, base)
    print(f"published: {build.name}")

    serve(public, base, build, tailscale, minutes)
    return 0


@dataclass(frozen=True)
class Phone:
    identifier: str
    udid:       str
    name:       str

    @classmethod
    def from_device(cls, device: dict[str, Any]) -> Self | None:
        """
        An iPhone connected by cable, from one entry of devicectl's device list; None for anything else
        """
        hardware = device.get("hardwareProperties") or {}
        if hardware.get("deviceType") != "iPhone" or (device.get("connectionProperties") or {}).get("transportType") != "wired":
            return None
        identifier = str(device.get("identifier", ""))
        return cls(identifier, str(hardware.get("udid", identifier)), str((device.get("deviceProperties") or {}).get("name", "iPhone")))

    def answers_to(self, wanted: str) -> bool:
        return wanted in (self.identifier, self.udid, self.name)

    def __str__(self) -> str:
        return f"{self.name} ({self.udid})"


def usb_iphone(layout: Layout, device: str | None) -> int:
    """
    The latest FXIsoscope, downloaded and checked, then installed on an iPhone connected by cable; the .ipa is kept either way
    """
    keep = layout.own / USB_DIR
    keep.mkdir(parents=True, exist_ok=True)
    ipa   = Release.from_github(ISOSCOPE).download(keep)
    build = Build.from_ipa(ipa)
    for old in keep.glob("*.ipa"):
        if old != ipa:
            old.unlink()
    print(f"downloaded: {ipa}")

    if not (found := probe(["xcrun", "--find", "devicectl"])) or found.returncode != 0:
        raise Failure(f"Xcode's devicectl isn't available here, so this can't install over the cable; the .ipa is kept at {ipa}: "
                      "install it with Apple Configurator (connect the iPhone, then add the app from that file)")
    phone = choose(connected_phones(), device)
    print(f"installing {build.name} on {phone}")

    if not (done := probe(["xcrun", "devicectl", "device", "install", "app", "--device", phone.identifier, str(ipa)], timeout=INSTALL_WAIT)):
        raise Failure(f"devicectl didn't run or finish installing on {phone}; the .ipa is kept at {ipa}")
    if done.returncode != 0:
        raise Failure(refusal((done.stderr or done.stdout).strip(), phone))
    print(f"installed {build.version} ({build.number}) on {phone}")
    return 0


def connected_phones() -> list[Phone]:
    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as tmp:
        listing = Path(tmp) / "devices.json"
        if not (done := probe(["xcrun", "devicectl", "list", "devices", "--json-output", str(listing)])) or done.returncode != 0:
            raise Failure(f"devicectl couldn't list the devices: {((done.stderr or done.stdout) if done else 'it did not run').strip()}")
        try:
            return [phone for entry in json.loads(listing.read_text(encoding="utf-8"))["result"]["devices"] if (phone := Phone.from_device(entry))]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise Failure("devicectl's device list wasn't in the form expected") from None


def choose(phones: list[Phone], wanted: str | None) -> Phone:
    listed = ", ".join(str(p) for p in phones) or "none"
    if wanted:
        if matching := [p for p in phones if p.answers_to(wanted)]:
            return matching[0]
        raise Failure(f"no iPhone connected by cable is {wanted!r}; connected: {listed}")
    if not phones:
        raise Failure("no iPhone is connected by cable; connect it, unlock it, and tap Trust if it asks")
    if len(phones) > 1:
        raise Failure(f"several iPhones are connected; choose one with --device (name, UDID or identifier): {listed}")
    return phones[0]


def refusal(said: str, phone: Phone) -> str:
    if PROFILE.search(said):
        return (f"{phone.name} wouldn't take it: its UDID {phone.udid} is probably not in this build's provisioning profile; "
                f"register that UDID in the Apple developer account and have a build made that includes it\ndevicectl said: {said}")
    return f"devicectl couldn't install on {phone}: {said}"


def publish(build: Build, ipa: Path, public: Path, base: str) -> None:
    """
    The .ipa first and the manifest last, so the phone never reads a manifest naming a file not there yet
    """
    (builds := public / "builds").mkdir(parents=True, exist_ok=True)
    staged = builds / f".{build.name}.part"
    shutil.copyfile(ipa, staged)
    staged.replace(builds / build.name)
    if build.icon:
        replace(public / "icon.png", build.icon)
    replace(public / "index.html", page(build, base).encode())
    replace(public / "manifest.plist", manifest(build, base))
    for old in builds.glob("*.ipa"):
        if old.name != build.name:
            old.unlink()


def manifest(build: Build, base: str) -> bytes:
    assets = [{"kind": "software-package", "url": f"{base}/builds/{build.name}"}]
    if build.icon:
        assets += [{"kind": kind, "needs-shine": False, "url": f"{base}/icon.png"}
                   for kind in ("display-image", "full-size-image")]
    return plistlib.dumps({"items": [{
        "assets":   assets,
        "metadata": {"bundle-identifier": BUNDLE_ID, "bundle-version": build.number,
                     "kind": "software", "platform-identifier": "com.apple.platform.iphoneos",
                     "title": "FXIsoscope"},
    }]})


def page(build: Build, base: str) -> str:
    install = html.escape(f"itms-services://?action=download-manifest&url={base}/manifest.plist")
    icon    = f'<img src="{base}/icon.png" alt="" width="96" height="96">' if build.icon else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FXIsoscope</title>
<style>
  body {{ font-family: system-ui; text-align: center; padding: 3em 1.5em; color-scheme: light dark; }}
  img {{ border-radius: 22px; }}
  a.install {{ display: inline-block; margin: 1.5em 0; padding: 0.9em 1.6em; border-radius: 14px;
               background: #0a84ff; color: white; font-weight: 600; text-decoration: none; }}
  p {{ color: gray; }}
</style>
</head>
<body>
{icon}
<h1>FXIsoscope</h1>
<a class="install" href="{install}">Install latest build</a>
<p>Version {html.escape(build.version)} ({html.escape(build.number)})</p>
<p>Open in Safari, with Tailscale connected. The app installs in the background.</p>
</body>
</html>
"""


def replace(target: Path, content: bytes) -> None:
    staged = target.with_name(f".{target.name}.part")
    staged.write_bytes(content)
    staged.replace(target)


def serve(public: Path, base: str, build: Build, tailscale: str, minutes: Minutes) -> None:
    """
    A local read-only server behind one more path on the tailnet HTTPS port, merged beside any paths already served and removed alone afterwards
    """
    try:
        server = listen(public)
    except OSError as error:
        raise Failure(f"can't serve on 127.0.0.1:{PORT}: {error}") from None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    mount = serve_mount(tailscale)

    try:
        run([*mount, "--bg", f"http://127.0.0.1:{server.server_address[1]}"])
        check(base, build)
        print(f"\nOn the iPhone, with Tailscale connected, open in Safari:\n\n    {base}/\n")
        print(f"serving for {minutes} minutes; Ctrl-C stops it sooner")
        hold(minutes * 60)
        print("stopped serving")
    except KeyboardInterrupt:
        print("\nstopped serving")
    finally:
        attempt([*mount, "off"])
        server.shutdown()
        server.server_close()


def serve_mount(tailscale: str) -> list[str]:
    """
    The serve command for this page's path alone; the port is named, so other paths on it are merged with, never replaced
    """
    return [tailscale, "serve", f"--https={HTTPS_PORT}", f"--set-path={SERVE_PATH}"]


def check(base: str, build: Build) -> None:
    """
    From the tailnet's side: the manifest as XML and the whole .ipa, over HTTPS; a first certificate can take a minute
    """
    for _ in range(6):
        if kind := attempt(["curl", "-fsS", "--noproxy", "*", "--max-time", "60", "-o", "/dev/null",
                            "-w", "%{content_type}", f"{base}/manifest.plist"]):
            break
        time.sleep(10)
    if not (kind or "").startswith("text/xml"):
        raise Failure(f"the manifest came back as {kind or 'nothing'}, not text/xml")
    headers = attempt(["curl", "-fsS", "--noproxy", "*", "--max-time", "60", "-I", f"{base}/builds/{build.name}"]) or ""
    if not (size := re.search(r"(?im)^content-length:\s*(\d+)", headers)) or int(size.group(1)) != build.size:
        raise Failure(f"the .ipa isn't downloadable whole over HTTPS ({headers.strip()[:200]})")
    print("check: the manifest is served as XML, and the .ipa whole, over HTTPS")


def tailscale_path() -> str:
    if found := shutil.which("tailscale") or next((p for p in TAILSCALES if Path(p).exists()), None):
        return found
    raise Failure("Tailscale isn't installed; the iPhone reaches this Mac only over the tailnet")


def tailnet_host(tailscale: str) -> str:
    try:
        return json.loads(run([tailscale, "status", "--json"]))["Self"]["DNSName"].rstrip(".")
    except (json.JSONDecodeError, KeyError, TypeError):
        raise Failure("tailscale status gave no DNS name for this Mac; is Tailscale connected?") from None


# MARK: Running

def run(command: list[str], env: dict[str, str] | None = None) -> str:
    result = subprocess.run(command, check=False, text=True, capture_output=True, env=env)
    if result.returncode != 0:
        raise Failure(f"{' '.join(command[:3])} failed: {(result.stderr or result.stdout).strip()}")
    return result.stdout


def attempt(command: list[str], env: dict[str, str] | None = None, timeout: float = 90) -> str | None:
    """
    The command's output, or None if it failed, couldn't start or took too long; stdin is closed, so nothing waits on it
    """
    try:
        result = subprocess.run(command, check=False, text=True, capture_output=True, env=env,
                                stdin=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def probe_data(command: list[str], layout: Layout) -> subprocess.CompletedProcess[str] | None:
    """
    A program's --check-data, run from an empty folder so it reads only production data, never this repo's tmp
    """
    with tempfile.TemporaryDirectory(prefix="fx-agents-install-") as neutral:
        return probe([*command, CHECK_DATA], layout.check_env(), CHECK_LIMIT, cwd=neutral)


def probe(command: list[str], env: dict[str, str] | None = None, timeout: float = CHECK_LIMIT, cwd: str | None = None) -> subprocess.CompletedProcess[str] | None:
    """
    The finished command with its exit code and output, or None if it couldn't start or took too long; stdin is closed
    """
    try:
        return subprocess.run(command, check=False, text=True, capture_output=True, env=env, stdin=subprocess.DEVNULL, timeout=timeout, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired):
        return None


def hold(seconds: float) -> None:
    time.sleep(seconds)


def listen(public: Path) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", PORT), partial(Handler, directory=str(public)))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
