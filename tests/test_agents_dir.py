"""
The agents-dir upgrade script, and the upgrade records it shares with the installer, against throwaway trees: never a real microspace
"""

import importlib.util
import json
import runpy
import shutil
import subprocess
import sys

from collections.abc import Iterator
from contextlib      import contextmanager
from pathlib         import Path
from types           import ModuleType

import pytest


UPGRADES = Path(__file__).parent.parent / "skills" / "fx-agents-install" / "upgrades"
SCRIPT   = UPGRADES / "agents-dir.py"
HOLD     = "import fcntl, os, sys\nfd = os.open(sys.argv[1], os.O_RDONLY)\nfcntl.flock(fd, fcntl.LOCK_EX)\nprint('held', flush=True)\nsys.stdin.read()\n"


def load(path: Path, name: str) -> ModuleType:
    spec   = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[name] = module
    spec.loader.exec_module(module)                  # type: ignore[union-attr]
    return module


@pytest.fixture
def mod() -> ModuleType:
    return load(SCRIPT, "agents_dir")


@pytest.fixture
def kit() -> ModuleType:
    return load(UPGRADES / "_record.py", "record_kit")


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


def make_store(root: Path, ids: tuple[str, ...] = ("2026-11-03-100000+1100-a", "2026-11-03-110000+1100-b"), gitignore: str | None = "/config.local.toml\nconvos/\n",
               store: str = "convos", anonymous: bool = False) -> Path:
    base = root if anonymous else root / ".microspace"
    (base / store).mkdir(parents=True)
    (base / store / ".gitignore").write_text("*\n!.gitignore\n", encoding="utf-8")
    for agent in ids:
        (folder := base / store / agent / "segments").mkdir(parents=True)
        (folder / "0001.jsonl").write_text(f"history of {agent}\n", encoding="utf-8")
        (base / store / agent / "meta.json").write_text(f'{{"id": "{agent}"}}', encoding="utf-8")
        (base / store / agent / "mica.lock").write_text('{"format": "mica-conversation-lock", "version": 1, "pid": 1}', encoding="utf-8")
    if gitignore is not None and not anonymous:
        (base / ".gitignore").write_text(gitignore, encoding="utf-8")
    return base


def snapshot(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


@contextmanager
def held(lock: Path) -> Iterator[subprocess.Popen[str]]:
    """
    A live session, as far as the script can tell: another process holding the flock, with its own pid in the lock's payload
    """
    process = subprocess.Popen([sys.executable, "-c", HOLD, str(lock)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert process.stdout is not None and process.stdout.readline().strip() == "held"
    lock.write_text(json.dumps({"format": "mica-conversation-lock", "version": 1, "pid": process.pid}), encoding="utf-8")
    try:
        yield process
    finally:
        assert process.stdin is not None
        process.stdin.close()
        process.wait()
        process.stdout.close()


def run(mod: ModuleType, state: Path, *argv: str) -> int:
    return mod.main([*argv, "--state", str(state)])


# MARK: One microspace

def test_upgrades_a_store_with_everything_in_it_unchanged(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root   = tmp_path / "ms"
    base   = make_store(root)
    before = snapshot(base / "convos")

    assert run(mod, state, "--microspace", str(root)) == 0

    assert not (base / "convos").exists()
    assert snapshot(base / "agents") == before
    assert (base / ".gitignore").read_text(encoding="utf-8") == "/config.local.toml\nconvos/\nagents/\n"
    assert capsys.readouterr().out.splitlines() == [f"{root}: upgraded", "1 upgraded, 0 already current, 0 skipped, 0 failed"]


@pytest.mark.parametrize(("before", "after"), [
    ("convos/\n",         "convos/\nagents/\n"),
    ("/convos/\n",        "/convos/\n/agents/\n"),
    ("convos",            "convos\nagents\n"),
    ("/convos",           "/convos\n/agents\n"),
    ("convos/\nagents/\n", "convos/\nagents/\n"),
    ("target/\n",         "target/\n"),
])
def test_the_gitignore_gains_the_line_that_matches_its_old_one(mod: ModuleType, tmp_path: Path, state: Path, before: str, after: str) -> None:
    base = make_store(tmp_path / "ms", gitignore=before)

    assert run(mod, state, "--microspace", str(tmp_path / "ms")) == 0

    assert (base / ".gitignore").read_text(encoding="utf-8") == after


def test_a_store_without_a_gitignore_is_still_moved(mod: ModuleType, tmp_path: Path, state: Path) -> None:
    base = make_store(tmp_path / "ms", gitignore=None)

    assert run(mod, state, "--microspace", str(tmp_path / "ms")) == 0

    assert (base / "agents").is_dir() and not (base / ".gitignore").exists()


def test_a_gitignore_that_cant_be_edited_is_said_but_the_move_stands(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = make_store(tmp_path / "ms", gitignore=None)
    (base / ".gitignore").mkdir()

    assert run(mod, state, "--microspace", str(tmp_path / "ms")) == 0

    assert (base / "agents").is_dir()
    assert ".gitignore not updated" in capsys.readouterr().out


def test_an_anonymous_folder_has_no_gitignore_to_extend(mod: ModuleType, tmp_path: Path, state: Path) -> None:
    folder = tmp_path / "anon" / "Users-sam-x"
    make_store(folder, anonymous=True)

    assert run(mod, state, "--microspace", str(folder)) == 0

    assert (folder / "agents").is_dir() and not (folder / "convos").exists() and not (folder / ".gitignore").exists()


def test_a_store_already_on_agents_or_with_neither_is_current(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_store(tmp_path / "new", store="agents")
    (tmp_path / "none" / ".microspace").mkdir(parents=True)
    before = snapshot(tmp_path / "new")

    assert run(mod, state, "--microspace", str(tmp_path / "new"), "--microspace", str(tmp_path / "none")) == 0

    assert snapshot(tmp_path / "new") == before
    assert capsys.readouterr().out.count("already current") == 3


def test_an_empty_agents_folder_is_removed_and_the_move_goes_on(mod: ModuleType, tmp_path: Path, state: Path) -> None:
    base = make_store(tmp_path / "ms")
    (base / "agents").mkdir()
    (base / "agents" / ".DS_Store").write_bytes(b"finder")

    assert run(mod, state, "--microspace", str(tmp_path / "ms")) == 0

    assert not (base / "convos").exists() and (base / "agents" / "2026-11-03-100000+1100-a").is_dir() and not (base / "agents" / ".DS_Store").exists()


def test_both_stores_with_agents_in_each_move_nothing(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "ms"
    base = make_store(root)
    (base / "agents" / "2026-11-09-090000+1100-c").mkdir(parents=True)
    before = (snapshot(base / "convos"), sorted(p.name for p in (base / "agents").iterdir()))

    assert run(mod, state, "--microspace", str(root)) == 1

    assert (snapshot(base / "convos"), sorted(p.name for p in (base / "agents").iterdir())) == before
    out = capsys.readouterr().out
    assert "skipped: both present" in out and f"to finish: python3 -I {SCRIPT} --microspace {root}" in out


def test_a_live_session_skips_its_microspace_alone_and_a_rerun_finishes_it(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    live, other = tmp_path / "live", tmp_path / "other"
    base        = make_store(live)
    make_store(other)

    with held(base / "convos" / "2026-11-03-100000+1100-a" / "mica.lock") as process:
        before = snapshot(base / "convos")
        assert run(mod, state, "--microspace", str(live), "--microspace", str(other)) == 1
        out = capsys.readouterr().out
        assert f"{live}: skipped: live session (2026-11-03-100000+1100-a, pid {process.pid}" in out
        assert f"to finish: python3 -I {SCRIPT} --microspace {live}" in out
        assert snapshot(base / "convos") == before and not (base / "agents").exists()
        assert (other / ".microspace" / "agents").is_dir()

    assert run(mod, state, "--microspace", str(live)) == 0
    assert (base / "agents").is_dir() and not (base / "convos").exists()


def test_a_lock_that_cant_be_taken_fails_that_microspace(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = make_store(tmp_path / "ms")
    (lock := base / "convos" / "2026-11-03-100000+1100-a" / "mica.lock").chmod(0)

    try:
        assert run(mod, state, "--microspace", str(tmp_path / "ms")) == 1
    finally:
        lock.chmod(0o644)

    assert "failed: " in capsys.readouterr().out and (base / "convos").is_dir()


def test_a_lock_with_no_readable_payload_has_an_unknown_holder(mod: ModuleType, tmp_path: Path) -> None:
    (lock := tmp_path / "mica.lock").write_text("not json", encoding="utf-8")
    assert mod.holder(lock) == "holder unknown"
    assert mod.holder(tmp_path / "missing.lock") == "holder unknown"
    lock.write_text('{"pid": "x"}', encoding="utf-8")
    assert mod.holder(lock) == "holder unknown"
    lock.write_text("[1]", encoding="utf-8")
    assert mod.holder(lock) == "holder unknown"


def test_the_holders_command_is_best_effort(mod: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (lock := tmp_path / "mica.lock").write_text('{"pid": 4242}', encoding="utf-8")

    def refused(*_: object, **__: object) -> None:
        raise PermissionError("ps")

    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="/usr/bin/miha\n"))
    assert mod.holder(lock) == "pid 4242 (miha)"
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout=""))
    assert mod.holder(lock) == "pid 4242"
    monkeypatch.setattr(mod.subprocess, "run", refused)
    assert mod.holder(lock) == "pid 4242"


def test_dry_run_changes_nothing_and_writes_no_record(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root   = tmp_path / "ms"
    base   = make_store(root)
    before = (snapshot(base / "convos"), (base / ".gitignore").read_text(encoding="utf-8"))

    assert run(mod, state, "--microspace", str(root), "--dry-run") == 0

    assert (snapshot(base / "convos"), (base / ".gitignore").read_text(encoding="utf-8")) == before and not (base / "agents").exists()
    assert not (state / "upgrades").exists()
    assert capsys.readouterr().out.splitlines() == [f"{root}: would upgrade", "1 would be upgraded, 0 already current, 0 skipped, 0 failed"]


# MARK: Finding the stores

def test_finds_the_scratch_and_anonymous_stores_and_walks_a_nested_macrospace(mod: ModuleType, tmp_path: Path, state: Path) -> None:
    macro = tmp_path / "macro"
    for found in (macro / "tools" / "a", macro / "b", macro / "tools" / "deep" / "er" / "c", macro):
        make_store(found)
    for hidden in ("tmp", "node_modules", ".git", "target", ".build"):
        make_store(macro / hidden / "x")
    make_store(macro / "tools" / "d" / "e" / "f" / "g" / "h")
    make_store(state / "scratch" / "2026-11-15-scratch-171111")
    make_store(state / "anonymous" / "Users-sam-x", anonymous=True)
    (state / "scratch" / "no-microspace").mkdir()
    (macro / "link").symlink_to(macro / "b")
    (macro / "locked").mkdir()
    (macro / "locked").chmod(0)

    try:
        assert run(mod, state, "--root", str(macro)) == 0
    finally:
        (macro / "locked").chmod(0o755)

    moved   = {p.parent.parent.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("agents") if p.parent.name == ".microspace"}
    skipped = {p.parent.parent.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("convos") if p.parent.name == ".microspace"}
    assert moved == {"macro/tools/a", "macro/b", "macro/tools/deep/er/c", "macro", "state/scratch/2026-11-15-scratch-171111"}
    assert skipped == {f"macro/{h}/x" for h in ("tmp", "node_modules", ".git", "target", ".build")} | {"macro/tools/d/e/f/g/h"}
    assert (state / "anonymous" / "Users-sam-x" / "agents").is_dir()


def test_a_path_that_is_not_a_microspace_fails(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "plain").mkdir()

    assert run(mod, state, "--microspace", str(tmp_path / "plain"), "--root", str(tmp_path / "missing")) == 1

    out = capsys.readouterr().out
    assert f"{tmp_path / 'plain'}: failed: not a microspace" in out and f"{tmp_path / 'missing'}: failed: not a directory" in out


def test_a_place_named_twice_is_upgraded_once(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_store(tmp_path / "macro" / "ms")

    assert run(mod, state, "--root", str(tmp_path / "macro"), "--microspace", str(tmp_path / "macro" / "ms")) == 0

    assert "1 upgraded" in capsys.readouterr().out


def test_the_default_state_follows_the_environment(mod: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_store(tmp_path / "state" / "fx-agents" / "scratch" / "s")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(sys, "argv", ["agents-dir"])

    assert mod.main() == 0

    assert (tmp_path / "state" / "fx-agents" / "scratch" / "s" / ".microspace" / "agents").is_dir()
    assert (tmp_path / "state" / "fx-agents" / "upgrades" / "agents-dir.json").is_file()


# MARK: All quiet

def test_all_quiet_moves_nothing_anywhere_while_one_agent_is_held(mod: ModuleType, tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    a, b = make_store(tmp_path / "macro" / "a"), make_store(tmp_path / "macro" / "b")

    with held(b / "convos" / "2026-11-03-110000+1100-b" / "mica.lock") as process:
        before = (snapshot(a / "convos"), snapshot(b / "convos"))
        assert run(mod, state, "--root", str(tmp_path / "macro"), "--all-quiet") == 1
        assert (snapshot(a / "convos"), snapshot(b / "convos")) == before and not (a / "agents").exists() and not (b / "agents").exists()

    out = capsys.readouterr().out
    assert f"{tmp_path / 'macro' / 'b'}: 2026-11-03-110000+1100-b, pid {process.pid}" in out and "nothing was moved" in out
    assert not (state / "upgrades").exists()


def test_all_quiet_upgrades_everything_when_nothing_is_held(mod: ModuleType, tmp_path: Path, state: Path) -> None:
    for name in ("a", "b"):
        make_store(tmp_path / "macro" / name)

    assert run(mod, state, "--root", str(tmp_path / "macro"), "--all-quiet") == 0

    assert all((tmp_path / "macro" / n / ".microspace" / "agents").is_dir() for n in ("a", "b"))


# MARK: The record

def test_the_record_is_complete_only_after_a_clean_run_and_keeps_what_was_upgraded(mod: ModuleType, kit: ModuleType, tmp_path: Path, state: Path) -> None:
    done, live = tmp_path / "done", tmp_path / "live"
    make_store(done)
    base = make_store(live)
    path = kit.Record.path_in(state, "agents-dir")

    with held(base / "convos" / "2026-11-03-100000+1100-a" / "mica.lock"):
        assert run(mod, state, "--microspace", str(done), "--microspace", str(live)) == 1
    first = kit.Record.from_path(path)
    assert not first.complete and json.loads(path.read_text(encoding="utf-8"))["state"] == "incomplete"
    assert {r.path: r.status for r in first.results} == {str(done): kit.Status.UPGRADED, str(live): kit.Status.SKIPPED_LIVE}

    assert run(mod, state, "--microspace", str(live), "--microspace", str(done)) == 0
    second = kit.Record.from_path(path)
    assert second.complete and json.loads(path.read_text(encoding="utf-8"))["state"] == "complete"
    assert {r.path: r.status for r in second.results} == {str(done): kit.Status.UPGRADED, str(live): kit.Status.UPGRADED}


def test_a_run_that_is_only_current_after_a_skip_is_not_complete_until_the_skip_is_done(mod: ModuleType, kit: ModuleType, tmp_path: Path, state: Path) -> None:
    done, live = tmp_path / "done", tmp_path / "live"
    make_store(done)
    base = make_store(live)

    with held(base / "convos" / "2026-11-03-100000+1100-a" / "mica.lock"):
        run(mod, state, "--microspace", str(done), "--microspace", str(live))
        assert run(mod, state, "--microspace", str(done)) == 0
        assert not kit.Record.from_path(kit.Record.path_in(state, "agents-dir")).complete


def test_places_that_vanished_drop_out_of_the_record(mod: ModuleType, kit: ModuleType, tmp_path: Path, state: Path) -> None:
    gone, kept = tmp_path / "gone", tmp_path / "kept"
    make_store(gone), make_store(kept)
    assert run(mod, state, "--microspace", str(gone)) == 0
    shutil.rmtree(gone)

    assert run(mod, state, "--microspace", str(kept)) == 0

    assert [r.path for r in kit.Record.from_path(kit.Record.path_in(state, "agents-dir")).results] == [str(kept)]


def test_an_unreadable_record_is_replaced(mod: ModuleType, kit: ModuleType, tmp_path: Path, state: Path) -> None:
    make_store(tmp_path / "ms")
    (path := kit.Record.path_in(state, "agents-dir")).parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")

    assert run(mod, state, "--microspace", str(tmp_path / "ms")) == 0

    assert kit.Record.from_path(path).complete


@pytest.mark.parametrize("text", ["{", "[]", '{"format": "other", "version": 1}', '{"format": "fx-agents-upgrade", "version": 9}',
                                  '{"format": "fx-agents-upgrade", "version": 1, "name": "n", "stamp": "s", "results": [{"path": "p", "status": "nope", "detail": "", "stamp": ""}]}',
                                  '{"format": "fx-agents-upgrade", "version": 1, "name": "n", "stamp": "s", "results": ["x"]}',
                                  '{"format": "fx-agents-upgrade", "version": 1}'])
def test_a_file_that_isnt_a_record_is_refused(kit: ModuleType, tmp_path: Path, text: str) -> None:
    (path := tmp_path / "r.json").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        kit.Record.from_path(path)


def test_a_missing_record_is_refused(kit: ModuleType, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        kit.Record.from_path(tmp_path / "none.json")


def test_a_second_upgrade_script_reuses_the_record_schema(kit: ModuleType, tmp_path: Path) -> None:
    script = tmp_path / "second.py"
    script.write_text("# upgrade: second-one\n# requires: fx-microharness >= 4.2\n\nprint('dummy')\n", encoding="utf-8")
    upgrade = kit.Upgrade.from_script(script)
    assert (upgrade.name, upgrade.program, upgrade.minimum) == ("second-one", "fx-microharness", (4, 2))
    assert not upgrade.met_by(None) and not upgrade.met_by("4.1.9") and upgrade.met_by("4.2.0") and upgrade.met_by("10.0.0-rc1")

    place = tmp_path / "place"
    place.mkdir()
    record = kit.Record(upgrade.name, "2026-11-19 21:00:00+11:00").after([kit.Result(str(place), kit.Status.UPGRADED, "", "2026-11-19 21:00:00+11:00")], "2026-11-19 21:00:01+11:00")
    record.to_path(path := kit.Record.path_in(tmp_path / "state", upgrade.name))

    assert kit.Record.from_path(path) == record and record.complete and path.name == "second-one.json"


def test_a_script_without_the_header_is_refused(kit: ModuleType, tmp_path: Path) -> None:
    (script := tmp_path / "bad.py").write_text("# requires: x >= 1\n# upgrade: y\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no `# upgrade:`"):
        kit.Upgrade.from_script(script)


def test_the_user_state_follows_xdg_state_home(kit: ModuleType, tmp_path: Path) -> None:
    assert kit.user_state({"XDG_STATE_HOME": "/x/state"}, tmp_path) == Path("/x/state/fx-agents")
    assert kit.user_state({}, tmp_path) == tmp_path / ".local" / "state" / "fx-agents"


def test_the_shipped_script_declares_what_the_installer_needs(kit: ModuleType) -> None:
    upgrade = kit.Upgrade.from_script(SCRIPT)
    assert (upgrade.name, upgrade.program) == ("agents-dir", "fx-microharness")


def test_runs_in_isolated_mode_and_says_what_it_would_do(tmp_path: Path) -> None:
    make_store(tmp_path / "ms")

    done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--dry-run", "--microspace", str(tmp_path / "ms"), "--state", str(tmp_path / "state")],
                          capture_output=True, text=True, check=False, cwd=tmp_path)

    assert done.returncode == 0 and "would upgrade" in done.stdout, done.stderr
    assert (tmp_path / "ms" / ".microspace" / "convos").is_dir()


def test_run_as_a_script_exits_with_its_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--dry-run", "--state", str(tmp_path / "state")])

    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name="__main__")

    assert raised.value.code == 0
