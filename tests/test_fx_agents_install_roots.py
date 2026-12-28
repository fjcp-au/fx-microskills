"""
fx-agents-install keeping last known good beside production, and its launcher (164851, from 000540)
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess

from datetime import datetime, timedelta, timezone
from pathlib  import Path
from types    import ModuleType

import pytest

from test_fx_agents_install import SKILLS, World, app_zip, checking, defaults, harness, lists, tarball, world  # noqa: F401


START    = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
LAUNCHER = Path(__file__).parent.parent / "skills" / "fx-agents-install" / "fx-last-known-good.py"


@pytest.fixture
def clock(world: World, monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    """
    The time the installer sees: append to move it
    """
    now = [START]
    monkeypatch.setattr(world.mod, "now", lambda: now[-1])
    return now


@pytest.fixture
def shelf(world: World, monkeypatch: pytest.MonkeyPatch) -> dict[tuple[str, str], dict[str, bytes]]:
    """
    Every release ever published, so an older one can be downloaded again after a newer one is latest
    """
    history: dict[tuple[str, str], dict[str, bytes]] = {}
    original = world.run

    def run(command: list[str], env: dict[str, str] | None = None) -> str:
        match command:
            case ["gh", "release", "view", "--repo", slug, "--json", _, tag] if (slug, tag) in history:
                return json.dumps({"tagName": tag, "assets": [{"name": n} for n in history[slug, tag]]})
            case ["gh", "release", "download", tag, "--repo", slug, "--dir", into, *rest] if (slug, tag) in history:
                for name in (rest[i + 1] for i, token in enumerate(rest) if token == "--pattern"):
                    Path(into, name).write_bytes(history[slug, tag][name])
                return ""
        return original(command, env)

    monkeypatch.setattr(world.mod, "run", run)
    return history


def lkg(world: World) -> Path:
    return world.home / ".local" / "share" / "fx-agents" / "last-known-good"


def prod(world: World) -> Path:
    return world.home / ".cargo" / "bin" / "fx-microtoolbox"


def publish(world: World, shelf: dict[tuple[str, str], dict[str, bytes]], version: str) -> None:
    name = f"fx-microtoolbox-{version}-aarch64-apple-darwin.tar.gz"
    world.release("fx-microtoolbox", f"v{version}", {name: tarball({"fx-microtoolbox": checking(f"fx-microtoolbox {version}")})})
    shelf[("fjcp-au/fx-microtoolbox", f"v{version}")] = world.releases["fjcp-au/fx-microtoolbox"][1]


def after(clock: list[datetime], **span: float) -> None:
    clock.append(clock[-1] + timedelta(**span))


def audit_day(world: World, clock: list[datetime], days: int) -> None:
    folder = world.home / ".local" / "state" / "fx-agents" / "audit"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{(clock[-1].astimezone() + timedelta(days=days)).date().isoformat()}.jsonl").write_text('{"tool": "x"}\n')


def seeded(world: World, clock: list[datetime], shelf: dict[tuple[str, str], dict[str, bytes]]) -> None:
    """
    1.0.0 is production and last known good; 1.1.0 then replaces it in production, within the hour
    """
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    assert world.main("--seed-last-known-good") == 0
    after(clock, minutes=30)
    publish(world, shelf, "1.1.0")
    assert world.main("mito") == 0


# MARK: Seeding

def test_a_dry_run_says_what_it_would_copy_and_copies_nothing(world: World, shelf: dict, capsys: pytest.CaptureFixture[str]) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    capsys.readouterr()

    assert world.main("--seed-last-known-good", "--dry-run") == 0

    said = capsys.readouterr().out
    assert "fx-microtoolbox: would copy 1.0.0" in said and "nothing was copied" in said
    assert not lkg(world).exists()
    assert not (world.home / ".local" / "bin" / "fx-last-known-good").exists()


def test_a_dry_run_goes_with_the_seed_only(world: World) -> None:
    with pytest.raises(SystemExit):
        world.main("mito", "--dry-run")


def test_the_seed_copies_the_releases_own_files_never_productions(world: World, shelf: dict, clock: list[datetime]) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    prod(world).write_bytes(b"#!/bin/sh\necho 'fx-microtoolbox 1.0.0'\n# a development build\n")

    assert world.main("--seed-last-known-good") == 0

    assert b"development build" not in (lkg(world) / "bin" / "fx-microtoolbox").read_bytes()
    assert b"development build" in prod(world).read_bytes()


def test_the_seed_links_the_launcher_and_the_skills_beside_current(world: World, shelf: dict, clock: list[datetime]) -> None:
    publish(world, shelf, "1.0.0")
    world.release("fx-microskills", "v2.0.0", {"fx-microskills-2.0.0.tar.gz": tarball(SKILLS)})
    assert world.main("mito", "misk") == 0

    assert world.main("--seed-last-known-good") == 0

    share = world.home / ".local" / "share" / "fx-microskills"
    assert (share / "last-known-good").resolve() == (share / "lkg-skills").resolve()
    assert os.readlink(share / "last-known-good") == "lkg-skills"
    assert (share / "lkg-skills" / "AGENTS.md").is_file() and not (lkg(world) / "skills").exists()
    assert (share / "current").resolve() == (share / "2.0.0").resolve()
    assert (world.home / ".local" / "bin" / "fx-last-known-good").resolve() == (lkg(world) / "launch").resolve()
    assert (lkg(world) / "launch").read_bytes() == LAUNCHER.read_bytes()


def test_the_seed_names_a_program_whose_file_doesnt_match_and_leaves_it_out(world: World, shelf: dict, capsys: pytest.CaptureFixture[str]) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    shelf["fjcp-au/fx-microtoolbox", "v1.0.0"]["fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz"] += b"tampered"
    capsys.readouterr()

    assert world.main("--seed-last-known-good") == 0

    said = capsys.readouterr().out
    assert "fx-microtoolbox 1.0.0: left out" in said and "doesn't match" in said
    assert not (lkg(world) / "bin" / "fx-microtoolbox").exists()


def test_the_seed_leaves_a_broken_skills_tarball_out_and_links_nothing(world: World, shelf: dict, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-microskills", "v2.0.0", {"fx-microskills-2.0.0.tar.gz": tarball(SKILLS)})
    shelf["fjcp-au/fx-microskills", "v2.0.0"] = world.releases["fjcp-au/fx-microskills"][1]
    assert world.main("misk") == 0
    world.release("fx-microskills", "v2.0.0", {"fx-microskills-2.0.0.tar.gz": tarball({"rules": None})})
    shelf["fjcp-au/fx-microskills", "v2.0.0"] = world.releases["fjcp-au/fx-microskills"][1]
    capsys.readouterr()

    assert world.main("--seed-last-known-good") == 0

    share = world.home / ".local" / "share" / "fx-microskills"
    assert "has no AGENTS.md" in capsys.readouterr().out
    assert not (share / "lkg-skills").exists() and not (share / "last-known-good").is_symlink()


def test_the_seed_refuses_when_last_known_good_is_there(world: World, shelf: dict, capsys: pytest.CaptureFixture[str]) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    assert world.main("--seed-last-known-good") == 0

    assert world.main("--seed-last-known-good") == 1

    assert "already there" in capsys.readouterr().err


def test_the_seed_touches_nothing_of_the_users_own_files(world: World, shelf: dict, clock: list[datetime]) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    config = world.home / ".config" / "fx-agents"
    config.mkdir(parents=True, exist_ok=True)
    (config / "AGENTS.local.md").write_text("mine")
    (config / "microspace.local.toml").write_text("mine")
    before = {p.name: p.read_bytes() for p in config.iterdir() if p.is_file()}

    assert world.main("--seed-last-known-good") == 0

    assert {p.name: p.read_bytes() for p in config.iterdir() if p.is_file()} == before


def test_the_seed_keeps_a_wheel_and_installs_it_into_its_own_uv_folders(world: World, shelf: dict) -> None:
    wheel = "fx_macromail-3.0.0-py3-none-any.whl"
    world.release("fx-macromail", "v3.0.0", {wheel: b"wheel"})
    world.uv_tools = "fx-macromail v3.0.0\n"

    assert world.main("--seed-last-known-good") == 0

    assert (world.home / ".local" / "share" / "fx-agents" / "wheels" / wheel).read_bytes() == b"wheel"
    index = next(i for i, c in enumerate(world.calls) if c[:3] == ["uv", "tool", "install"] and "wheels" in c[-1])
    assert world.envs[index]["UV_TOOL_DIR"] == str(lkg(world) / "uv")
    assert world.envs[index]["UV_TOOL_BIN_DIR"] == str(lkg(world) / "uv" / "bin")
    assert not any(".new" in str(e) for e in world.envs if e)


def test_the_seed_keeps_an_alias_as_a_link_to_its_sibling_inside_the_folder(world: World, shelf: dict) -> None:
    name = "fx-microtoolbox-1.0.0-aarch64-apple-darwin.tar.gz"
    world.release("fx-microtoolbox", "v1.0.0", {name: tarball({"fx-microtoolbox": checking("fx-microtoolbox 1.0.0"), "mica": "fx-microtoolbox"})})
    assert world.main("mito") == 0

    assert world.main("--seed-last-known-good") == 0

    alias = lkg(world) / "bin" / "mica"
    assert alias.is_symlink() and os.readlink(alias) == "fx-microtoolbox"
    assert alias.resolve().is_relative_to(lkg(world).resolve())


def test_a_program_with_nothing_behind_it_is_named_not_checked_and_does_not_fail_the_seed(world: World, tmp_path: Path) -> None:
    folder = tmp_path / "root"
    (folder / "uv" / "bin").mkdir(parents=True)
    (folder / "uv" / "bin" / "gone").symlink_to(tmp_path / "nowhere")
    layout = world.mod.Layout(world.home, isolated=True)

    found = world.mod.check_root(world.mod.Root(folder), layout)

    assert found.ok and found.unchecked == ("gone (nothing behind it)",)


def test_a_seed_that_cant_install_a_uv_tool_in_place_is_not_kept(world: World, shelf: dict, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-macromail", "v3.0.0", {"fx_macromail-3.0.0-py3-none-any.whl": b"wheel"})
    world.uv_tools = "fx-macromail v3.0.0\n"
    original = world.mod.run

    def run(command: list[str], env: dict[str, str] | None = None) -> str:
        if command[:3] == ["uv", "tool", "install"] and env and "UV_TOOL_DIR" in env:
            raise world.mod.Failure("uv said no")
        return original(command, env)

    world.mod.run = run

    assert world.main("--seed-last-known-good") == 1

    assert not lkg(world).exists()


def test_the_seed_copies_an_app_with_its_commands(world: World, shelf: dict, tmp_path: Path) -> None:
    world.release("fx-macroscope", "v4.0.0", {
        "FXMacroscope-4.0.0.zip":           app_zip(tmp_path, "FXMacroscope", "4.0.0", binary=b"app"),
        "fx-macroscope-cli-4.0.0.tar.gz":   tarball({"macs": checking("macs 4.0.0")}),
    })
    assert world.main("macs") == 0

    assert world.main("--seed-last-known-good") == 0

    assert (lkg(world) / "Applications" / "FXMacroscope.app" / "Contents" / "MacOS" / "FXMacroscope").read_bytes() == b"app"
    assert (lkg(world) / "bin" / "macs").is_file()


def test_a_seed_that_cant_read_the_data_is_not_kept(world: World, shelf: dict, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    world.checks["fx-microtoolbox"] = lists(tmp_path / "a.db")

    assert world.main("--seed-last-known-good") == 1

    assert "can't read today's data" in capsys.readouterr().err
    assert not lkg(world).exists() and not lkg(world).with_name("last-known-good.new").exists()


# MARK: A release, and what it does to last known good

def test_a_release_changes_production_and_leaves_last_known_good(world: World, shelf: dict, clock: list[datetime]) -> None:
    seeded(world, clock, shelf)

    assert b"1.1.0" in prod(world).read_bytes()
    assert b"1.0.0" in (lkg(world) / "bin" / "fx-microtoolbox").read_bytes()


def test_a_release_says_whether_last_known_good_can_read_the_data(world: World, shelf: dict, clock: list[datetime], capsys: pytest.CaptureFixture[str]) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    assert world.main("--seed-last-known-good") == 0
    capsys.readouterr()
    world.checks["fx-microtoolbox"] = (0, "", "")
    publish(world, shelf, "1.1.0")

    assert world.main("mito") == 0

    assert "last known good can read today's data" in capsys.readouterr().out


def test_a_release_says_when_last_known_good_cant_read_the_data(world: World, shelf: dict, clock: list[datetime], capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    assert world.main("--seed-last-known-good") == 0
    capsys.readouterr()
    publish(world, shelf, "1.1.0")
    world.checks["fx-microtoolbox"] = (0, "", "")
    original = world.mod.probe

    def probe(command: list[str], env: dict[str, str] | None = None, timeout: float = 60, cwd: str | None = None) -> subprocess.CompletedProcess[str] | None:
        if str(lkg(world)) in command[0] and "last-known-good.new" not in command[0]:
            return subprocess.CompletedProcess(command, 1, json.dumps({"path": "x", "reason": "new format"}) + "\n", "")
        return original(command, env, timeout, cwd)

    world.mod.probe = probe
    assert world.main("mito") == 0

    assert "last known good can NOT read today's data: fx-microtoolbox can't read 1 of your files" in capsys.readouterr().err


# MARK: Promotion by use

def test_production_replaces_last_known_good_after_a_day_of_use(world: World, shelf: dict, clock: list[datetime]) -> None:
    seeded(world, clock, shelf)
    after(clock, days=2)
    audit_day(world, clock, 1)
    publish(world, shelf, "1.2.0")

    assert world.main("mito") == 0

    assert b"1.1.0" in (lkg(world) / "bin" / "fx-microtoolbox").read_bytes()
    assert b"1.2.0" in prod(world).read_bytes()
    assert not lkg(world).with_name("last-known-good.new").exists()


@pytest.mark.parametrize("reason", ["too soon", "no audit day", "empty audit day", "launcher ran since", "process running"])
def test_last_known_good_stays_when_production_hasnt_earned_the_place(world: World, shelf: dict, clock: list[datetime], reason: str) -> None:
    seeded(world, clock, shelf)
    match reason:
        case "too soon":
            after(clock, hours=23)
            audit_day(world, clock, 1)
        case "no audit day":
            after(clock, days=2)
        case "empty audit day":
            after(clock, days=2)
            audit_day(world, clock, 1)
            next((world.home / ".local" / "state" / "fx-agents" / "audit").glob("*.jsonl")).write_text("")
        case "launcher ran since":
            after(clock, days=2)
            audit_day(world, clock, 1)
            (world.home / ".local" / "state" / "fx-agents" / "install-record.json").write_text(json.dumps({
                "production-changed": clock[0].isoformat(), "launcher-started": (clock[-1] - timedelta(hours=1)).isoformat()}))
        case "process running":
            after(clock, days=2)
            audit_day(world, clock, 1)
            world.pgrep = 0
    publish(world, shelf, "1.2.0")

    assert world.main("mito") == 0

    assert b"1.0.0" in (lkg(world) / "bin" / "fx-microtoolbox").read_bytes()
    assert b"1.2.0" in prod(world).read_bytes()


def test_a_run_tries_to_promote_once_even_when_its_first_program_fails(world: World, shelf: dict, clock: list[datetime], monkeypatch: pytest.MonkeyPatch) -> None:
    seeded(world, clock, shelf)
    after(clock, days=2)
    audit_day(world, clock, 1)
    publish(world, shelf, "1.2.0")
    world.release("fx-microskills", "v2.0.0", {"fx-microskills-2.0.0.tar.gz": tarball(SKILLS)})
    tried: list[str] = []
    refused: list[str] = []
    refresh, checked = world.mod.refresh_root, world.mod.check_data

    def refreshing(layout: object) -> list[str]:
        tried.append("refresh")
        return refresh(layout)

    def check_data(release: object, asset: Path, layout: object) -> object:
        if not refused:
            refused.append("first")
            raise world.mod.Failure("no")
        return checked(release, asset, layout)

    monkeypatch.setattr(world.mod, "refresh_root", refreshing)
    monkeypatch.setattr(world.mod, "check_data", check_data)

    assert world.main("mito", "misk") == 1

    assert tried == ["refresh"]


def test_a_promotion_that_cant_read_the_data_leaves_last_known_good_as_it_was(world: World, shelf: dict, clock: list[datetime], capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    seeded(world, clock, shelf)
    after(clock, days=2)
    audit_day(world, clock, 1)
    publish(world, shelf, "1.2.0")
    world.checks["fx-microtoolbox"] = lists(tmp_path / "a.db")
    capsys.readouterr()

    world.main("mito")

    assert b"1.0.0" in (lkg(world) / "bin" / "fx-microtoolbox").read_bytes()
    assert "last known good was left as it was" in capsys.readouterr().err


def test_a_release_with_no_last_known_good_makes_none(world: World, shelf: dict, clock: list[datetime]) -> None:
    publish(world, shelf, "1.0.0")
    assert world.main("mito") == 0
    after(clock, days=2)
    audit_day(world, clock, 1)
    publish(world, shelf, "1.1.0")

    assert world.main("mito") == 0

    assert not lkg(world).exists()


# MARK: The launcher

@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "root"
    (folder / "bin").mkdir(parents=True)
    (folder / "Applications" / "FXMacroscope.app").mkdir(parents=True)
    shutil.copyfile(LAUNCHER, folder / "launch")
    return folder


def launcher(root: Path) -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("launch", str(root / "launch"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("launch", loader))
    loader.exec_module(module)
    return module


def fake(root: Path, name: str, exit_code: int = 0, out: str = "", err: str = "") -> None:
    (said := root / "said").mkdir(exist_ok=True)
    (said / f"{name}.out").write_text(out)
    (said / f"{name}.err").write_text(err)
    (path := root / "bin" / name).write_text(f"#!/bin/sh\ncat '{said / name}.out'\ncat '{said / name}.err' >&2\nexit {exit_code}\n")
    path.chmod(0o755)


class Opened(list):
    """
    The apps the launcher started, and the launcher module that started them
    """
    module: ModuleType


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch, root: Path) -> Opened:
    opened        = Opened()
    opened.module = launcher(root)
    monkeypatch.setattr(opened.module, "running", lambda app: False)
    monkeypatch.setattr(opened.module, "start", lambda app: opened.append(app) or True)
    return opened


def test_the_launcher_starts_the_app_from_its_own_folder(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake(root, "fx-microtoolbox")

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 0  # type: ignore[attr-defined]

    assert started == [root / "Applications" / "FXMacroscope.app"]
    assert "once FXMacroscope is quit and started this way" in capsys.readouterr().out
    assert "launcher-started" in json.loads((tmp_path / "s" / "install-record.json").read_text())


def test_the_launcher_keeps_what_is_already_in_the_record(started: list[Path], root: Path, tmp_path: Path) -> None:
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "install-record.json").write_text(json.dumps({"production-changed": "2026-12-14T09:00:00+00:00"}))

    started.module.main(home=tmp_path / "h", state=tmp_path / "s")  # type: ignore[attr-defined]

    assert set(json.loads((tmp_path / "s" / "install-record.json").read_text())) == {"production-changed", "launcher-started"}


def test_the_launcher_refuses_while_productions_app_runs(started: list[Path], root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(started.module, "running", lambda app: app == tmp_path / "h" / "Applications" / "FXMacroscope.app")  # type: ignore[attr-defined]

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 1  # type: ignore[attr-defined]

    assert started == [] and "quit it" in capsys.readouterr().err


def test_the_launcher_refuses_with_the_reason_when_data_cant_be_read(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake(root, "fx-microtoolbox", 1, json.dumps({"path": "/data/a.db", "reason": "newer format"}) + "\n")

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 1  # type: ignore[attr-defined]

    assert started == []
    assert "fx-microtoolbox: /data/a.db: newer format" in capsys.readouterr().err
    assert not (tmp_path / "s" / "install-record.json").exists()


def test_the_launcher_names_a_program_with_no_check_but_still_starts(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake(root, "fx-microscope", 2, err="error: unexpected argument '--check-data' found\n")

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 0  # type: ignore[attr-defined]

    assert "not checked against your data (no --check-data yet): fx-microscope" in capsys.readouterr().out
    assert len(started) == 1


def test_the_launcher_refuses_a_program_that_fails_to_check(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake(root, "fx-microtoolbox", 3, err="boom\n")

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 1  # type: ignore[attr-defined]

    assert "failed (exit 3): boom" in capsys.readouterr().err


def test_the_launcher_refuses_a_program_that_wont_run(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (root / "bin" / "fx-broken").write_text("not a program")
    (root / "bin" / "fx-broken").chmod(0o755)

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 1  # type: ignore[attr-defined]

    assert "fx-broken wouldn't run" in capsys.readouterr().err


def test_the_launcher_refuses_without_the_app(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.rmtree(root / "Applications")

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 1  # type: ignore[attr-defined]

    assert "has no FXMacroscope" in capsys.readouterr().err


def test_the_launcher_skips_aliases_and_reads_a_line_it_cant_parse_as_it_is(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake(root, "fx-microtoolbox", 1, "plain words\n")
    (root / "bin" / "mica").symlink_to("fx-microtoolbox")

    started.module.main(home=tmp_path / "h", state=tmp_path / "s")  # type: ignore[attr-defined]

    said = capsys.readouterr().err
    assert "fx-microtoolbox: plain words" in said
    assert "mica:" not in said


def test_the_launcher_starts_the_app_by_its_path_and_sets_nothing(root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    module = launcher(root)
    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(module.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)) or subprocess.CompletedProcess(command, 0))

    assert module.start(tmp_path / "A.app") is True

    assert calls == [(["/usr/bin/open", str(tmp_path / "A.app")], {"check": False})]


def test_the_launcher_knows_productions_app_is_running_from_pgrep(root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    module = launcher(root)
    seen: list[list[str]] = []
    monkeypatch.setattr(module.subprocess, "run", lambda command, **kwargs: seen.append(command) or subprocess.CompletedProcess(command, 0))

    assert module.running(tmp_path / "A.app") is True
    assert seen == [["pgrep", "-a", "-f", f"{tmp_path / 'A.app'}/Contents/MacOS/"]]


def test_the_launcher_says_not_running_when_pgrep_finds_nothing(root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    module = launcher(root)
    monkeypatch.setattr(module.subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(command, 1))

    assert module.running(tmp_path / "A.app") is False


def test_the_launcher_cant_tell_when_pgrep_cant_list_processes(root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    module = launcher(root)
    monkeypatch.setattr(module.subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(command, 3))

    with pytest.raises(OSError):
        module.running(tmp_path / "A.app")


def running_cant_tell(app: Path) -> bool:
    raise OSError("pgrep exited 3")


def test_the_launcher_refuses_when_it_cant_tell_whether_productions_app_runs(started: list[Path], root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(started.module, "running", running_cant_tell)  # type: ignore[attr-defined]

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 1  # type: ignore[attr-defined]

    assert started == [] and "could not tell" in capsys.readouterr().err


def test_a_promotion_refuses_when_it_cant_tell_whether_a_process_runs_from_last_known_good(world: World, shelf: dict, clock: list[datetime], capsys: pytest.CaptureFixture[str]) -> None:
    seeded(world, clock, shelf)
    after(clock, days=2)
    audit_day(world, clock, 1)
    publish(world, shelf, "1.2.0")
    world.pgrep = 3
    capsys.readouterr()

    world.main("mito")

    assert b"1.0.0" in (lkg(world) / "bin" / "fx-microtoolbox").read_bytes()
    assert "could not tell whether a process is running" in capsys.readouterr().err
    assert world.pgreps[0][:3] == ["pgrep", "-a", "-f"]


def test_a_promotion_refuses_while_a_process_runs_from_last_known_good(world: World, shelf: dict, clock: list[datetime], capsys: pytest.CaptureFixture[str]) -> None:
    seeded(world, clock, shelf)
    after(clock, days=2)
    audit_day(world, clock, 1)
    publish(world, shelf, "1.2.0")
    world.pgrep = 0
    capsys.readouterr()

    world.main("mito")

    assert b"1.0.0" in (lkg(world) / "bin" / "fx-microtoolbox").read_bytes()
    assert "quit it first" in capsys.readouterr().err


def test_the_launcher_finds_its_programs_in_uvs_folder_too(root: Path) -> None:
    (root / "uv" / "bin").mkdir(parents=True)
    (root / "uv" / "bin" / "fx-macromail").write_text("x")

    assert [p.name for p in launcher(root).programs(root)] == ["fx-macromail"]


def test_the_launcher_names_a_program_with_nothing_behind_it_and_still_starts(started: list[Path], root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (root / "uv" / "bin").mkdir(parents=True)
    (root / "uv" / "bin" / "fx-macromail").symlink_to(tmp_path / "nowhere")

    assert started.module.main(home=tmp_path / "h", state=tmp_path / "s") == 0  # type: ignore[attr-defined]

    assert "fx-macromail (nothing behind it)" in capsys.readouterr().out


@pytest.mark.skipif(not Path("/usr/bin/python3").exists(), reason="the Mac's own Python isn't here")
def test_the_launcher_loads_under_the_macs_own_python(root: Path, tmp_path: Path) -> None:
    code = f"import runpy, sys; runpy.run_path({str(root / 'launch')!r}, run_name='launch'); print(sys.version_info[:2])"

    done = subprocess.run(["/usr/bin/python3", "-c", code], capture_output=True, text=True, check=False, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", **({"DEVELOPER_DIR": os.environ["DEVELOPER_DIR"]} if "DEVELOPER_DIR" in os.environ else {})})

    assert done.returncode == 0, done.stderr
    assert "(3, " in done.stdout


# MARK: Gaps left when the wow tests went (063610)

def test_the_seed_puts_fx_microharnesss_shipped_files_in_the_defaults_folder(world: World, shelf: dict) -> None:
    harness(world, "1.91.0")
    shelf["fjcp-au/fx-microharness", "v1.91.0"] = world.releases["fjcp-au/fx-microharness"][1]
    assert world.main("miha") == 0

    assert world.main("--seed-last-known-good") == 0

    assert (lkg(world) / "defaults" / "microspace.toml").read_bytes() == defaults("1.91.0")
    assert (lkg(world) / "defaults" / "microspace.toml").stat().st_mode & 0o777 == 0o644
    assert not (lkg(world) / "bin" / "microspace.toml").exists()


def test_the_seed_leaves_an_app_out_when_its_commands_asset_is_gone(world: World, shelf: dict, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = app_zip(tmp_path, "FXMacroscope", "1.31.0")
    world.release("fx-macroscope", "v1.31.0", {"FXMacroscope-1.31.0.zip": app, "fx-macroscope-cli-1.31.0.tar.gz": tarball({"macs": b"x"})})
    assert world.main("macs") == 0
    world.release("fx-macroscope", "v1.31.0", {"FXMacroscope-1.31.0.zip": app})
    shelf["fjcp-au/fx-macroscope", "v1.31.0"] = world.releases["fjcp-au/fx-macroscope"][1]
    capsys.readouterr()

    assert world.main("--seed-last-known-good") == 0

    assert "has no fx-macroscope-cli-1.31.0.tar.gz" in capsys.readouterr().out


def test_the_seed_leaves_an_app_out_when_its_zip_holds_another_app(world: World, shelf: dict, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-nanovisor", "v1.0.0", {"FXNanovisor-1.0.0.zip": app_zip(tmp_path, "FXNanovisor", "1.0.0")})
    assert world.main("navi") == 0
    (other := tmp_path / "other").mkdir()
    world.release("fx-nanovisor", "v1.0.0", {"FXNanovisor-1.0.0.zip": app_zip(other, "Other", "1.0.0")})
    shelf["fjcp-au/fx-nanovisor", "v1.0.0"] = world.releases["fjcp-au/fx-nanovisor"][1]
    capsys.readouterr()

    assert world.main("--seed-last-known-good") == 0

    assert "holds no FXNanovisor.app" in capsys.readouterr().out


def test_the_seed_copies_an_app_that_has_no_commands(world: World, shelf: dict, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    world.release("fx-nanovisor", "v1.0.0", {"FXNanovisor-1.0.0.zip": app_zip(tmp_path, "FXNanovisor", "1.0.0")})
    shelf["fjcp-au/fx-nanovisor", "v1.0.0"] = world.releases["fjcp-au/fx-nanovisor"][1]
    assert world.main("navi") == 0
    capsys.readouterr()

    assert world.main("--seed-last-known-good") == 0

    assert "fx-nanovisor: 1.0.0" in capsys.readouterr().out


def test_a_refresh_without_the_launcher_beside_the_script_fails_and_leaves_no_new_root(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    layout = world.mod.Layout(world.home, isolated=True)
    monkeypatch.setattr(world.mod, "LAUNCHER", "no-such-launcher.py")

    with pytest.raises(world.mod.Failure, match="isn't beside this script"):
        world.mod.refresh_root(layout)

    assert not layout.lkg.with_name(f"{layout.lkg.name}.new").exists()


def test_the_check_names_a_program_that_wont_run_and_one_that_fails(world: World, tmp_path: Path) -> None:
    layout = world.mod.Layout(world.home, isolated=True)
    root = world.mod.Root(tmp_path / "root")
    root.bin.mkdir(parents=True)
    for name in ("one", "two"):
        (root.bin / name).write_bytes(b"x")
    world.checks |= {"one": None, "two": (3, "", "boom")}

    readable = world.mod.check_root(root, layout)

    assert readable.unreadable == (f"one wouldn't run, or took over {world.mod.CHECK_LIMIT} seconds", "two failed (exit 3)")
