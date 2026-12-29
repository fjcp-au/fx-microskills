"""
fx-agents-install against fake releases, installing under a temporary prefix: never the real home directory
"""

import hashlib
import importlib.util
import io
import json
import os
import plistlib
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import zipfile

from collections import abc
from dataclasses import dataclass, field
from pathlib     import Path
from types       import ModuleType
from typing      import Any

import pytest


STAMP  = "20261116070000"
SCRIPT = Path(__file__).parent.parent / "skills" / "fx-agents-install" / "fx-agents-install.py"


def load() -> ModuleType:
    spec   = importlib.util.spec_from_file_location("fx_agents_install", SCRIPT)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)                  # type: ignore[union-attr]
    return module


@dataclass
class FakeServer:
    """
    Stands in for the local HTTP server: the sandbox lets no test bind a port
    """
    public:        Path
    server_address: tuple[str, int] = ("127.0.0.1", 8793)
    closed:        bool            = False

    def serve_forever(self) -> None: ...
    def shutdown(self) -> None: ...

    def server_close(self) -> None:
        self.closed = True


@dataclass
class World:
    """
    Fake GitHub releases, uv and tailscale; the commands they were asked to run
    """
    mod:       ModuleType
    home:      Path
    releases:  dict[str, tuple[str, dict[str, bytes]]] = field(default_factory=dict)
    calls:     list[list[str]]                         = field(default_factory=list)
    envs:      list[dict[str, str] | None]             = field(default_factory=list)
    curl:      dict[str, str | None]                   = field(default_factory=dict)
    held:      list[float]                             = field(default_factory=list)
    interrupt: bool                                    = False
    tailscale: str | None                              = '{"Self": {"DNSName": "work-mac.tailnet.ts.net."}}'
    corrupt:   str | None                              = None
    uv_tools:  str | None                              = ""
    real:      Any                                     = None
    servers:   list[FakeServer]                        = field(default_factory=list)
    port_free: bool                                    = True
    checks:    dict[str, tuple[int, str, str] | None]  = field(default_factory=dict)
    probed:    list[tuple[list[str], dict[str, str] | None]] = field(default_factory=list)
    cwds:      list[str | None] = field(default_factory=list)
    pgrep:     int | None                              = 1
    pgreps:    list[list[str]]                         = field(default_factory=list)
    xcode:     bool                                    = True
    ipa_file:  Path                                    = Path("FXIsoscope-1.9.0-42.ipa")
    listing:   tuple[int, str, str] | None             = (0, '{"result": {"devices": []}}', "")
    install:   tuple[int, str, str] | None             = (0, "", "")
    xcalls:    list[tuple[list[str], float]]           = field(default_factory=list)
    clashes:   dict[str, tuple[int, str] | None]       = field(default_factory=dict)
    spaces:    list[Path]                              = field(default_factory=list)

    def xcrun(self, command: list[str], timeout: float) -> subprocess.CompletedProcess[str] | None:
        """
        Xcode's devicectl, faked: whether it is there, the devices it lists, and what installing does; nothing ever reaches a phone
        """
        self.xcalls.append((command, timeout))
        match command:
            case ["xcrun", "--find", "devicectl"]:
                return subprocess.CompletedProcess(command, 0 if self.xcode else 1, "/Xcode/devicectl\n" if self.xcode else "", "")
            case ["xcrun", "devicectl", "list", "devices", "--json-output", out]:
                if self.listing is None:
                    return None
                if self.listing[0] == 0:
                    Path(out).write_text(self.listing[1], encoding="utf-8")
                return subprocess.CompletedProcess(command, self.listing[0], "", self.listing[2])
            case _:
                return None if self.install is None else subprocess.CompletedProcess(command, *self.install)

    def probe(self, command: list[str], env: dict[str, str] | None = None, timeout: float = 60, cwd: str | None = None) -> subprocess.CompletedProcess[str] | None:
        """
        A program's --check-data, answered by name: (exit code, stdout, stderr), or None for one that wouldn't run; by default it lacks the flag
        """
        if command[0] == "xcrun":
            return self.xcrun(command, timeout)
        if command[0] == "pgrep":
            self.pgreps.append(command)
            return None if self.pgrep is None else subprocess.CompletedProcess(command, self.pgrep, "", "")
        if "--check-clashes" in command:
            self.probed.append((command, env))
            answer = self.clashes.get("after" if "XDG_CONFIG_HOME" in (env or {}) else "before", (0, ""))
            return None if answer is None else subprocess.CompletedProcess(command, answer[0], answer[1], "")
        self.probed.append((command, env))
        self.cwds.append(cwd)
        if (answer := self.checks.get(Path(command[-2]).name, (2, "", "error: unexpected argument '--check-data' found"))) is None:
            return None
        return subprocess.CompletedProcess(command, answer[0], answer[1], answer[2])

    def listen(self, public: Path) -> FakeServer:
        if not self.port_free:
            raise OSError(48, "Address already in use")
        self.servers.append(server := FakeServer(public))
        return server

    def release(self, repo: str, tag: str, files: dict[str, bytes], sums: bool = True) -> None:
        if sums:
            files = files | {"SHA256SUMS": "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in files.items()).encode()}
        self.releases[f"fjcp-au/{repo}"] = (tag, files)

    def run(self, command: list[str], env: dict[str, str] | None = None) -> str:
        self.calls.append(command)
        self.envs.append(env)
        match command:
            case ["gh", "release", "view", "--repo", slug, "--json", _, *named]:
                if slug not in self.releases or (named and named[0] != self.releases[slug][0]):
                    raise self.mod.Failure("release not found")
                tag, files = self.releases[slug]
                return json.dumps({"tagName": tag, "assets": [{"name": n} for n in files]})
            case ["gh", "release", "download", tag, "--repo", slug, "--dir", into, *rest]:
                patterns = [rest[i + 1] for i, token in enumerate(rest) if token == "--pattern"]
                for name in patterns:
                    data = self.releases[slug][1][name]
                    Path(into, name).write_bytes(data + b"tampered" if name == self.corrupt else data)
                return ""
            case ["uv", *_]:
                return ""
            case [path, "serve", *_] if "tailscale" in path:
                return ""
            case [path, "status", "--json"] if "tailscale" in path:
                if self.tailscale is None:
                    raise self.mod.Failure("tailscale status failed")
                return self.tailscale
            case _:
                return subprocess.run(command, check=True, capture_output=True, text=True).stdout

    def attempt(self, command: list[str], env: dict[str, str] | None = None, timeout: float = 90) -> str | None:
        """
        A program's --version really runs (the fake binaries are shell scripts); uv and curl are faked
        """
        self.calls.append(command)
        self.envs.append(env)
        match command:
            case [_, "--version"]:         return self.real(command, timeout=timeout)
            case ["uv", "tool", "list"]: return self.uv_tools
            case _:                       return self.curl.get(command[-1])

    def hold(self, seconds: float) -> None:
        self.held.append(seconds)
        if self.interrupt:
            raise KeyboardInterrupt

    def main(self, *argv: str) -> int:
        sys.argv = ["fx-agents-install", *argv, "--prefix", str(self.home)]
        return self.mod.main()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    mod = load()
    w   = World(mod=mod, home=tmp_path / "home", real=mod.attempt)
    monkeypatch.setattr(mod, "run", w.run)
    monkeypatch.setattr(mod, "attempt", w.attempt)
    monkeypatch.setattr(mod, "hold", w.hold)
    monkeypatch.setattr(mod, "probe", w.probe)
    monkeypatch.setattr(mod, "utc_stamp", lambda: STAMP)
    monkeypatch.setattr(mod, "listen", w.listen)
    monkeypatch.setattr(mod.shutil, "which", lambda name, path=None: f"/opt/fake/{name}")
    monkeypatch.setattr(mod, "microspaces", lambda macrospace: w.spaces)
    monkeypatch.setattr(mod.time, "sleep", lambda seconds: None)
    return w


# MARK: Building fake assets

def tarball(entries: dict[str, bytes | str | None]) -> bytes:
    """
    bytes are files, a str is a link to that target, None is a directory
    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, content in entries.items():
            info = tarfile.TarInfo(name)
            match content:
                case None:
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    tar.addfile(info)
                case str(target):
                    info.type, info.linkname = tarfile.SYMTYPE, target
                    tar.addfile(info)
                case bytes(data):
                    info.size, info.mode = len(data), 0o644
                    tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def app_zip(tmp: Path, app: str, version: str, binary: bytes | None = None, plist: bytes | None = None) -> bytes:
    """
    binary is the app's own program, named after the app in its plist
    """
    bundle = tmp / "build" / f"{app}.app" / "Contents"
    bundle.mkdir(parents=True)
    info   = {"CFBundleShortVersionString": version} | ({"CFBundleExecutable": app} if binary is not None else {})
    (bundle / "Info.plist").write_bytes(plistlib.dumps(info) if plist is None else plist)
    if binary is not None:
        (bundle / "MacOS").mkdir()
        (bundle / "MacOS" / app).write_bytes(binary)
    zipped = tmp / f"{app}.zip"
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(bundle.parent), str(zipped)], check=True)
    return zipped.read_bytes()


def ipa(bundle_id: str = "au.fjcp.fx-isoscope", icon: bool = True, app: bool = True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if app:
            archive.writestr("Payload/FXIsoscope.app/Info.plist", plistlib.dumps({
                "CFBundleIdentifier": bundle_id, "CFBundleShortVersionString": "1.9.0", "CFBundleVersion": "42"}))
        if icon:
            archive.writestr("Payload/FXIsoscope.app/AppIcon60x60@2x.png", b"png")
    return buffer.getvalue()


def program(says: str) -> bytes:
    """
    A fake binary: a script that answers --version as the real ones do
    """
    return f"#!/bin/sh\necho '{says}'\n".encode()


SKILLS = {"AGENTS.md": b"# agents\n", "rules": None, "rules/r.md": b"r", "skills": None, "skills/s": None,
          "skills/s/SKILL.md": b"s", "safe-scripts": None, "safe-scripts/a.py": b"a", "unsafe-scripts": None}


# MARK: Rust programs

def test_installs_programs_and_aliases_into_cargo_bin(world: World) -> None:
    world.release("fx-microtoolbox", "v1.70.2", {
        "fx-microtoolbox-1.70.2-aarch64-apple-darwin.tar.gz": tarball({"fx-microtoolbox": b"bin", "mica": "fx-microtoolbox"}),
    })
    (bin_dir := world.home / ".cargo" / "bin").mkdir(parents=True)
    (bin_dir / "fx-microtoolbox").write_bytes(b"old")

    assert world.main("mito") == 0

    assert (bin_dir / "fx-microtoolbox").read_bytes() == b"bin"
    assert os.access(bin_dir / "fx-microtoolbox", os.X_OK)
    assert os.readlink(bin_dir / "mica") == "fx-microtoolbox"
    assert not (world.home / ".local/share/fx-agents-install").exists()


def test_skips_macos_metadata_in_a_tarball(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.70.2", {
        "fx-microtoolbox-1.70.2-aarch64-apple-darwin.tar.gz": tarball({
            "./._.": b"meta", "./fx-microtoolbox": b"bin", "./._fx-microtoolbox": b"meta", "./.DS_Store": b"ds",
        }),
    })

    assert world.main("mito") == 0

    assert sorted(p.name for p in (world.home / ".cargo" / "bin").iterdir()) == ["fx-microtoolbox"]
    err = capsys.readouterr().err
    assert "warning: skipped macOS metadata in fx-microtoolbox-1.70.2-aarch64-apple-darwin.tar.gz" in err
    assert "._fx-microtoolbox" in err and ".DS_Store" in err


def test_skips_macos_metadata_in_the_skills_tarball(world: World) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS | {"rules/._r.md": b"m", "._AGENTS.md": b"m"})})

    assert world.main("misk") == 0

    current = world.home / ".local/share/fx-microskills/current"
    assert not (current / "._AGENTS.md").exists() and not (current / "rules" / "._r.md").exists()


def test_skips_what_is_up_to_date_unless_forced(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"fx-microtoolbox": program("fx-microtoolbox 1.0.0 [R]")})})
    assert world.main("fx-microtoolbox") == 0
    downloads = lambda: sum(c[:3] == ["gh", "release", "download"] for c in world.calls)

    assert world.main("mito") == 0
    assert "1.0.0 is up to date" in capsys.readouterr().out
    assert downloads() == 1

    assert world.main("mito", "--force") == 0
    assert downloads() == 2


def test_refuses_a_tarball_with_subdirectories(world: World) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"bin": None, "bin/x": b"x"})})

    assert world.main("mito") == 1
    assert not (world.home / ".cargo" / "bin").exists()


def test_refuses_an_alias_that_isnt_a_sibling(world: World) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"a": b"a", "b": "./sub/a"})})

    assert world.main("mito") == 1


def test_refuses_a_tarball_escaping_its_directory(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"../evil": b"x"})})

    assert world.main("mito") == 1
    assert "can't unpack" in capsys.readouterr().err


# MARK: Checking

def test_refuses_an_asset_that_doesnt_match_its_sum(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    name = "fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz"
    world.release("fx-microtoolbox", "v1.0.0", {name: tarball({"fx-microtoolbox": b"1"})})
    world.corrupt = name

    assert world.main("mito") == 1
    assert "doesn't match its sum" in capsys.readouterr().err
    assert not (world.home / ".cargo").exists()


def test_refuses_an_asset_the_sums_dont_list(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    name = "fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz"
    world.release("fx-microtoolbox", "v1.0.0", {name: b"x", "SHA256SUMS": b"abc  other\n\njunk\n"}, sums=False)

    assert world.main("mito") == 1
    assert "doesn't list" in capsys.readouterr().err


def test_accepts_shasums_binary_mode_marker(world: World) -> None:
    name = "fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz"
    data = tarball({"fx-microtoolbox": b"1"})
    world.release("fx-microtoolbox", "v1.0.0", {name: data, "SHA256SUMS": f"{hashlib.sha256(data).hexdigest().upper()} *{name}\n".encode()}, sums=False)

    assert world.main("mito") == 0


def test_refuses_a_release_without_sums(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": b"x"}, sums=False)

    assert world.main("mito") == 1
    assert "has no SHA256SUMS" in capsys.readouterr().err


def test_says_when_a_release_has_no_asset_yet(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {})

    assert world.main("mito") == 1
    assert "isn't published yet" in capsys.readouterr().err


# MARK: The harness's shipped files

def defaults(version: str, body: bytes = b"[toolbox]\nx = 1\n") -> bytes:
    """
    A microspace.toml as fx-microharness ships it: a header whose sha256 covers the bytes after its line
    """
    header = f"# fx-microharness {version} shipped defaults, sha256 {hashlib.sha256(body).hexdigest()} --- do not edit: put changes in microspace.local.toml\n"
    return header.encode() + body


def system_prompt(version: str, body: bytes = b"# System prompt\n") -> bytes:
    header = f"<!-- fx-microharness {version} shipped system prompt, sha256 {hashlib.sha256(body).hexdigest()} --- do not edit: put changes in SYSTEM-PROMPT.local.md -->\n"
    return header.encode() + body


def shipped(version: str) -> dict[str, bytes]:
    return {"microspace.toml": defaults(version), "SYSTEM-PROMPT.md": system_prompt(version)}


def harness(world: World, version: str, files: dict[str, bytes | None] | None = None) -> None:
    """
    A release; files replaces shipped ones (None leaves one out)
    """
    contents: dict[str, bytes | str | None] = {"fx-microharness": program(f"fx-microharness {version}"), "mica": "fx-microharness"}
    contents |= {n: b for n, b in (shipped(version) | (files or {})).items() if b is not None}
    world.release("fx-microharness", f"v{version}", {f"fx-microharness-{version}-aarch64-apple-darwin.tar.gz": tarball(contents)})


@pytest.fixture
def config(world: World) -> Path:
    return world.home / ".config" / "fx-agents"


@pytest.mark.parametrize("config_exists", [True, False])
def test_puts_the_shipped_files_in_the_user_config_not_cargo_bin(world: World, config: Path, capsys: pytest.CaptureFixture[str], config_exists: bool) -> None:
    if config_exists:
        config.mkdir(parents=True)
    harness(world, "1.91.0")

    assert world.main("miha") == 0

    assert sorted(p.name for p in (world.home / ".cargo" / "bin").iterdir()) == ["fx-microharness", "mica"]
    assert sorted(p.name for p in config.iterdir()) == ["SYSTEM-PROMPT.md", "microspace.toml"]
    assert (config / "microspace.toml").read_bytes() == defaults("1.91.0")
    assert (config / "SYSTEM-PROMPT.md").read_bytes() == system_prompt("1.91.0")
    assert (config / "microspace.toml").stat().st_mode & 0o777 == 0o644
    capsys.readouterr()
    assert world.main("--list") == 0
    assert listing(capsys.readouterr().out)["fx-microharness"] == ["1.91.0", "1.91.0"]


def old_shipped(name: str) -> bytes:
    return defaults("1.90.0", b"old = true\n") if name == "microspace.toml" else system_prompt("1.90.0", b"# Old prompt\n")


@pytest.mark.parametrize("name", ["microspace.toml", "SYSTEM-PROMPT.md"])
def test_replaces_an_unedited_shipped_file(world: World, config: Path, name: str) -> None:
    config.mkdir(parents=True)
    (config / name).write_bytes(old_shipped(name))
    harness(world, "1.91.0")

    assert world.main("miha") == 0
    assert (config / name).read_bytes() == shipped("1.91.0")[name]


@pytest.mark.parametrize(("name", "local"), [("microspace.toml", "microspace.local.toml"), ("SYSTEM-PROMPT.md", "SYSTEM-PROMPT.local.md")])
@pytest.mark.parametrize(("mine", "why"), [("edited", "it's edited"), ("headerless", "it has no shipped header")])
def test_keeps_an_edited_or_headerless_shipped_file(world: World, config: Path, capsys: pytest.CaptureFixture[str], name: str, local: str, mine: str, why: str) -> None:
    config.mkdir(parents=True)
    content = old_shipped(name) + b"mine\n" if mine == "edited" else b"mine\n"
    (config / name).write_bytes(content)
    harness(world, "1.91.0")

    assert world.main("miha") == 0

    assert (config / name).read_bytes() == content
    assert (world.home / ".cargo" / "bin" / "fx-microharness").exists()
    out, err = capsys.readouterr()
    assert f"warning: kept {config / name}, not the release's; {why}: move your changes into {local}" in err
    assert f"kept {config / name}" in out


def test_installs_again_when_the_shipped_defaults_are_missing(world: World, config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    harness(world, "1.91.0")
    assert world.main("miha") == 0
    assert world.main("miha") == 0
    assert "1.91.0 is up to date" in capsys.readouterr().out
    (config / "microspace.toml").unlink()

    assert world.main("--list") == 0
    assert listing(capsys.readouterr().out)["fx-microharness"] == [f"1.91.0, without its shipped defaults in {config}", "1.91.0", "update available"]
    assert world.main("miha") == 0
    assert (config / "microspace.toml").exists()


@pytest.mark.parametrize(("files", "said"), [
    ({"microspace.toml": "fx-microharness"},                       "has no microspace.toml"),
    ({"SYSTEM-PROMPT.md": system_prompt("1.91.0") + b"tampered"}, "SYSTEM-PROMPT.md doesn't match its header"),
    ({"microspace.toml": defaults("1.91.0") + b"tampered"},       "microspace.toml doesn't match its header"),
])
def test_refuses_a_release_without_its_whole_files(world: World, config: Path, capsys: pytest.CaptureFixture[str], files: dict[str, bytes | None], said: str) -> None:
    harness(world, "1.91.0", files)

    assert world.main("miha") == 1

    assert said in capsys.readouterr().err
    assert not config.exists()
    assert not (world.home / ".cargo" / "bin").exists()


def test_installs_a_release_that_leaves_its_shipped_files_to_microskills(world: World, config: Path) -> None:
    harness(world, "1.91.0", {"microspace.toml": None, "SYSTEM-PROMPT.md": None})

    assert world.main("miha") == 0

    assert (world.home / ".cargo" / "bin" / "fx-microharness").exists()
    assert not config.exists()


@pytest.mark.parametrize("name", ["microspace.toml", "SYSTEM-PROMPT.md"])
def test_a_shipped_file_that_is_a_link_is_left_alone(world: World, config: Path, name: str) -> None:
    config.mkdir(parents=True)
    (target := world.home / "elsewhere").write_bytes(old_shipped(name))
    (config / name).symlink_to(target)
    harness(world, "1.91.0")

    assert world.main("miha") == 0

    assert (config / name).is_symlink()
    assert target.read_bytes() == old_shipped(name)


@pytest.mark.parametrize(("xdg", "base"), [("/xdg/config", Path("/xdg/config")), ("", Path.home() / ".config"), (None, Path.home() / ".config")])
def test_the_real_home_follows_xdg_config_home(world: World, monkeypatch: pytest.MonkeyPatch, xdg: str | None, base: Path) -> None:
    if xdg is None:
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", xdg)

    assert world.mod.Layout.from_environment().config == base / "fx-agents"


# MARK: Apps

def test_replaces_an_app_bundle(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-macroscope", "v1.31.0", {"FXMacroscope-1.31.0.zip": app_zip(tmp_path, "FXMacroscope", "1.31.0"), "fx-macroscope-cli-1.31.0.tar.gz": tarball({"macs": b"x"})})
    (old := world.home / "Applications" / "FXMacroscope.app" / "Contents").mkdir(parents=True)
    (old / "stale").write_text("x")

    assert world.main("macs") == 0

    bundle = world.home / "Applications" / "FXMacroscope.app"
    assert plistlib.loads((bundle / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"] == "1.31.0"
    assert not (bundle / "Contents" / "stale").exists()
    assert sorted(p.name for p in (world.home / "Applications").iterdir()) == ["FXMacroscope.app"]
    assert "relaunch FXMacroscope" in capsys.readouterr().out


def test_says_plainly_when_the_replaced_app_is_running(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-macroscope", "v1.31.0", {"FXMacroscope-1.31.0.zip": app_zip(tmp_path, "FXMacroscope", "1.31.0"), "fx-macroscope-cli-1.31.0.tar.gz": tarball({"macs": b"x"})})
    (world.home / "Applications" / "FXMacroscope.app" / "Contents").mkdir(parents=True)
    world.curl[f"{world.home}/Applications/FXMacroscope.app/Contents/MacOS/"] = "4242\n"  # the fake `attempt` answers pgrep from the same table as curl, keyed on the last argument

    assert world.main("macs") == 0

    out = capsys.readouterr().out
    assert "FXMacroscope is running the old version: relaunch it (its folder pickers won't work until you do)" in out
    assert "relaunch FXMacroscope to use it" not in out


def test_another_running_app_isnt_told_about_folder_pickers(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "FXNanovisor", "2.0.0")})
    (world.home / "Applications" / "FXNanovisor.app" / "Contents").mkdir(parents=True)
    world.curl[f"{world.home}/Applications/FXNanovisor.app/Contents/MacOS/"] = "4242\n"

    assert world.main("navi") == 0

    out = capsys.readouterr().out
    assert "FXNanovisor is running the old version: relaunch it to use the new one" in out
    assert "folder pickers" not in out


def test_installs_the_apps_commands_into_local_bin(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("PATH", f"/usr/bin{os.pathsep}{world.home / '.local' / 'bin'}")
    world.release("fx-macroscope", "v1.31.0", {
        "FXMacroscope-1.31.0.zip":           app_zip(tmp_path, "FXMacroscope", "1.31.0"),
        "fx-macroscope-cli-1.31.0.tar.gz":   tarball({"./macs": b"#!/bin/sh\n", "./._macs": b"meta"}),
    })
    (local_bin := world.home / ".local" / "bin").mkdir(parents=True)
    (local_bin / "macs").write_text("old")

    assert world.main("macs") == 0

    assert (local_bin / "macs").read_bytes() == b"#!/bin/sh\n"
    assert os.access(local_bin / "macs", os.X_OK)
    assert sorted(p.name for p in local_bin.iterdir()) == ["macs"]
    assert (world.home / "Applications" / "FXMacroscope.app").is_dir()
    out, err = capsys.readouterr()
    assert f"macs into {local_bin}" in out
    assert "isn't on PATH" not in err


def test_warns_when_local_bin_isnt_on_path(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("PATH", "/usr/bin")
    world.release("fx-macroscope", "v1.31.0", {
        "FXMacroscope-1.31.0.zip":         app_zip(tmp_path, "FXMacroscope", "1.31.0"),
        "fx-macroscope-cli-1.31.0.tar.gz": tarball({"macs": b"x"}),
    })

    assert world.main("macs") == 0
    assert "isn't on PATH" in capsys.readouterr().err


def test_refuses_a_release_without_the_apps_commands(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-macroscope", "v1.30.0", {"FXMacroscope-1.30.0.zip": app_zip(tmp_path, "FXMacroscope", "1.30.0")})

    assert world.main("macs") == 1
    assert "has no fx-macroscope-cli-1.30.0.tar.gz; it isn't published yet" in capsys.readouterr().err
    assert not (world.home / ".local" / "bin").exists()


def test_strips_macos_metadata_from_an_app_zip(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("FXMacroscope.app/Contents/Info.plist", plistlib.dumps({"CFBundleShortVersionString": "1.31.0"}))
        archive.writestr("FXMacroscope.app/.DS_Store", b"ds")
        archive.writestr("FXMacroscope.app/Contents/.DS_Store", b"ds")
    world.release("fx-macroscope", "v1.31.0", {"FXMacroscope-1.31.0.zip": buffer.getvalue(), "fx-macroscope-cli-1.31.0.tar.gz": tarball({"macs": b"x"})})

    assert world.main("macs") == 0

    bundle = world.home / "Applications" / "FXMacroscope.app"
    assert not [p for p in bundle.rglob("*") if p.name == ".DS_Store" or p.name.startswith("._")]
    assert "skipped macOS metadata in FXMacroscope-1.31.0.zip" in capsys.readouterr().err


def test_installs_an_app_for_the_first_time(world: World, tmp_path: Path) -> None:
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "FXNanovisor", "2.0.0")})

    assert world.main("navi") == 0
    assert (world.home / "Applications" / "FXNanovisor.app" / "Contents" / "Info.plist").exists()


def test_refuses_a_zip_without_the_app(world: World, tmp_path: Path) -> None:
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "Other", "2.0.0")})

    assert world.main("navi") == 1
    assert list((world.home / "Applications").iterdir()) == []


# MARK: The wheel

def test_installs_the_wheel_with_uv_under_the_prefix(world: World) -> None:
    wheel = "fx_macromail-1.30.0-py3-none-any.whl"
    world.release("fx-macromail", "v1.30.0", {wheel: b"wheel"})

    assert world.main("mama") == 0

    index = next(i for i, c in enumerate(world.calls) if c[:3] == ["uv", "tool", "install"])
    assert world.calls[index][:4] == ["uv", "tool", "install", "--force"]
    assert world.calls[index][4].endswith(wheel)
    assert world.envs[index]["UV_TOOL_BIN_DIR"] == str(world.home / ".local" / "bin")


def test_the_real_home_leaves_uvs_own_directories() -> None:
    mod = load()
    env = mod.Layout(Path.home()).uv_env()

    assert env.get("UV_TOOL_BIN_DIR") == os.environ.get("UV_TOOL_BIN_DIR")


# MARK: fx-microskills

def test_installs_skills_and_links_the_config(world: World) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})

    assert world.main("misk") == 0

    share, config = world.home / ".local/share/fx-microskills", world.home / ".config/fx-agents"
    assert os.readlink(share / "current") == "1.4.0"
    assert (config / "AGENTS.md").read_text() == "# agents\n"
    assert (config / "skills" / "s" / "SKILL.md").exists()
    assert os.readlink(config / "rules") == str(share / "current" / "rules")


def test_a_new_version_moves_current_and_keeps_the_links(world: World) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})
    assert world.main("misk") == 0
    world.release("fx-microskills", "v1.5.0", {"fx-microskills-1.5.0.tar.gz": tarball(SKILLS | {"AGENTS.md": b"# new\n"})})

    assert world.main("misk") == 0

    assert os.readlink(world.home / ".local/share/fx-microskills/current") == "1.5.0"
    assert (world.home / ".config/fx-agents/AGENTS.md").read_text() == "# new\n"


def assert_no_link_nested_in_a_shipped_folder(world: World) -> None:
    share, config = world.home / ".local/share/fx-microskills", world.home / ".config/fx-agents"
    for version in (p for p in share.iterdir() if p.is_dir() and not p.is_symlink()):
        assert not [p for p in version.rglob("*") if p.is_symlink()], version
    assert all((config / n).is_symlink() and not (config / n / n).is_symlink() for n in world.mod.CONFIG_LINKS if n not in world.mod.SHIPPED)


def install_for_real(world: World, capsys: pytest.CaptureFixture[str], *argv: str) -> None:
    capsys.readouterr()
    assert world.main("misk", *argv) == 0
    assert "up to date" not in capsys.readouterr().out


def install_routes_never_nest_a_link(world: World, capsys: pytest.CaptureFixture[str], prepare: abc.Callable[[], None]) -> None:
    prepare()
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})
    install_for_real(world, capsys)
    install_for_real(world, capsys, "--force")
    world.release("fx-microskills", "v1.5.0", {"fx-microskills-1.5.0.tar.gz": tarball(SKILLS)})
    install_for_real(world, capsys)
    assert_no_link_nested_in_a_shipped_folder(world)


def test_installing_twice_and_upgrading_nests_no_link(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    install_routes_never_nest_a_link(world, capsys, lambda: None)


def test_a_dangling_current_nests_no_link(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    def prepare() -> None:
        (share := world.home / ".local/share/fx-microskills").mkdir(parents=True)
        (share / "current").symlink_to("0.0.0")
    install_routes_never_nest_a_link(world, capsys, prepare)


def test_config_links_already_pointing_at_current_nest_no_link(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    def prepare() -> None:
        (share := world.home / ".local/share/fx-microskills").mkdir(parents=True)
        (config := world.home / ".config/fx-agents").mkdir(parents=True)
        for name in (n for n in world.mod.CONFIG_LINKS if n not in world.mod.SHIPPED):
            (config / name).symlink_to(share / "current" / name)
    install_routes_never_nest_a_link(world, capsys, prepare)


def test_a_config_folder_that_is_a_link_nests_no_link(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def prepare() -> None:
        (elsewhere := tmp_path / "elsewhere").mkdir()
        (world.home / ".config").mkdir(parents=True)
        (world.home / ".config/fx-agents").symlink_to(elsewhere)
    install_routes_never_nest_a_link(world, capsys, prepare)


CONFIG_FILES = {"microspace.toml": defaults("1.0.0"), "SYSTEM-PROMPT.md": system_prompt("1.0.0")}


@pytest.mark.parametrize("name", ["microspace.toml", "SYSTEM-PROMPT.md"])
def test_the_repo_ships_each_file_under_a_header_that_matches_it(world: World, name: str) -> None:
    path = Path(__file__).resolve().parent.parent / name
    head, _, body = path.read_bytes().partition(b"\n")
    fresh = re.sub(r"sha256 [0-9a-f]{64}", f"sha256 {hashlib.sha256(body).hexdigest()}", head.decode())

    assert world.mod.Defaults.from_path(path).edits is world.mod.Edits.UNEDITED, f"after an edit, make {name}'s first line:\n{fresh}"
    assert name in world.mod.CONFIG_LINKS


def test_links_the_shipped_files_when_the_release_carries_them(world: World, config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS | CONFIG_FILES)})

    assert world.main("misk") == 0

    share = world.home / ".local/share/fx-microskills"
    for name in world.mod.SHIPPED:
        assert os.readlink(config / name) == str(share / "current" / name)
    assert (config / "microspace.toml").read_bytes() == defaults("1.0.0")
    assert "microspace.toml, SYSTEM-PROMPT.md" in capsys.readouterr().out


def test_does_not_link_the_shipped_files_when_the_release_lacks_them(world: World, config: Path) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})

    assert world.main("misk") == 0

    assert not any((config / name).exists() or (config / name).is_symlink() for name in world.mod.SHIPPED)


def test_installing_again_keeps_the_shipped_links_and_saves_nothing(world: World, config: Path) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS | CONFIG_FILES)})
    assert world.main("misk") == 0
    world.release("fx-microskills", "v1.5.0", {"fx-microskills-1.5.0.tar.gz": tarball(SKILLS | CONFIG_FILES)})

    assert world.main("misk") == 0

    assert (config / "microspace.toml").is_symlink()
    assert not list(config.glob("*.before-link*"))


def test_a_linked_shipped_file_replaces_an_unedited_one(world: World, config: Path) -> None:
    config.mkdir(parents=True)
    (config / "microspace.toml").write_bytes(old_shipped("microspace.toml"))
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS | CONFIG_FILES)})

    assert world.main("misk") == 0

    assert (config / "microspace.toml").is_symlink()
    assert not list(config.glob("*.before-link*"))


def test_a_linked_shipped_file_saves_an_edited_one_without_overwriting_a_saved_copy(world: World, config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config.mkdir(parents=True)
    (config / "microspace.toml").write_bytes(old_shipped("microspace.toml") + b"mine\n")
    (config / "microspace.toml.before-link").write_bytes(b"earlier\n")
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS | CONFIG_FILES)})

    assert world.main("misk") == 0

    assert (config / "microspace.toml").is_symlink()
    assert (config / "microspace.toml.before-link").read_bytes() == b"earlier\n"
    assert (config / "microspace.toml.before-link.2").read_bytes() == old_shipped("microspace.toml") + b"mine\n"
    assert "microspace.toml was edited: your copy is microspace.toml.before-link.2" in capsys.readouterr().out


def test_a_headerless_shipped_file_stays_the_users(world: World, config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config.mkdir(parents=True)
    (config / "SYSTEM-PROMPT.md").write_bytes(b"mine\n")
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS | CONFIG_FILES)})

    assert world.main("misk") == 0

    assert (config / "SYSTEM-PROMPT.md").read_bytes() == b"mine\n"
    assert not (config / "SYSTEM-PROMPT.md").is_symlink()
    assert "left alone SYSTEM-PROMPT.md (not a link)" in capsys.readouterr().out


def test_leaves_a_real_directory_in_the_config_alone(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (config / "rules").mkdir()
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})

    assert world.main("misk") == 0

    assert (config / "rules").is_dir() and not (config / "rules").is_symlink()
    out = capsys.readouterr().out
    assert "left alone rules (not a link)" in out
    assert "linked AGENTS.md, skills, safe-scripts, unsafe-scripts" in out


def test_linking_moves_a_link_into_a_source_checkout_to_current(world: World, tmp_path: Path) -> None:
    (checkout := tmp_path / "fx-microskills").mkdir()
    (checkout / "AGENTS.md").write_text("# source\n")
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (config / "AGENTS.md").symlink_to(checkout / "AGENTS.md")
    layout = world.mod.Layout(world.home, isolated=True)

    said = world.mod.link_config(layout)

    assert os.readlink(config / "AGENTS.md") == str(layout.skills_share / "current" / "AGENTS.md")
    assert f"moved off a checkout: AGENTS.md (was {checkout / 'AGENTS.md'})" in said
    assert "left alone" not in said


def test_linking_removes_the_retired_links_into_a_release_and_keeps_the_others(world: World, tmp_path: Path) -> None:
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    layout = world.mod.Layout(world.home, isolated=True)
    (config / "reported-scripts").symlink_to(layout.skills_share / "current" / "reported-scripts")
    (checkout := tmp_path / "checkout" / "roles").mkdir(parents=True)
    (config / "roles").symlink_to(checkout)

    said = world.mod.link_config(layout)

    assert not os.path.lexists(config / "reported-scripts")
    assert os.readlink(config / "roles") == str(checkout)
    assert "unlinked reported-scripts (moved to fx-agentic-wow)" in said


def test_linking_leaves_a_real_retired_folder_alone(world: World) -> None:
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (config / "roles").mkdir()
    layout = world.mod.Layout(world.home, isolated=True)

    said = world.mod.link_config(layout)

    assert (config / "roles").is_dir()
    assert "unlinked" not in said


def clash_world(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (space := tmp_path / "ms").mkdir()
    world.spaces.append(space)
    monkeypatch.setattr(world.mod, "macrospaces", lambda layout: [tmp_path])
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})
    return space


def test_a_new_clash_refuses_the_skills_install(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    space = clash_world(world, tmp_path, monkeypatch)
    world.clashes["after"] = (1, "skill s: defined in two places\n")

    assert world.main("misk") == 1

    assert "skill s: defined in two places" in capsys.readouterr().err
    assert not (world.home / ".local/share/fx-microskills/current").exists()
    assert not (world.home / ".local/share/fx-microskills/1.4.0").exists()
    command = next(c for c, e in world.probed if "--check-clashes" in c)
    assert command[1:] == ["--check-clashes", "--microspace", str(space)]


def test_a_clash_the_installed_version_already_has_does_not_refuse(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clash_world(world, tmp_path, monkeypatch)
    world.clashes["before"] = world.clashes["after"] = (1, "skill s: defined in two places\n")

    assert world.main("misk") == 0

    assert os.readlink(world.home / ".local/share/fx-microskills/current") == "1.4.0"


def test_a_clash_message_naming_the_staged_folder_is_compared_by_the_real_path(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clash_world(world, tmp_path, monkeypatch)
    config = world.home / ".config" / "fx-agents"
    real   = world.probe

    def answer(command: list[str], env: dict[str, str] | None = None, timeout: float = 60) -> subprocess.CompletedProcess[str] | None:
        base = Path(env["XDG_CONFIG_HOME"]) / "fx-agents" if env and "XDG_CONFIG_HOME" in env else config
        return subprocess.CompletedProcess(command, 1, f"ms: rule x.md is at {base}/rules/x.md\n", "") if "--check-clashes" in command else real(command, env, timeout)

    monkeypatch.setattr(world.mod, "probe", answer)

    assert world.main("misk") == 0


def test_a_clash_check_then_installs_nest_no_link(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    clash_world(world, tmp_path, monkeypatch)

    install_for_real(world, capsys)
    install_for_real(world, capsys, "--force")
    world.release("fx-microskills", "v1.5.0", {"fx-microskills-1.5.0.tar.gz": tarball(SKILLS)})
    install_for_real(world, capsys)

    assert_no_link_nested_in_a_shipped_folder(world)


def test_a_check_that_wont_run_or_lacks_the_flag_is_said_not_failed(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    clash_world(world, tmp_path, monkeypatch)
    world.clashes["after"] = (2, "")

    assert world.main("misk") == 0

    assert "not checked for name clashes: the check didn't run" in capsys.readouterr().out


def test_a_check_that_took_too_long_is_said_not_failed(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    clash_world(world, tmp_path, monkeypatch)
    world.clashes["before"] = None

    assert world.main("misk") == 0

    assert "the check didn't run" in capsys.readouterr().out


def test_the_clash_check_sees_the_new_version_and_the_moved_source_links(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clash_world(world, tmp_path, monkeypatch)
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (config / "microspace.toml").write_text("x")
    seen: dict[str, str] = {}
    real = world.probe

    def spy(command: list[str], env: dict[str, str] | None = None, timeout: float = 60) -> subprocess.CompletedProcess[str] | None:
        if env and "XDG_CONFIG_HOME" in env:
            staged = Path(env["XDG_CONFIG_HOME"]) / "fx-agents"
            seen.update({p.name: os.readlink(p) for p in staged.iterdir()})
        return real(command, env, timeout)

    monkeypatch.setattr(world.mod, "probe", spy)

    assert world.main("misk") == 0

    assert seen["skills"].endswith("/1.4.0/skills")
    assert seen["microspace.toml"] == str(config / "microspace.toml")


@pytest.mark.parametrize("carried", [True, False])
def test_the_staged_config_points_the_shipped_files_at_the_release_only_when_it_carries_them(world: World, tmp_path: Path, carried: bool) -> None:
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (config / "microspace.toml").write_bytes(defaults("1.0.0"))
    (release := tmp_path / "new").mkdir()
    if carried:
        (release / "microspace.toml").write_bytes(defaults("1.1.0"))
    (tmp_path / "stage").mkdir()

    base = world.mod.stage_config(tmp_path / "stage", release, world.mod.Layout(world.home, isolated=True))

    staged = base / "fx-agents" / "microspace.toml"
    assert os.readlink(staged) == str(release / "microspace.toml" if carried else config / "microspace.toml")


def test_the_staged_config_moves_a_source_link_and_leaves_a_real_folder(world: World, tmp_path: Path) -> None:
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (checkout := tmp_path / "src").mkdir()
    (config / "skills").symlink_to(checkout)
    (config / "rules").mkdir()
    (tmp_path / "stage").mkdir()

    base = world.mod.stage_config(tmp_path / "stage", tmp_path / "new", world.mod.Layout(world.home, isolated=True))

    staged = base / "fx-agents"
    assert os.readlink(staged / "skills") == str(tmp_path / "new" / "skills")
    assert os.readlink(staged / "rules") == str(config / "rules")
    assert os.readlink(staged / "AGENTS.md") == str(tmp_path / "new" / "AGENTS.md")


def test_no_fx_microharness_means_no_clash_check(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    clash_world(world, tmp_path, monkeypatch)
    monkeypatch.setattr(world.mod.shutil, "which", lambda name, path=None: None if name == "fx-microharness" else f"/opt/fake/{name}")

    assert world.main("misk") == 0

    assert "not checked for name clashes: no fx-microharness" in capsys.readouterr().out


def test_finds_microspaces_a_few_levels_down(tmp_path: Path) -> None:
    mod = load()
    for found in ("a", "b/c", "b/d/e"):
        (tmp_path / found / ".microspace").mkdir(parents=True)
    for skipped in (".hidden/x", "target/x", "p/q/r/s"):
        (tmp_path / skipped / ".microspace").mkdir(parents=True)
    (tmp_path / ".macrospace").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "a")

    assert [p.relative_to(tmp_path).as_posix() for p in mod.microspaces(tmp_path)] == ["a", "b/c", "b/d/e"]


def test_refuses_a_skills_tarball_without_agents_md(world: World) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball({"rules": None})})

    assert world.main("misk") == 1
    assert list((world.home / ".local/share/fx-microskills").iterdir()) == []


# MARK: Choosing and listing

def test_all_installs_every_repo_and_reports_failures(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"fx-microtoolbox": b"1"})})
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})

    assert world.main("--all") == 1

    err = capsys.readouterr().err
    assert "fx-microharness: FAILED" in err
    assert "fx-isoscope" not in err
    assert (world.home / ".cargo/bin/fx-microtoolbox").exists()
    assert (world.home / ".config/fx-agents/AGENTS.md").exists()


def test_refuses_an_unknown_repo(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.main("nope") == 1
    assert "unknown repo nope" in capsys.readouterr().err


TOOL = "fx-microtoolbox-{}-aarch64-apple-darwin.tar.gz"


def toolbox(world: World, version: str) -> None:
    world.release("fx-microtoolbox", f"v{version}", {TOOL.format(version): tarball({"fx-microtoolbox": program(f"fx-microtoolbox {version} [R]")})})


def test_installs_the_named_version_instead_of_the_latest(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world, "2.0.0")
    assert world.main("mito") == 0
    capsys.readouterr()
    toolbox(world, "1.0.0")

    assert world.main("--version", "mito=1.0.0") == 0

    assert "installed 1.0.0 (was " in capsys.readouterr().out
    assert ["gh", "release", "view", "--repo", "fjcp-au/fx-microtoolbox", "--json", "tagName,assets", "v1.0.0"] in world.calls


def test_a_version_may_start_with_v_and_name_the_repo_in_full(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world, "1.0.0")

    assert world.main("--version", "fx-microtoolbox=v1.0.0") == 0
    assert "installed 1.0.0" in capsys.readouterr().out


def test_a_missing_release_stops_the_install_before_anything_changes(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world, "1.0.0")
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})

    assert world.main("--version", "mito=1.0.0", "--version", "misk=9.9.9") == 1

    err = capsys.readouterr().err
    assert "nothing was installed" in err and "fx-microskills 9.9.9" in err and "fx-microtoolbox" not in err
    assert not (world.home / ".cargo" / "bin").exists()
    assert not [c for c in world.calls if c[:3] == ["gh", "release", "download"]]


def test_a_release_without_its_files_stops_the_install(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"other.txt": b"x"})

    assert world.main("--version", "mito=1.0.0") == 1
    assert "nothing was installed" in capsys.readouterr().err


def test_a_versions_file_puts_back_a_set(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world, "1.0.0")
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})
    file = tmp_path / "good.txt"
    file.write_text("# the good set\n\nmito = 1.0.0\n  fx-microskills=1.4.0  \n", encoding="utf-8")

    assert world.main("--versions-file", str(file)) == 0

    out = capsys.readouterr().out
    assert "fx-microtoolbox: installed 1.0.0" in out and "fx-microskills: installed 1.4.0" in out


def test_check_says_what_is_there_and_changes_nothing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world, "1.0.0")

    assert world.main("--version", "mito=1.0.0", "--check") == 0

    assert "fx-microtoolbox 1.0.0: on GitHub with its files (installed: " in capsys.readouterr().out
    assert not (world.home / ".cargo" / "bin").exists()
    assert not [c for c in world.calls if c[:3] == ["gh", "release", "download"]]


def test_check_reports_a_missing_release_and_changes_nothing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world, "1.0.0")

    assert world.main("--version", "mito=9.9.9", "--check") == 1
    assert "nothing was installed" in capsys.readouterr().err


def test_check_goes_with_named_versions(world: World) -> None:
    with pytest.raises(SystemExit) as exited:
        world.main("mito", "--check")
    assert exited.value.code == 2


def test_the_shipped_known_good_file_names_installable_repos_once(world: World) -> None:
    file     = Path(__file__).parent.parent / "skills" / "fx-agents-install" / "known-good-2026-12-10.txt"
    versions = world.mod.named_versions([], str(file))

    entries = world.mod.select(list(versions))

    assert len(entries) == len(versions) == len({e.repo for e in entries})


def test_an_unreadable_versions_file_is_refused(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.main("--versions-file", str(tmp_path / "none.txt")) == 1
    assert "can't read" in capsys.readouterr().err


@pytest.mark.parametrize("line", ["mito", "mito=", "=1.0.0", "mito=1.0=2"])
def test_a_line_that_is_not_repo_equals_version_is_refused(world: World, line: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.main("--version", line) == 1
    assert "is not REPO=VERSION" in capsys.readouterr().err


@pytest.mark.parametrize("second", ["mito=1.0.0", "fx-microtoolbox=1.0.0"])
def test_a_repo_named_twice_is_refused(world: World, second: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.main("--version", "mito=1.0.0", "--version", second) == 1
    assert "named more than once" in capsys.readouterr().err


def test_an_unknown_repo_in_a_version_is_refused(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.main("--version", "nope=1.0.0") == 1
    assert "unknown repo nope" in capsys.readouterr().err


def test_repo_names_do_not_mix_with_named_versions(world: World) -> None:
    with pytest.raises(SystemExit) as exited:
        world.main("mito", "--version", "mito=1.0.0")
    assert exited.value.code == 2


def test_refuses_to_install_the_iphone_app_here(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.main("isos") == 1
    assert "--usb-iphone IPA or --serve-iphone IPA" in capsys.readouterr().err


def listing(out: str) -> dict[str, list[str]]:
    rows = [re.split(r"\s{2,}", line.strip()) for line in out.splitlines()]
    assert rows[0] == ["repo", "kind", "installed", "latest"]
    return {row[0]: row[2:] for row in rows[1:]}


def test_lists_what_is_installed_beside_latest(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"fx-microtoolbox": program("fx-microtoolbox 1.0.0 [R]")})})
    world.release("fx-microscope", "v1.7.4", {"fx-microscope-1.7.4-aarch64-apple-darwin.tar.gz": tarball({"fx-microscope": program("microscope 1.7.3 (microprotocol 1.70.0, UI protocol 2)")})})
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "FXNanovisor", "2.0.0")})
    assert world.main("mito", "mics", "misk", "navi") == 0
    world.release("fx-microskills", "v1.5.0", {})
    world.release("fx-macromail", "v1.30.0", {})
    world.uv_tools = "fx-html-tools v1.2.0\n- html-tools\nfx-macromail v1.29.0\n- fx-macromail\n- mama\n"
    capsys.readouterr()

    assert world.main("--list") == 0

    lines = listing(capsys.readouterr().out)
    assert lines["fx-microtoolbox"] == ["1.0.0", "1.0.0"]
    assert lines["fx-microscope"]   == ["1.7.3", "1.7.4", "update available"]
    assert lines["fx-microskills"]  == ["1.4.0", "1.5.0", "update available"]
    assert lines["fx-nanovisor"]    == ["2.0.0", "2.0.0"]
    assert lines["fx-macromail"]    == ["1.29.0", "1.30.0", "update available"]
    assert lines["fx-macroscope"]   == ["not installed", "no release"]
    assert lines["fx-microharness"] == ["not installed", "no release"]
    assert "fx-isoscope" not in lines


def test_a_source_checkout_is_installed_over_and_its_links_moved(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (config / "AGENTS.md").symlink_to(tmp_path / "checkout" / "AGENTS.md")
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})

    assert world.main("--list") == 0
    assert listing(capsys.readouterr().out)["fx-microskills"] == ["not installed", "1.4.0"]

    assert world.main("misk") == 0
    assert f"moved off a checkout: AGENTS.md (was {tmp_path / 'checkout' / 'AGENTS.md'})" in capsys.readouterr().out
    assert os.readlink(config / "AGENTS.md").endswith("/fx-microskills/current/AGENTS.md")


def test_a_source_link_beside_the_current_version_is_not_up_to_date(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})
    assert world.main("misk") == 0
    (config := world.home / ".config/fx-agents").mkdir(parents=True, exist_ok=True)
    (config / "AGENTS.md").unlink()
    (config / "AGENTS.md").symlink_to(tmp_path / "checkout" / "AGENTS.md")
    capsys.readouterr()

    assert world.main("misk") == 0

    assert "moved off a checkout: AGENTS.md" in capsys.readouterr().out
    assert os.readlink(config / "AGENTS.md").endswith("/fx-microskills/current/AGENTS.md")


def test_a_new_clash_leaves_the_source_links_as_they_were(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clash_world(world, tmp_path, monkeypatch)
    world.clashes["after"] = (1, "skill s: defined in two places\n")
    (config := world.home / ".config/fx-agents").mkdir(parents=True)
    (config / "AGENTS.md").symlink_to(tmp_path / "checkout" / "AGENTS.md")

    assert world.main("misk") == 1

    assert os.readlink(config / "AGENTS.md") == str(tmp_path / "checkout" / "AGENTS.md")


@pytest.mark.parametrize(("binary", "shown"), [
    (b"not a program",                     "unknown (fx-microtoolbox --version failed)"),
    (b"#!/bin/sh\necho no version here\n", "unknown (fx-microtoolbox --version said 'no version here')"),
])
def test_lists_an_unreadable_program_as_unknown(world: World, capsys: pytest.CaptureFixture[str], binary: bytes, shown: str) -> None:
    (bin_dir := world.home / ".cargo" / "bin").mkdir(parents=True)
    (bin_dir / "fx-microtoolbox").write_bytes(binary)
    (bin_dir / "fx-microtoolbox").chmod(0o755)
    world.release("fx-microtoolbox", "v1.0.0", {})

    assert world.main("--list") == 0
    assert listing(capsys.readouterr().out)["fx-microtoolbox"] == [shown, "1.0.0"]


def test_reinstalls_an_unknown_program(world: World) -> None:
    (bin_dir := world.home / ".cargo" / "bin").mkdir(parents=True)
    (bin_dir / "fx-microtoolbox").write_bytes(b"broken")
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"fx-microtoolbox": program("fx-microtoolbox 1.0.0")})})

    assert world.main("mito") == 0
    assert world.mod.look(world.mod.select(["mito"])[0], world.mod.Layout(world.home, isolated=True)).version == "1.0.0"


def test_lists_an_app_with_an_unreadable_plist_as_unknown(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    (contents := world.home / "Applications" / "FXNanovisor.app" / "Contents").mkdir(parents=True)
    (contents / "Info.plist").write_text("not a plist")

    assert world.main("--list") == 0
    assert listing(capsys.readouterr().out)["fx-nanovisor"][0] == "unknown (FXNanovisor.app's Info.plist has no version)"


def test_lists_the_wheel_as_unknown_when_uv_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.uv_tools = None

    assert world.main("--list") == 0
    assert listing(capsys.readouterr().out)["fx-macromail"][0] == "unknown (uv tool list failed)"
    assert world.envs[world.calls.index(["uv", "tool", "list"])]["UV_TOOL_DIR"] == str(world.home / ".local/share/uv/tools")


def test_the_wheel_is_up_to_date_when_uv_has_it(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-macromail", "v1.30.0", {"fx_macromail-1.30.0-py3-none-any.whl": b"wheel"})
    world.uv_tools = "fx-macromail v1.30.0\n- fx-macromail\n"

    assert world.main("mama") == 0
    assert "1.30.0 is up to date" in capsys.readouterr().out


def test_an_app_without_its_command_is_installed_again(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("PATH", f"{world.home / '.local' / 'bin'}{os.pathsep}{os.environ['PATH']}")
    world.release("fx-macroscope", "v1.31.0", {"FXMacroscope-1.31.0.zip": app_zip(tmp_path, "FXMacroscope", "1.31.0"), "fx-macroscope-cli-1.31.0.tar.gz": tarball({"macs": b"x"})})
    assert world.main("macs") == 0
    (world.home / ".local" / "bin" / "macs").unlink()
    capsys.readouterr()

    assert world.main("--list") == 0
    assert listing(capsys.readouterr().out)["fx-macroscope"] == ["1.31.0, without macs", "1.31.0", "update available"]
    assert world.main("macs") == 0
    assert "installed 1.31.0 (was 1.31.0, without macs)" in capsys.readouterr().out
    assert (world.home / ".local" / "bin" / "macs").exists()


@pytest.mark.parametrize("argv", [[], ["--all", "--list"], ["mito", "--all"], ["--serve-iphone", "a.ipa", "--minutes", "0"],
                                  ["--usb-iphone", "a.ipa", "--serve-iphone", "b.ipa"], ["--usb-iphone", "a.ipa", "mito"], ["--device", "phone", "--all"]])
def test_refuses_conflicting_or_missing_choices(world: World, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exited:
        world.main(*argv)
    assert exited.value.code == 2


def test_help_shows_the_bootstrap(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        world.main("--help")
    out = capsys.readouterr().out
    assert "gh auth login" in out and "--pattern fx-agents-install.py" in out and "uv run fx-agents-install.py --all" in out


def test_needs_gh(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(world.mod.shutil, "which", lambda name: None)

    assert world.main("--list") == 1
    assert "gh isn't installed" in capsys.readouterr().err


def test_without_a_prefix_it_uses_the_home_directory(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(world.mod, "list_versions", lambda layout: seen.append(layout) or 0)
    sys.argv = ["fx-agents-install", "--list"]

    assert world.mod.main() == 0
    assert seen[0].home == Path.home() and not seen[0].isolated


# MARK: The iPhone

def iphone_build(world: World, **kwargs: Any) -> bytes:
    data = ipa(**kwargs)
    world.ipa_file = world.home / "tmp/ipa/1.9.0" / "FXIsoscope-1.9.0-42.ipa"
    world.ipa_file.parent.mkdir(parents=True)
    world.ipa_file.write_bytes(data)
    base = "https://work-mac.tailnet.ts.net/fx-agents-install"
    world.curl = {f"{base}/manifest.plist": "text/xml; charset=utf-8",
                  f"{base}/builds/FXIsoscope-1.9.0-42.ipa": f"HTTP/2 200\ncontent-length: {len(data)}\n"}
    return data


def test_serves_the_given_build_to_the_iphone(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    data   = iphone_build(world)
    public = world.home / ".local/share/fx-agents-install/iphone"
    (public / "builds").mkdir(parents=True)
    (public / "builds" / "FXIsoscope-1.0.0-1.ipa").write_bytes(b"old")

    assert world.main("--serve-iphone", str(world.ipa_file), "--minutes", "1") == 0

    assert not [c for c in world.calls if "release" in c]

    assert sorted(p.name for p in (public / "builds").iterdir()) == ["FXIsoscope-1.9.0-42.ipa"]
    assert (public / "builds" / "FXIsoscope-1.9.0-42.ipa").read_bytes() == data
    manifest = plistlib.loads((public / "manifest.plist").read_bytes())["items"][0]
    assert manifest["assets"][0]["url"] == "https://work-mac.tailnet.ts.net/fx-agents-install/builds/FXIsoscope-1.9.0-42.ipa"
    assert manifest["metadata"]["bundle-version"] == "42"
    assert "itms-services://?action=download-manifest&amp;url=https://work-mac" in (public / "index.html").read_text()
    assert (public / "icon.png").read_bytes() == b"png"

    serving = [c for c in world.calls if c[1:2] == ["serve"]]
    assert serving == [
        ["/opt/fake/tailscale", "serve", "--https=443", "--set-path=/fx-agents-install", "--bg", "http://127.0.0.1:8793"],
        ["/opt/fake/tailscale", "serve", "--https=443", "--set-path=/fx-agents-install", "off"],
    ]
    assert world.held == [60]
    assert world.servers[0].public == public and world.servers[0].closed
    assert "https://work-mac.tailnet.ts.net/fx-agents-install/" in capsys.readouterr().out


def request(mod: ModuleType, public: Path, path: str) -> str:
    """
    One request through the handler over a socket pair, since the sandbox lets no test bind a port
    """
    ours, theirs = socket.socketpair()
    theirs.sendall(f"GET {path} HTTP/1.0\r\n\r\n".encode())
    mod.Handler(ours, ("127.0.0.1", 0), None, directory=str(public))
    ours.close()
    response = theirs.makefile("rb").read().decode(errors="replace")
    theirs.close()
    return response


def test_the_handler_serves_the_manifest_as_xml_and_lists_nothing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world, icon=False)
    assert world.main("--serve-iphone", str(world.ipa_file)) == 0
    public = world.home / ".local/share/fx-agents-install/iphone"

    manifest = request(world.mod, public, "/manifest.plist")
    assert "Content-type: text/xml; charset=utf-8" in manifest
    assert "Cache-Control: no-store, must-revalidate" in manifest
    assert request(world.mod, public, "/builds/").startswith("HTTP/1.0 404")
    assert not (public / "icon.png").exists()


def test_listen_binds_the_loopback_port(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    mod  = load()
    seen = []
    monkeypatch.setattr(mod, "ThreadingHTTPServer", lambda address, handler: seen.append((address, handler.keywords)) or "server")

    assert mod.listen(Path("/pub")) == "server"
    assert seen == [(("127.0.0.1", 8793), {"directory": "/pub"})]


def test_stops_on_ctrl_c(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    world.interrupt = True

    assert world.main("--serve-iphone", str(world.ipa_file)) == 0
    assert "stopped serving" in capsys.readouterr().out
    assert world.calls[-1][-1] == "off"


def test_serve_mount_names_the_port_and_only_this_path(world: World) -> None:
    assert world.mod.serve_mount("ts") == ["ts", "serve", "--https=443", "--set-path=/fx-agents-install"]


def test_fails_when_tailscale_serve_is_refused(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    real = world.run

    def refuse(command: list[str], env: dict[str, str] | None = None) -> str:
        if command[1:2] == ["serve"]:
            raise world.mod.Failure("tailscale serve failed: listener already exists")
        return real(command, env)

    monkeypatch.setattr(world.mod, "run", refuse)

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1
    assert "listener already exists" in capsys.readouterr().err
    assert world.servers[0].closed


def test_fails_when_the_manifest_isnt_xml(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    world.curl = {}

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1
    assert "came back as nothing" in capsys.readouterr().err
    assert world.calls[-1][-1] == "off"


def test_fails_when_the_ipa_isnt_whole(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    world.curl = {k: v if k.endswith(".plist") else "content-length: 3\n" for k, v in world.curl.items()}

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1
    assert "isn't downloadable whole" in capsys.readouterr().err


def test_refuses_another_apps_ipa(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world, bundle_id="com.example.other")

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1
    assert "not au.fjcp.fx-isoscope" in capsys.readouterr().err


def test_refuses_an_ipa_without_an_app(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world, app=False)

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1
    assert "has no app in it" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--serve-iphone", "--usb-iphone"])
def test_a_missing_ipa_is_a_clear_error(world: World, flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    missing = world.home / "nowhere.ipa"

    assert world.main(flag, str(missing)) == 1
    assert f"can't read the .ipa {missing}" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--serve-iphone", "--usb-iphone"])
def test_a_file_that_is_not_a_zip_is_a_clear_error(world: World, flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    world.home.mkdir(parents=True, exist_ok=True)
    (junk := world.home / "junk.ipa").write_text("not a zip")

    assert world.main(flag, str(junk)) == 1
    assert f"{junk} is not an .ipa" in capsys.readouterr().err


def test_needs_tailscale(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(world.mod.shutil, "which", lambda name: "/opt/fake/gh" if name == "gh" else None)
    monkeypatch.setattr(world.mod, "TAILSCALES", ())

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1
    assert "Tailscale isn't installed" in capsys.readouterr().err


def test_finds_tailscale_in_its_app(world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (app := tmp_path / "Tailscale").write_text("")
    monkeypatch.setattr(world.mod.shutil, "which", lambda name: "/opt/fake/gh" if name == "gh" else None)
    monkeypatch.setattr(world.mod, "TAILSCALES", ("/nowhere/tailscale", str(app)))

    assert world.mod.tailscale_path() == str(app)


@pytest.mark.parametrize("status", [None, "not json", '{"Self": {}}'])
def test_needs_a_connected_tailnet(world: World, status: str | None, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    world.tailscale = status

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1


def test_says_when_the_port_is_taken(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    world.port_free = False

    assert world.main("--serve-iphone", str(world.ipa_file)) == 1
    assert "can't serve on 127.0.0.1" in capsys.readouterr().err


# MARK: Running commands

def test_run_returns_output_and_raises_on_failure() -> None:
    mod = load()

    assert mod.run(["echo", "hi"]) == "hi\n"
    with pytest.raises(mod.Failure, match="failed: oops$"):
        mod.run(["sh", "-c", "echo oops >&2; exit 3"])


def test_attempt_returns_none_when_it_cant_start_or_takes_too_long(tmp_path: Path) -> None:
    mod = load()

    assert mod.attempt([str(tmp_path / "missing")]) is None
    assert mod.attempt(["sleep", "5"], timeout=0.1) is None
    assert mod.attempt(["cat"]) == ""


def test_attempt_returns_none_on_failure() -> None:
    mod = load()

    assert mod.attempt(["echo", "hi"]) == "hi\n"
    assert mod.attempt(["false"]) is None


def test_hold_sleeps(monkeypatch: pytest.MonkeyPatch) -> None:
    mod   = load()
    slept = []
    monkeypatch.setattr(mod.time, "sleep", slept.append)

    mod.hold(7)

    assert slept == [7]


# MARK: Archiving what a new version can't read

def checking(says: str) -> bytes:
    """
    A fake program that mentions --check-data, as one that has the flag does
    """
    return program(says) + b"# --check-data\n"


def lists(*paths: Path | str, reason: str = "old format") -> tuple[int, str, str]:
    return 1, "".join(json.dumps({"path": str(p), "reason": f"{reason} {Path(p).name}"}) + "\n" for p in paths), ""


def toolbox(world: World, version: str = "1.0.0", binary: bytes | None = None) -> None:
    world.release("fx-microtoolbox", f"v{version}", {f"fx-microtoolbox-{version}-aarch64-apple-darwin.tar.gz": tarball({"fx-microtoolbox": binary or checking("mito")})})


def archived(world: World) -> Path:
    return world.home / ".local/state/fx-agents/archive" / STAMP


def data_file(world: World, name: str, text: str = "old") -> Path:
    (path := world.home / ".local/state/fx-microtoolbox" / name).parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_archives_what_the_new_program_lists_before_installing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    (first, second) = data_file(world, "a.db", "A"), data_file(world, "b|c.db", "B")
    world.checks["fx-microtoolbox"] = lists(first, second)

    assert world.main("mito") == 0

    assert not first.exists() and not second.exists()
    assert (archived(world) / first.relative_to("/")).read_text() == "A"
    assert (archived(world) / second.relative_to("/")).read_text() == "B"
    manifest = (archived(world) / "MANIFEST.md").read_text().splitlines()
    assert manifest[0] == "# Archived by fx-agents-install"
    table = [line for line in manifest if line.startswith("|")]
    assert len({len(line) for line in table}) == 1
    assert table[0].startswith("| Original path ") and "| Program and version " in table[0] and table[0].rstrip().endswith("Reason".ljust(len(table[0].split("|")[3]) - 2) + " |")
    assert set(table[1]) == {"|", " ", "-"}
    assert f"| {first} " in table[2] and "| fx-microtoolbox 1.0.0 " in table[2] and "| old format a.db " in table[2]
    assert f"| {str(second).replace('|', chr(92) + '|')} " in table[3] and "old format b\\|c.db" in table[3]
    out = capsys.readouterr().out
    assert "archived 2 the new version can't read" in out
    assert f"archived under {archived(world)}" in out
    assert (world.home / ".cargo/bin/fx-microtoolbox").exists()


def test_does_not_archive_when_the_program_says_all_is_current(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    world.checks["fx-microtoolbox"] = (0, "", "")

    assert world.main("mito") == 0

    assert not (world.home / ".local/state/fx-agents/archive").exists()
    out = capsys.readouterr().out
    assert "archived under" not in out and "not checked" not in out
    assert world.probed[0][0][-1] == "--check-data"


def test_a_data_check_runs_from_a_neutral_empty_folder_not_the_repo(world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    toolbox(world)
    world.checks["fx-microtoolbox"] = (0, "", "")
    (tmp_path / "tmp").mkdir()
    monkeypatch.chdir(tmp_path)

    assert world.main("mito") == 0

    assert world.cwds
    assert all(cwd and not Path(cwd).is_relative_to(tmp_path) and not Path(cwd).exists() for cwd in world.cwds)


def test_the_real_probe_runs_in_the_folder_it_is_given(tmp_path: Path) -> None:
    mod = load()
    assert Path(mod.probe(["pwd"], cwd=str(tmp_path)).stdout.strip()).resolve() == tmp_path.resolve()


def test_stops_that_programs_install_when_its_check_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    kept = data_file(world, "a.db")
    world.checks["fx-microtoolbox"] = (2, "", "can't read the config\n")

    assert world.main("mito") == 1

    assert "--check-data failed (exit 2): can't read the config; nothing was installed" in capsys.readouterr().err
    assert kept.exists()
    assert not (world.home / ".cargo/bin/fx-microtoolbox").exists()
    assert not (world.home / ".local/state/fx-agents").exists()


def test_a_failed_check_leaves_the_other_programs_to_install(world: World, tmp_path: Path) -> None:
    toolbox(world)
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "FXNanovisor", "2.0.0")})
    world.checks["fx-microtoolbox"] = (3, "", "")

    assert world.main("mito", "navi") == 1

    assert (world.home / "Applications/FXNanovisor.app").exists()


@pytest.mark.parametrize("answer", [
    pytest.param((1, "not json\n", ""),                                                    id="not-json"),
    pytest.param((1, '{"path": "/x"}\n', ""),                                              id="no-reason"),
    pytest.param((1, '["/x", "why"]\n', ""),                                               id="not-an-object"),
    pytest.param((1, '{"path": "relative/x", "reason": "why"}\n', ""),                     id="relative-path"),
    pytest.param((1, "\n  \n", ""),                                                        id="lists-nothing"),
    pytest.param(None,                                                                     id="wont-run"),
])
def test_refuses_a_check_it_cant_read(world: World, capsys: pytest.CaptureFixture[str], answer: tuple[int, str, str] | None) -> None:
    toolbox(world)
    kept = data_file(world, "a.db")
    world.checks["fx-microtoolbox"] = answer

    assert world.main("mito") == 1

    assert "nothing was installed" in capsys.readouterr().err
    assert kept.exists()
    assert not (world.home / ".cargo/bin/fx-microtoolbox").exists()


def test_installs_a_program_without_the_flag_and_says_so(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)

    assert world.main("mito") == 0

    assert "not checked: no --check-data yet" in capsys.readouterr().out
    assert (world.home / ".cargo/bin/fx-microtoolbox").exists()


@pytest.mark.parametrize("stderr", [
    pytest.param("error: unexpected argument '--check-data' found\n",                      id="clap"),
    pytest.param("usage: x\nx: error: unrecognized arguments: --check-data\n",             id="argparse"),
    pytest.param("Unknown option --check-data\n",                                          id="unknown-option"),
])
def test_a_program_that_rejects_the_flag_is_installed_as_before(world: World, capsys: pytest.CaptureFixture[str], stderr: str) -> None:
    toolbox(world)
    world.checks["fx-microtoolbox"] = (2, "", stderr)

    assert world.main("mito") == 0

    assert "not checked" in capsys.readouterr().out


def test_never_runs_an_app_that_doesnt_mention_the_flag(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "FXNanovisor", "2.0.0", binary=program("navi"))})

    assert world.main("navi") == 0

    assert world.probed == []
    assert "not checked" in capsys.readouterr().out


def test_asks_a_program_whose_code_never_spells_the_flag(world: World) -> None:
    toolbox(world, binary=program("mito"))
    kept = data_file(world, "a.db")
    world.checks["fx-microtoolbox"] = lists(kept)

    assert world.main("mito") == 0

    assert len(world.probed) == 1
    assert (archived(world) / kept.relative_to("/")).exists()


def test_a_panicking_check_stops_the_install(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world, binary=program("mito"))
    world.checks["fx-microtoolbox"] = (101, "", "thread 'main' panicked at x.rs:1:1:\nmicrospace root not frozen\n")

    assert world.main("mito") == 1

    assert "failed (exit 101)" in capsys.readouterr().err
    assert not (world.home / ".cargo/bin/fx-microtoolbox").exists()


def test_checks_each_program_but_not_aliases_or_shipped_files(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    files = {"SYSTEM-PROMPT.md": system_prompt("1.0.0", b"run --check-data first\n")}
    world.release("fx-microharness", "v1.0.0", {"fx-microharness-1.0.0-aarch64-apple-darwin.tar.gz": tarball({
        "fx-microharness": checking("miha"), "other": checking("other"), "mica": "fx-microharness", "microspace.toml": defaults("1.0.0"), **{n: b for n, b in files.items()}})})
    world.checks["other"] = (0, "", "")
    world.checks["fx-microharness"] = (0, "", "")

    assert world.main("miha") == 0

    assert sorted(Path(command[0]).name for command, _ in world.probed) == ["fx-microharness", "other"]
    assert (world.home / ".config/fx-agents/SYSTEM-PROMPT.md").exists()


def test_a_data_file_in_the_tarball_is_neither_run_nor_installed(world: World) -> None:
    world.release("fx-microharness", "v1.0.0", {"fx-microharness-1.0.0-aarch64-apple-darwin.tar.gz": tarball({
        "fx-microharness": checking("miha"), "mica": "fx-microharness", "microspace.toml": defaults("1.0.0"),
        "SYSTEM-PROMPT.md": system_prompt("1.0.0"), "prompt-hashes.txt": b"abc123  SYSTEM-PROMPT.md\n"})})
    world.checks["fx-microharness"] = (0, "", "")

    assert world.main("miha") == 0

    assert sorted(Path(command[0]).name for command, _ in world.probed) == ["fx-microharness"]
    assert sorted(p.name for p in (world.home / ".cargo" / "bin").iterdir()) == ["fx-microharness", "mica"]


def test_one_archive_holds_everything_from_one_run(world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "FXNanovisor", "2.0.0", binary=checking("navi"))})
    (one, two) = data_file(world, "a.db"), world.home / ".config/nanovisor/state.json"
    two.parent.mkdir(parents=True)
    two.write_text("S")
    world.checks["fx-microtoolbox"] = lists(one)
    world.checks["FXNanovisor"]     = lists(two)

    assert world.main("mito", "navi") == 0

    assert [p.name for p in archived(world).parent.iterdir()] == [STAMP]
    manifest = (archived(world) / "MANIFEST.md").read_text()
    assert "fx-microtoolbox 1.0.0" in manifest and "fx-nanovisor 2.0.0" in manifest
    assert (archived(world) / two.relative_to("/")).read_text() == "S"
    assert capsys.readouterr().out.count("archived under") == 1
    assert Path(world.probed[1][0][0]).parts[-4:] == ("FXNanovisor.app", "Contents", "MacOS", "FXNanovisor")


@pytest.mark.parametrize("plist", [
    pytest.param(b"not a plist",         id="unreadable"),
    pytest.param(plistlib.dumps({}),     id="no-executable"),
])
def test_an_app_without_a_readable_executable_is_installed_unchecked(world: World, tmp_path: Path, plist: bytes) -> None:
    world.release("fx-nanovisor", "v2.0.0", {"FXNanovisor-2.0.0.zip": app_zip(tmp_path, "FXNanovisor", "2.0.0", plist=plist)})

    world.main("navi")

    assert world.probed == []


def test_checks_the_wheel_through_uv(world: World, tmp_path: Path) -> None:
    wheel = "fx_macromail-1.30.0-py3-none-any.whl"
    world.release("fx-macromail", "v1.30.0", {wheel: b"wheel"})
    kept = data_file(world, "mail.db")
    world.checks["fx-macromail"] = lists(kept)

    assert world.main("mama") == 0

    command = world.probed[0][0]
    assert command[:4] == ["uv", "tool", "run", "--from"] and command[4].endswith(wheel) and command[5:] == ["fx-macromail", "--check-data"]
    assert (archived(world) / kept.relative_to("/")).exists()


def test_the_skills_have_no_check(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microskills", "v1.4.0", {"fx-microskills-1.4.0.tar.gz": tarball(SKILLS)})

    assert world.main("misk") == 0

    assert world.probed == []
    assert "not checked" not in capsys.readouterr().out


def test_the_check_sees_the_prefix_as_its_home(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", "/elsewhere/config")
    monkeypatch.setenv("XDG_STATE_HOME", "/elsewhere/state")
    toolbox(world)

    assert world.main("mito") == 0

    env = world.probed[0][1]
    assert env is not None and env["HOME"] == str(world.home) and "XDG_STATE_HOME" not in env and "XDG_CONFIG_HOME" not in env


def test_the_real_home_checks_with_the_real_environment(world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    mod = world.mod
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    layout = mod.Layout.from_environment()

    assert layout.check_env() == dict(os.environ)
    assert layout.archives == tmp_path / "state" / "fx-agents" / "archive"
    monkeypatch.delenv("XDG_STATE_HOME")
    assert mod.Layout.from_environment().archives == Path.home() / ".local/state/fx-agents/archive"


@pytest.mark.parametrize("path", [
    pytest.param(lambda w: w.home,                                         id="home"),
    pytest.param(lambda w: w.home.parent,                                  id="above-home"),
    pytest.param(lambda w: Path("/"),                                      id="root"),
    pytest.param(lambda w: w.home / ".local/state/fx-agents",              id="holds-the-archive"),
    pytest.param(lambda w: w.home / ".local/state/fx-agents/archive",      id="the-archive"),
    pytest.param(lambda w: archived(w) / "x",                              id="in-the-archive"),
])
def test_never_moves_home_or_the_archive_and_moves_nothing_then(world: World, capsys: pytest.CaptureFixture[str], path: Any) -> None:
    toolbox(world)
    kept = data_file(world, "a.db")
    world.checks["fx-microtoolbox"] = lists(kept, path(world))

    assert world.main("mito") == 1

    assert "holds your home folder or the archive; nothing was moved" in capsys.readouterr().err
    assert kept.exists()
    assert not (world.home / ".cargo/bin/fx-microtoolbox").exists()


def test_leaves_out_what_is_already_gone(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    there = data_file(world, "a.db")
    world.checks["fx-microtoolbox"] = lists(world.home / "missing.db", there)

    assert world.main("mito") == 0

    captured = capsys.readouterr()
    assert "missing.db is gone; left out of the archive" in captured.err
    assert "archived 1 the new version can't read" in captured.out
    assert "missing.db" not in (archived(world) / "MANIFEST.md").read_text()


def test_nothing_is_archived_when_everything_listed_is_gone(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    world.checks["fx-microtoolbox"] = lists(world.home / "missing.db")

    assert world.main("mito") == 0

    assert not (world.home / ".local/state/fx-agents/archive").exists()
    assert "archived under" not in capsys.readouterr().out


def test_archives_a_dangling_link_as_itself(world: World) -> None:
    toolbox(world)
    (link := world.home / "dangling").parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to("nowhere")
    world.checks["fx-microtoolbox"] = lists(link)

    assert world.main("mito") == 0

    assert os.readlink(archived(world) / link.relative_to("/")) == "nowhere" and not link.is_symlink()


def test_a_move_that_fails_stops_the_install_but_keeps_the_manifest(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    (first, second) = data_file(world, "a.db"), data_file(world, "b.db")
    world.checks["fx-microtoolbox"] = lists(first, second)
    real, moved = world.mod.shutil.move, []

    def move(source: Path, destination: Path) -> Any:
        if moved:
            raise OSError(13, "Permission denied")
        moved.append(source)
        return real(source, destination)

    monkeypatch.setattr(world.mod.shutil, "move", move)

    assert world.main("mito") == 1

    assert f"can't archive {second}" in capsys.readouterr().err
    assert str(first) in (archived(world) / "MANIFEST.md").read_text()
    assert second.exists()
    assert not (world.home / ".cargo/bin/fx-microtoolbox").exists()


def secret(world: World, where: str = ".config/fx-agents/secrets", name: str = "credentials.toml") -> Path:
    (path := world.home / where / name).parent.mkdir(parents=True, exist_ok=True)
    path.write_text("key")
    return path


def broken(path: Path) -> Path:
    return path.with_name(f"{path.name}.broken-{STAMP}")


def test_a_broken_secrets_file_is_renamed_in_place_and_not_archived(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    creds = secret(world)
    world.checks["fx-microtoolbox"] = lists(creds)

    assert world.main("mito") == 0

    assert not creds.exists() and broken(creds).read_text() == "key"
    assert not (world.home / ".local/state/fx-agents/archive").exists()
    out = capsys.readouterr().out
    assert "archived under" not in out and "archived 1" not in out
    assert f"kept 1 broken secrets file(s) in place" in out and str(broken(creds)) in out


def test_a_mixed_list_renames_the_secrets_file_and_archives_the_rest(world: World) -> None:
    toolbox(world)
    creds, other = secret(world), data_file(world, "a.db", "A")
    world.checks["fx-microtoolbox"] = lists(creds, other)

    assert world.main("mito") == 0

    assert broken(creds).exists() and not creds.exists()
    assert (archived(world) / other.relative_to("/")).read_text() == "A"
    manifest = (archived(world) / "MANIFEST.md").read_text()
    assert str(other) in manifest and "credentials.toml" not in manifest


def test_a_taken_new_name_fails_the_install_and_moves_nothing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    creds, other = secret(world), data_file(world, "a.db")
    broken(creds).write_text("earlier")
    world.checks["fx-microtoolbox"] = lists(other, creds)

    assert world.main("mito") == 1

    assert f"{broken(creds)} already exists" in capsys.readouterr().err
    assert creds.read_text() == "key" and broken(creds).read_text() == "earlier" and other.exists()


def test_a_missing_secrets_file_warns_and_counts_nothing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    (world.home / ".config/fx-agents/secrets").mkdir(parents=True)
    world.checks["fx-microtoolbox"] = lists(world.home / ".config/fx-agents/secrets/credentials.toml")

    assert world.main("mito") == 0

    captured = capsys.readouterr()
    assert "is gone" in captured.err and "broken secrets file" not in captured.out


@pytest.mark.parametrize("where", ["elsewhere/secrets", ".config/fx-agents/secrets/sub"])
def test_a_macrospace_or_nested_secrets_file_is_renamed_too(world: World, where: str) -> None:
    toolbox(world)
    path = secret(world, where, "credentials.json")
    world.checks["fx-microtoolbox"] = lists(path)

    assert world.main("mito") == 0

    assert broken(path).exists() and not path.exists()


def test_a_listed_secrets_folder_fails_the_install_and_moves_nothing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    folder = secret(world).parent
    other = data_file(world, "a.db")
    world.checks["fx-microtoolbox"] = lists(other, folder)

    assert world.main("mito") == 1

    assert "renaming it would take it out of its sandbox deny" in capsys.readouterr().err
    assert folder.is_dir() and other.exists()


def test_a_listed_folder_inside_a_secrets_folder_fails_the_install_and_moves_nothing(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    folder = secret(world, ".config/fx-agents/secrets/sub").parent
    other = data_file(world, "a.db")
    world.checks["fx-microtoolbox"] = lists(other, folder)

    assert world.main("mito") == 1

    assert "nothing was moved" in capsys.readouterr().err
    assert folder.is_dir() and other.exists()


def test_a_rename_that_fails_stops_the_install(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    toolbox(world)
    creds = secret(world)
    world.checks["fx-microtoolbox"] = lists(creds)
    monkeypatch.setattr(world.mod.os, "link", lambda *a, **k: (_ for _ in ()).throw(OSError(13, "Permission denied")))

    assert world.main("mito") == 1

    assert f"can't rename {creds}" in capsys.readouterr().err
    assert creds.exists()


def test_the_renamed_paths_lie_under_denies_in_the_shipped_config(world: World) -> None:
    import tomllib

    rules = tomllib.loads(Path(__file__).parent.parent.joinpath("microspace.toml").read_text(encoding="utf-8"))["toolbox"]["rules"]
    denied = {rule["path"] for rule in rules if rule["action"] == "deny" and rule["op"] == "files-*"}
    assert "$(user-config)/secrets/" in denied and "/**/.macrospace/secrets/" in denied
    user  = broken(world.mod.Layout.from_environment().config / "secrets" / "credentials.toml")
    macro = broken(Path("/work/space/.macrospace/secrets/credentials.json"))
    assert user.is_relative_to(world.mod.Layout.from_environment().config / "secrets")
    assert macro.full_match("/**/.macrospace/secrets/**")


def test_the_real_probe_returns_the_exit_code_and_output_or_none(tmp_path: Path) -> None:
    mod = load()

    done = mod.probe(["sh", "-c", "echo out; echo err >&2; exit 2"])
    assert (done.returncode, done.stdout, done.stderr) == (2, "out\n", "err\n")
    assert mod.probe(["cat"]).stdout == ""
    assert mod.probe(["sh", "-c", 'echo "$X"'], {"X": "y"}).stdout == "y\n"
    assert mod.probe([str(tmp_path / "missing")]) is None
    assert mod.probe(["sleep", "5"], timeout=0.1) is None


def test_the_stamp_is_the_utc_date_time() -> None:
    assert re.fullmatch(r"\d{14}", load().utc_stamp())


# MARK: The iPhone by cable

def device(name: str = "Sam's iPhone", udid: str = "00008110-AAAA", identifier: str = "ID-1", kind: str = "iPhone", transport: str = "wired") -> dict[str, Any]:
    return {"identifier": identifier, "deviceProperties": {"name": name}, "hardwareProperties": {"udid": udid, "deviceType": kind},
            "connectionProperties": {"transportType": transport}}


def plug_in(world: World, *devices: dict[str, Any]) -> None:
    world.listing = (0, json.dumps({"result": {"devices": list(devices)}}), "")


def installs(world: World) -> list[list[str]]:
    return [c for c, _ in world.xcalls if c[:5] == ["xcrun", "devicectl", "device", "install", "app"]]


def test_installs_the_latest_build_on_the_one_iphone_on_the_cable(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    data = iphone_build(world)
    plug_in(world, device(), device(kind="iPad", identifier="ID-2"), device(transport="localNetwork", identifier="ID-3"))

    assert world.main("--usb-iphone", str(world.ipa_file)) == 0

    assert world.ipa_file.read_bytes() == data
    assert not [c for c in world.calls if "release" in c]
    assert installs(world) == [["xcrun", "devicectl", "device", "install", "app", "--device", "ID-1", str(world.ipa_file)]]
    assert [t for c, t in world.xcalls if c in installs(world)] == [600]
    out = capsys.readouterr().out
    assert "installing FXIsoscope-1.9.0-42.ipa on Sam's iPhone (00008110-AAAA)" in out
    assert "installed 1.9.0 (42) on Sam's iPhone (00008110-AAAA)" in out
    assert not [c for c in world.calls if c[1:2] == ["serve"]] and not world.servers


def test_without_xcode_it_keeps_the_ipa_and_points_to_apple_configurator(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    world.xcode = False
    plug_in(world, device())

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    err = capsys.readouterr().err
    assert "Apple Configurator" in err and str(world.ipa_file) in err
    assert not installs(world)
    assert not [c for c, _ in world.xcalls if c[:3] == ["xcrun", "devicectl", "list"]]


@pytest.mark.parametrize("wanted", ["Work phone", "00008110-BBBB", "ID-2"])
def test_device_picks_one_of_several_by_name_udid_or_identifier(world: World, wanted: str) -> None:
    iphone_build(world)
    plug_in(world, device(), device(name="Work phone", udid="00008110-BBBB", identifier="ID-2"))

    assert world.main("--usb-iphone", str(world.ipa_file), "--device", wanted) == 0

    assert installs(world)[0][6] == "ID-2"


def test_several_iphones_need_a_choice(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    plug_in(world, device(), device(name="Work phone", udid="00008110-BBBB", identifier="ID-2"))

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    err = capsys.readouterr().err
    assert "--device" in err and "Sam's iPhone (00008110-AAAA)" in err and "Work phone (00008110-BBBB)" in err
    assert not installs(world)


def test_an_unknown_device_names_what_is_connected(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    plug_in(world, device())

    assert world.main("--usb-iphone", str(world.ipa_file), "--device", "nope") == 1

    assert "no iPhone connected by cable is 'nope'; connected: Sam's iPhone (00008110-AAAA)" in capsys.readouterr().err


@pytest.mark.parametrize("argv, said", [([], "no iPhone is connected by cable"), (["--device", "x"], "connected: none")])
def test_no_iphone_on_the_cable_is_a_clear_error(world: World, capsys: pytest.CaptureFixture[str], argv: list[str], said: str) -> None:
    iphone_build(world)
    plug_in(world, device(kind="iPad"), device(transport="localNetwork"))

    assert world.main("--usb-iphone", str(world.ipa_file), *argv) == 1

    assert said in capsys.readouterr().err


@pytest.mark.parametrize("listing, said", [((1, "", "no CoreDevice service\n"), "couldn't list the devices: no CoreDevice service"),
                                           (None, "couldn't list the devices: it did not run")])
def test_a_device_list_that_fails_is_reported(world: World, capsys: pytest.CaptureFixture[str], listing: Any, said: str) -> None:
    iphone_build(world)
    world.listing = listing

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    assert said in capsys.readouterr().err


@pytest.mark.parametrize("text", ["not json", '{"result": {}}', '{"result": {"devices": 5}}', '{"result": {"devices": [5]}}'])
def test_a_device_list_in_an_unexpected_form_is_reported(world: World, capsys: pytest.CaptureFixture[str], text: str) -> None:
    iphone_build(world)
    world.listing = (0, text, "")

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    assert "wasn't in the form expected" in capsys.readouterr().err


def test_a_phone_with_few_details_still_has_a_name_and_udid() -> None:
    phone = load().Phone.from_device({"identifier": "X", "hardwareProperties": {"deviceType": "iPhone"}, "connectionProperties": {"transportType": "wired"}})

    assert (phone.identifier, phone.udid, phone.name) == ("X", "X", "iPhone")
    assert load().Phone.from_device({"hardwareProperties": None, "connectionProperties": None}) is None


@pytest.mark.parametrize("install", [(1, "", "ERROR: Unable to Install “FXIsoscope”\n"), (1, "profile doesn't include this device", "")])
def test_a_phone_missing_from_the_provisioning_profile_is_named_by_its_udid(world: World, capsys: pytest.CaptureFixture[str], install: Any) -> None:
    iphone_build(world)
    plug_in(world, device())
    world.install = install

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    err = capsys.readouterr().err
    assert "00008110-AAAA" in err and "provisioning profile" in err and "register that UDID" in err
    assert "devicectl said:" in err


def test_another_install_failure_shows_what_devicectl_said(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    plug_in(world, device())
    world.install = (1, "", "the device is locked")

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    err = capsys.readouterr().err
    assert "couldn't install on Sam's iPhone (00008110-AAAA): the device is locked" in err
    assert "provisioning" not in err


def test_an_install_that_does_not_finish_is_reported(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world)
    plug_in(world, device())
    world.install = None

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    assert f"didn't run or finish installing on Sam's iPhone (00008110-AAAA); the .ipa is at {world.ipa_file}" in capsys.readouterr().err


def test_a_build_that_is_not_fxisoscope_is_refused_before_any_phone_is_asked(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    iphone_build(world, bundle_id="com.example.other")
    plug_in(world, device())

    assert world.main("--usb-iphone", str(world.ipa_file)) == 1

    assert "not au.fjcp.fx-isoscope" in capsys.readouterr().err
    assert not world.xcalls


# MARK: Pending upgrades

UPGRADES = Path(__file__).parent.parent / "skills" / "fx-agents-install" / "upgrades"
STUB     = """# upgrade: stub
# requires: fx-microharness >= 3.0.0

import json
import sys

from pathlib import Path

here = Path(__file__).parent
(here / "args.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
print("stub says hello")
if (here / "stderr").exists():
    print("boom", file=sys.stderr)
raise SystemExit(int((here / "exit").read_text(encoding="utf-8")) if (here / "exit").exists() else 0)
"""


@dataclass
class Upgrades:
    folder: Path
    macro:  Path
    state:  Path

    @property
    def args(self) -> list[str]:
        return json.loads((self.folder / "args.json").read_text(encoding="utf-8"))

    @property
    def ran(self) -> bool:
        return (self.folder / "args.json").exists()

    @property
    def command(self) -> list[str]:
        return ["-I", str(self.folder / "stub.py"), "--all-quiet", "--root", str(self.macro), "--state", str(self.state)]

    def mark_complete(self) -> None:
        kit = load_kit()
        kit.Record("stub", "2026-11-19 21:00:00+11:00").to_path(kit.Record.path_in(self.state, "stub"))


def load_kit() -> ModuleType:
    spec   = importlib.util.spec_from_file_location("upgrade_record_for_tests", UPGRADES / "_record.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[spec.name] = module                  # type: ignore[union-attr]
    spec.loader.exec_module(module)                  # type: ignore[union-attr]
    return module


@pytest.fixture
def upgrades(world: World, config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Upgrades:
    (macro := (tmp_path / "macro").resolve()).mkdir()
    (macro / ".macrospace").mkdir()
    monkeypatch.chdir(macro)
    (folder := config / "skills" / "fx-agents-install" / "upgrades").mkdir(parents=True)
    (folder / "_record.py").write_bytes((UPGRADES / "_record.py").read_bytes())
    (folder / "stub.py").write_text(STUB, encoding="utf-8")
    return Upgrades(folder, macro, world.home / ".local" / "state" / "fx-agents")


def test_runs_a_pending_upgrade_once_its_program_is_installed(world: World, upgrades: Upgrades, capsys: pytest.CaptureFixture[str]) -> None:
    harness(world, "3.0.0")

    assert world.main("miha") == 0

    assert upgrades.args == upgrades.command[2:]
    out = capsys.readouterr().out
    assert "stub: pending upgrade, run\n    stub says hello\n" in out and "not finished" not in out


def test_runs_even_when_every_program_is_up_to_date(world: World, upgrades: Upgrades, capsys: pytest.CaptureFixture[str]) -> None:
    harness(world, "3.0.0")
    assert world.main("miha") == 0
    (upgrades.folder / "args.json").unlink()
    capsys.readouterr()

    assert world.main("miha") == 0

    assert "up to date" in capsys.readouterr().out and upgrades.ran


def test_does_nothing_when_the_record_is_complete(world: World, upgrades: Upgrades) -> None:
    harness(world, "3.0.0")
    upgrades.mark_complete()

    assert world.main("miha") == 0

    assert not upgrades.ran


def test_runs_again_when_the_record_is_unreadable(world: World, upgrades: Upgrades) -> None:
    harness(world, "3.0.0")
    (path := load_kit().Record.path_in(upgrades.state, "stub")).parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")

    assert world.main("miha") == 0

    assert upgrades.ran


@pytest.mark.parametrize("installed", [None, "2.11.0"])
def test_does_nothing_until_the_required_miha_is_installed(world: World, upgrades: Upgrades, installed: str | None) -> None:
    world.release("fx-microtoolbox", "v1.0.0", {"fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz": tarball({"fx-microtoolbox": b"1"})})
    if installed:
        harness(world, installed)

    assert world.main("miha" if installed else "mito") == 0

    assert not upgrades.ran


def test_does_nothing_for_a_program_the_catalogue_lacks(world: World, upgrades: Upgrades) -> None:
    (upgrades.folder / "stub.py").write_text(STUB.replace("fx-microharness >= 3.0.0", "fx-nothing >= 1.0"), encoding="utf-8")
    harness(world, "3.0.0")

    assert world.main("miha") == 0

    assert not upgrades.ran


def test_a_held_lock_prints_the_command_to_run_later_and_the_install_still_succeeds(world: World, upgrades: Upgrades, capsys: pytest.CaptureFixture[str]) -> None:
    (upgrades.folder / "exit").write_text("1", encoding="utf-8")
    harness(world, "3.0.0")

    assert world.main("miha") == 0

    out = capsys.readouterr().out
    assert f"stub: not finished; once every session is quit, run: python3 {shlex.join(upgrades.command)}" in out


@pytest.mark.parametrize(("code", "stderr"), [(2, False), (1, True)])
def test_a_crashing_upgrade_fails_the_install(world: World, upgrades: Upgrades, capsys: pytest.CaptureFixture[str], code: int, stderr: bool) -> None:
    (upgrades.folder / "exit").write_text(str(code), encoding="utf-8")
    if stderr:
        (upgrades.folder / "stderr").write_text("", encoding="utf-8")
    harness(world, "3.0.0")

    assert world.main("miha") == 1

    captured = capsys.readouterr()
    assert f"stub: FAILED: exit {code}" in captured.err and "failed: upgrade stub" in captured.err


def test_a_script_without_the_header_fails_the_install_and_the_rest_still_run(world: World, upgrades: Upgrades, capsys: pytest.CaptureFixture[str]) -> None:
    (upgrades.folder / "bad.py").write_text("print('no header')\n", encoding="utf-8")
    harness(world, "3.0.0")

    assert world.main("miha") == 1

    err = capsys.readouterr().err
    assert "bad.py: FAILED: bad.py has no `# upgrade:` and `# requires:` header" in err and "failed: upgrade bad" in err
    assert upgrades.ran


def test_the_macrospaces_are_the_one_above_here_and_above_a_linked_checkout(world: World, upgrades: Upgrades, tmp_path: Path) -> None:
    (checkout := (tmp_path / "other" / "fx-microskills").resolve()).mkdir(parents=True)
    (checkout.parent / ".macrospace").mkdir()
    (config := world.home / ".config" / "fx-agents").mkdir(parents=True, exist_ok=True)
    (upgrades.macro / "AGENTS.md").write_text("x", encoding="utf-8")
    layout = world.mod.Layout(world.home, isolated=True)

    assert world.mod.macrospaces(layout) == [upgrades.macro]

    for name, target in (("rules", checkout / "rules"), ("safe-scripts", checkout / "safe-scripts"), ("AGENTS.md", upgrades.macro / "AGENTS.md"),
                         ("unsafe-scripts", Path("/usr/bin"))):
        (config / name).symlink_to(target)

    assert world.mod.macrospaces(layout) == [upgrades.macro, checkout.parent]


def test_no_upgrade_folder_means_no_pending_upgrades(world: World, config: Path) -> None:
    harness(world, "3.0.0")

    assert world.mod.pending_upgrades(world.mod.Layout(world.home, isolated=True)) == []
