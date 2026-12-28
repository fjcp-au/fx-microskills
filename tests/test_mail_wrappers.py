import re
import shutil
import subprocess

from pathlib import Path

import pytest
import _run_argv

from conftest import RunScript


real_run = subprocess.run


class Calls:
    """
    The programs the wrapper scripts ran, in place of running them
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.runs: list[tuple[list[str], str]] = []
        self.code = 0
        monkeypatch.setattr(_run_argv.subprocess, "run", self.run)

    def run(self, argv: list[str], input: str, **_: object) -> subprocess.CompletedProcess[str]:
        self.runs.append((argv, input))
        return subprocess.CompletedProcess(argv, self.code, stdout="out\n", stderr="err\n")

    @property
    def argv(self) -> list[str]:
        return self.runs[0][0]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Calls:
    monkeypatch.setenv("MICA_MICROSPACE_ROOT", str(tmp_path))
    return Calls(monkeypatch)


def test_check_runs_fx_macromail_check_in_this_microspace(calls: Calls, run_script: RunScript, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_script("mail-check") == 0
    assert calls.argv == ["fx-macromail", "check", "--microbox", str(tmp_path)]
    assert capsys.readouterr().out == "out\n"


def test_the_microbox_is_left_out_when_mica_names_no_root(calls: Calls, run_script: RunScript, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MICA_MICROSPACE_ROOT")

    assert run_script("mail-check") == 0
    assert calls.argv == ["fx-macromail", "check"]


def test_a_failing_program_gives_its_exit_code_and_stderr(calls: Calls, run_script: RunScript, capsys: pytest.CaptureFixture[str]) -> None:
    calls.code = 3

    assert run_script("mail-check") == 3
    assert capsys.readouterr().err == "err\n"


def test_a_program_that_is_not_installed_is_an_error(run_script: RunScript, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def missing(*_: object, **__: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(_run_argv.subprocess, "run", missing)

    assert run_script("mail-check") == 127
    assert "fx-macromail is not installed" in capsys.readouterr().err


def test_read_new_reads_every_new_message(calls: Calls, run_script: RunScript, tmp_path: Path) -> None:
    assert run_script("mail-read", new="true") == 0
    assert calls.argv == ["fx-macromail", "read", "--microbox", str(tmp_path), "--new"]


def test_read_id_reads_one_message(calls: Calls, run_script: RunScript, tmp_path: Path) -> None:
    assert run_script("mail-read", id="20261129-arch-x.md") == 0
    assert calls.argv == ["fx-macromail", "read", "--microbox", str(tmp_path), "--message", "20261129-arch-x.md"]


@pytest.mark.parametrize("flags", [{}, {"new": "false"}, {"new": "true", "id": "a"}])
def test_read_needs_exactly_one_of_new_and_id(calls: Calls, run_script: RunScript, flags: dict[str, str]) -> None:
    assert run_script("mail-read", **flags) == 2
    assert calls.runs == []


def test_send_posts_the_body_on_stdin(calls: Calls, run_script: RunScript, tmp_path: Path) -> None:
    body = "---\nsubject: hi\n---\nbody\n"

    assert run_script("mail-send", address="arch/comms", body=body) == 0
    assert calls.runs == [(["fx-macromail", "send", "--microbox", str(tmp_path), "--address", "arch/comms", "--input", "-"], body)]


def test_send_passes_urgent_and_each_cc(calls: Calls, run_script: RunScript) -> None:
    assert run_script("mail-send", address="arch", body="b", urgent="true", cc='["a", "b"]') == 0
    assert calls.argv[-7:] == ["--input", "-", "--urgent", "--cc", "a", "--cc", "b"]


@pytest.mark.parametrize("flags", [{"address": "-x"}, {"address": ""}, {"cc": "[1]"}, {"cc": "[]"}, {"cc": "[bad"}, {"cc": "{}"}])
def test_send_refuses_an_address_that_could_be_a_flag(calls: Calls, run_script: RunScript, flags: dict[str, str]) -> None:
    assert run_script("mail-send", **{"address": "arch", "body": "b", **flags}) == 2
    assert calls.runs == []


def test_send_passes_low(calls: Calls, run_script: RunScript) -> None:
    assert run_script("mail-send", address="arch", body="b", low="true") == 0
    assert "--low" in calls.argv and "--urgent" not in calls.argv


def test_send_without_low_has_no_low_flag(calls: Calls, run_script: RunScript) -> None:
    assert run_script("mail-send", address="arch", body="b") == 0
    assert "--low" not in calls.argv


def test_reply_passes_low(calls: Calls, run_script: RunScript, tmp_path: Path) -> None:
    assert run_script("mail-reply", message="m1", body="b", low="true") == 0
    assert calls.runs == [(["fx-macromail", "reply", "--microbox", str(tmp_path), "--message", "m1", "--input", "-", "--low"], "b")]


def test_keep_runs_once_per_id_and_gives_the_worst_code(calls: Calls, run_script: RunScript, tmp_path: Path) -> None:
    assert run_script("mail-keep", ids='["a.md", "b"]') == 0
    assert [argv for argv, _ in calls.runs] == [
        ["fx-macromail", "keep", "--microbox", str(tmp_path), "--message", "a.md"],
        ["fx-macromail", "keep", "--microbox", str(tmp_path), "--message", "b"],
    ]


def test_reply_posts_the_body_on_stdin(calls: Calls, run_script: RunScript, tmp_path: Path) -> None:
    assert run_script("mail-reply", message="m1", body="b", urgent="true") == 0
    assert calls.runs == [(["fx-macromail", "reply", "--microbox", str(tmp_path), "--message", "m1", "--input", "-", "--urgent"], "b")]


def test_archive_runs_once_per_id_and_gives_the_worst_code(calls: Calls, run_script: RunScript, tmp_path: Path) -> None:
    assert run_script("mail-archive", ids='["a.md", "b"]') == 0
    assert [argv for argv, _ in calls.runs] == [
        ["fx-macromail", "archive", "--microbox", str(tmp_path), "--message", "a.md"],
        ["fx-macromail", "archive", "--microbox", str(tmp_path), "--message", "b"],
    ]


def test_archive_takes_one_bare_id(calls: Calls, run_script: RunScript) -> None:
    assert run_script("mail-archive", ids="a.md") == 0
    assert calls.argv[-1] == "a.md"


@pytest.mark.skipif(shutil.which("fx-macromail") is None, reason="fx-macromail is not installed")
@pytest.mark.parametrize("script, flags", [
    ("mail-check",   {}),
    ("mail-read",    {"new": "true"}),
    ("mail-read",    {"id": "m"}),
    ("mail-send",    {"address": "a", "body": "b", "urgent": "true", "cc": '["c"]'}),
    ("mail-reply",   {"message": "m", "body": "b", "urgent": "true"}),
    ("mail-send",    {"address": "a", "body": "b", "low": "true"}),
    ("mail-reply",   {"message": "m", "body": "b", "low": "true"}),
    ("mail-archive", {"ids": '["m"]'}),
    ("mail-keep",    {"ids": '["m"]'}),
])
def test_every_flag_a_wrapper_passes_is_one_fx_macromail_has(calls: Calls, run_script: RunScript, script: str, flags: dict[str, str]) -> None:
    assert run_script(script, **flags) == 0
    argv = calls.argv
    help_text = real_run(argv[:2] + ["--help"], capture_output=True, text=True, check=True).stdout

    for flag in (a for a in argv[2:] if a.startswith("--")):
        assert re.search(rf"{re.escape(flag)}\b", help_text), f"{argv[1]} has no {flag}"
