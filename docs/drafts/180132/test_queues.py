"""
Tests for queues.py.
"""

import dataclasses
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime    import datetime, timedelta
from html        import escape
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).parent.parent.parent / "local-reported-scripts"))

import _backlog as backlog  # noqa: E402
import _queue_check as queue_check  # noqa: E402
import _queues as queues  # noqa: E402


def write_item(folder: Path, stamp: str, title: str, tags: str, status: str = "todo", priority: str = "high", plan: tuple[str, ...] = ()) -> None:
    body = f"---\ncreated: x\nstatus: {status}\npriority: {priority}\ntags: [{tags}]\n---\n\n# {title}\n"
    if plan:
        body += "\n\n## Plan\n\n" + "\n".join(f"- {line}" for line in plan) + "\n"
    (folder / f"{stamp}-slug.md").write_text(body, encoding="utf-8")


@pytest.fixture(autouse=True)
def no_real_mail(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """
    Stands in for `fx-macromail` in subprocess.run, so no test posts to the real outbox (160946: stray notices for items 000002 and 000003 reached macs and miha); a test with its own fake script keeps it.
    """
    sent: list[list[str]] = []
    real                  = subprocess.run
    if "fake_fx_macromail" in request.fixturenames:
        return sent

    def run(args: list[str], *rest: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        if not args or Path(str(args[0])).name != "fx-macromail":
            return real(args, *rest, **kwargs)  # type: ignore[call-overload, no-any-return]
        sent.append(list(args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    return sent


@pytest.fixture(autouse=True)
def mail_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queues, "MAIL_FAILURES", str(tmp_path / "mail-failures.log"))


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> queues.Paths:
    monkeypatch.setattr(queues, "INSTALLED", tmp_path / "no-installed-copy")
    monkeypatch.setattr(queues, "RENDER_PNG", False)
    monkeypatch.setattr(queues, "REPOS", tmp_path)  # the sweep reads git there, never the real repos
    monkeypatch.setattr(queues.build_state, "read_heat", lambda: None)  # notifyutil can take its whole timeout in the sandbox
    folder = tmp_path / "product-backlog"
    folder.mkdir()
    write_item(folder, "20261203000001", "Alpha", "bug, arch, code-doing", priority="top")
    write_item(folder, "20261203000002", "Beta", "enh, macs, code-todo", priority="high")
    write_item(folder, "20261203000003", "Gamma", "imp, miha, code-todo", priority="immediate")
    write_item(folder, "20261203000004", "Delta", "imp, test-todo, pause", priority="low")
    write_item(folder, "20261203000005", "Eps", "job, code-doing, needs-human", priority="low")
    write_item(folder, "20261203000006", "Zeta", "job, analyse-todo", priority="none")
    write_item(folder, "20261203000007", "Closed", "job, install-doing", status="done")
    write_item(folder, "20261203000008", "Plain", "job", priority="medium")
    (folder / "_index.md").write_text("# index\n", encoding="utf-8")
    return queues.Paths(folder, tmp_path / "queues.toml", tmp_path / "out", tmp_path / "builds.json", tmp_path / "build-queue.toml")


@pytest.fixture
def fake(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    tools = tmp_path_factory.mktemp("bin")
    log   = tools / "log"
    exe   = tools / "pbl-tools"
    exe.write_text(
        '#!/bin/sh\necho "$@" >> "' + str(log) + '"\n'
        'if [ "$1" = new ]; then\n'
        '  while [ $# -gt 0 ]; do [ "$1" = --backlog ] && dir="$2"; shift; done\n'
        '  n=$(ls "$dir" | wc -l)\n'
        '  f="$dir/20261203$(printf %06d $((900 + n)))-child.md"\n'
        '  printf -- "---\\nstatus: todo\\n---\\n\\n# child\\n" > "$f"\n'
        '  echo "$f"\nfi\n',
        encoding="utf-8",
    )
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.setenv("MICA_AGENT", "tester")
    return log


def calls(log: Path) -> list[str]:
    return [line.split("--id ")[1] for line in log.read_text(encoding="utf-8").splitlines() if "--id " in line] if log.exists() else []


def load(paths: queues.Paths) -> queues.Queues:
    return queues.Queues.from_paths(paths)


def run(paths: queues.Paths, *args: str) -> int:
    return queues.main(["--backlog", str(paths.backlog), "--controls", str(paths.controls), "--out", str(paths.out), "--builds", str(paths.builds), "--build-controls", str(paths.build_controls), *args])


def test_priorities_rank_immediate_first() -> None:
    assert queues.rank("immediate") < queues.rank("top") < queues.rank("none") < queues.rank("odd")


@pytest.mark.parametrize("value, expected", [(None, None), ("none", None), (0, 0), (3, 3), ("2", 2)])
def test_parse_limit(value: object, expected: int | None) -> None:
    assert queues.parse_limit(value) == expected


@pytest.mark.parametrize("value", ["many", -1, 1.5])
def test_parse_limit_refuses(value: object) -> None:
    with pytest.raises(queues.QueueError):
        queues.parse_limit(value)


def test_parse_target() -> None:
    assert queues.parse_target("code") == ("code", "todo")
    assert queues.parse_target("review-code-doing") == ("review-code", "doing")
    assert queues.parse_target("review-code") == ("review-code", "todo")
    with pytest.raises(queues.QueueError, match="unknown stage nope"):
        queues.parse_target("nope")


def test_stage_of_takes_the_first_queue_tag() -> None:
    assert queues.stage_of(["bug", "design-done", "review-design-doing"]) == ("design", "done")
    assert queues.stage_of(["bug", "review-design-doing"]) == ("review-design", "doing")
    assert queues.stage_of(["bug"]) is None


def test_control_admits_by_priority() -> None:
    gate = queues.Control("immediate")
    assert [gate.admits(p) for p in ("immediate", "top", "none")] == [True, False, False]
    high = queues.Control("high")
    assert [high.admits(p) for p in ("top", "high", "medium")] == [True, True, False]
    assert queues.Control().admits("none")


def test_closed_admits_no_priority() -> None:
    gate = queues.Control("ubermax")
    assert not gate.admits("immediate") and gate.describe() == "no limit · closed"
    assert queues.Controls.from_path(Path("/nonexistent")).changed("install", "closed", None).queues["install"].open_for == "ubermax"


def test_control_describes() -> None:
    assert queues.Control().describe() == "no limit · fully open"
    assert queues.Control("high", 2).describe() == "limit 2 · open for high and above"
    assert queues.Control("immediate").describe() == "no limit · open for immediate only"


def test_controls_default_and_round_trip(tmp_path: Path) -> None:
    missing = queues.Controls.from_path(tmp_path / "none.toml")
    assert set(missing.queues) == set(queues.QUEUES) and missing.queues["code"] == queues.Control()
    changed = missing.changed("code", "high", None)
    target  = tmp_path / "queues.toml"
    changed.to_path(target)
    again   = queues.Controls.from_path(target)
    assert again.queues["code"] == queues.Control("high", None) and "[heavy]" not in target.read_text(encoding="utf-8")


def test_controls_keep_unknown_keys_such_as_enforce(tmp_path: Path) -> None:
    target = tmp_path / "queues.toml"
    target.write_text('[code]\nopen-for = "none"\nlimit = 2\nenforce = false\nnote = "x"\n', encoding="utf-8")
    queues.Controls.from_path(target).changed("code", "low", None).to_path(target)
    text = target.read_text(encoding="utf-8")
    assert "enforce = false" in text and 'note = "x"' in text and 'open-for = "low"' in text
    assert queues.toml_value(True) == "true" and queues.toml_value(3) == "3"


def test_stage_controls_live_in_arch_and_build_controls_are_read_only(paths: queues.Paths, tmp_path: Path) -> None:
    defaults = queues.Paths.default()
    assert defaults.controls.parent == defaults.out and defaults.build_controls == defaults.builds.parent / "build-queue.toml"
    paths.build_controls.write_text('limit = 3\nenforce = true\n', encoding="utf-8")
    assert load(paths).build_state().controls == queues.build_state.BuildControls(3, None, True)
    with pytest.raises(queues.QueueError, match="queue-controls"):
        load(paths).set_control("heavy", limit="3")


def test_controls_refuse_a_bad_entrance() -> None:
    with pytest.raises(queues.QueueError, match="a queue.s threshold is ubermax"):
        queues.Controls.from_path(Path("/nonexistent")).changed("code", "sometimes", None)


def test_move_json_round_trip_and_back() -> None:
    move = queues.Move("t", "1", "test-doing", "code-todo", "me")
    assert queues.Move.from_json(move.to_json()) == move and move.is_back
    assert not queues.Move("t", "1", "", "code-todo", "me").is_back
    assert not queues.Move("t", "1", "code-doing", "test-todo", "me").is_back


def test_show_lists_each_queue(paths: queues.Paths) -> None:
    out = load(paths).show("code")
    assert out.splitlines()[0] == "code · 2 todo, 1 doing / no limit · fully open"
    assert "doing 000001 top       Alpha" in out and "todo  000003 immediate Gamma" in out
    assert "(waiting on the user)" in out and out.index("000003") < out.index("000002")


def test_show_all_lists_stages_and_build(paths: queues.Paths) -> None:
    out = load(paths).show(None)
    assert "analyse · 1 todo, 0 doing /" in out and "install · 0 todo, 0 doing /" in out and "(empty)" in out and out.endswith("heavy · limit 2, not enforced, entrance open")
    assert "\nbuild · 0 todo, 0 doing /" in out and load(paths).show("build").startswith("build · 0 todo, 0 doing /")
    assert load(paths).show("heavy") == "heavy · limit 2, not enforced, entrance open"
    paths.builds.write_text(json.dumps([{"item": "000001", "state": "held"}]), encoding="utf-8")
    assert load(paths).show("heavy").splitlines()[1] == "  claim 000001 held"


def test_next_respects_entrance_limit_and_held(paths: queues.Paths) -> None:
    run(paths, "entrance", "code", "immediate")
    assert load(paths).next("code") == "000003 immediate Gamma"
    run(paths, "entrance", "code", "none")
    run(paths, "limit", "code", "2")
    assert load(paths).next("code") == "000003 immediate Gamma"
    run(paths, "limit", "code", "0")
    assert load(paths).next("code") == "nothing may start in code"
    run(paths, "limit", "code", "none")
    assert [line.split()[0] for line in load(paths).next("code").splitlines()] == ["000003", "000002"]


def png_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    tools = tmp_path / "png-bin"
    tools.mkdir(exist_ok=True)
    exe = tools / "image-tools"
    exe.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setattr(queues, "RENDER_PNG", True)


def test_drawing_renders_each_chart_as_a_png_beside_its_svg(paths: queues.Paths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    png_tool(tmp_path, monkeypatch, 'echo png > "$5"\n')
    load(paths).draw(None)
    assert (paths.out / "backlog-queues.png").read_text(encoding="utf-8") == "png\n" and (paths.out / "build-queue.png").exists()
    assert (paths.out / "backlog-queues.svg").exists() and not list(paths.out.glob(".*.tmp.png"))


def test_two_programs_writing_one_file_at_once_do_not_take_each_others_temp_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 2026-12-11 20:01-20:17: the minute sweep and another draw both used .check.txt.tmp; one moved it away and the other failed
    target, real = tmp_path / "check.txt", Path.replace
    def other_program_finishes_first(self: Path, to: Path) -> Path:
        monkeypatch.setattr(Path, "replace", real)
        with monkeypatch.context() as other:
            other.setattr(os, "getpid", lambda: 999999)
            queues.write_atomically(target, "other\n")
        return real(self, to)
    monkeypatch.setattr(Path, "replace", other_program_finishes_first)
    queues.write_atomically(target, "mine\n")
    assert target.read_text(encoding="utf-8") == "mine\n" and not list(tmp_path.glob(".*.tmp"))


def test_two_programs_rendering_one_png_at_once_use_their_own_temp_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    png_tool(tmp_path, monkeypatch, f'echo png > "$5"\necho "$5" >> "{tmp_path / "outputs"}"\n')
    svg = tmp_path / "chart.svg"
    svg.write_text("<svg/>", encoding="utf-8")
    for pid in (111, 222):
        monkeypatch.setattr(os, "getpid", lambda pid=pid: pid)
        queues.render_png(svg)
    outputs = (tmp_path / "outputs").read_text(encoding="utf-8").split()
    assert len(set(outputs)) == 2 and (tmp_path / "chart.png").exists() and not list(tmp_path.glob(".*.tmp.png"))


def test_a_missing_or_failing_image_tools_leaves_the_svgs_drawn(paths: queues.Paths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queues, "RENDER_PNG", True)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    load(paths).draw(None)
    assert (paths.out / "backlog-queues.svg").exists() and not list(paths.out.glob("*.png"))
    png_tool(tmp_path, monkeypatch, 'echo half > "$5"\nexit 1\n')
    load(paths).draw(None)
    assert (paths.out / "backlog-queues.svg").exists() and not list(paths.out.glob("*.png")) and not list(paths.out.glob(".*.tmp.png"))


def test_a_failed_or_slow_render_removes_the_old_png(paths: queues.Paths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    png_tool(tmp_path, monkeypatch, 'echo png > "$5"\n')
    load(paths).draw(None)
    assert (paths.out / "backlog-queues.png").exists()
    png_tool(tmp_path, monkeypatch, "exit 1\n")
    load(paths).draw(None)
    assert not (paths.out / "backlog-queues.png").exists()
    png_tool(tmp_path, monkeypatch, 'echo png > "$5"\n')
    load(paths).draw(None)
    monkeypatch.setattr(queues, "PNG_TIMEOUT", 0.2)
    png_tool(tmp_path, monkeypatch, "exec sleep 5\n")
    load(paths).draw(None)
    assert not (paths.out / "backlog-queues.png").exists()


def test_move_rewrites_the_tags_and_logs_but_never_draws(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).move("000002", "review-code") == "000002: code-todo → review-code-todo"
    assert calls(fake) == ["20261203000002 --set enh macs review-code-todo"]
    [move] = queues.Moves(paths.moves).read()
    assert (move.item, move.source, move.target, move.who) == ("20261203000002", "code-todo", "review-code-todo", "tester")
    assert not (paths.out / "backlog-board.html").exists() and not (paths.out / "backlog-queues.svg").exists()


def test_no_command_but_board_and_watch_draws_the_chart(paths: queues.Paths, fake: Path) -> None:
    queues_ = load(paths)
    queues_.move("000002", "review-code")
    queues_.set_control("code", entrance="high")
    queues_.set_control("code", limit="1")
    queues_.needs_human("000002", clear=False)
    queues_.size("000002", "small")
    queues_.size("000002", "full", "why")
    assert not (paths.out / "backlog-queues.svg").exists() and not (paths.out / "backlog-board.html").exists()
    queues_.draw(None)
    svg = (paths.out / "backlog-queues.svg").read_text(encoding="utf-8")
    assert ">build<" in svg


def test_the_chart_file_says_which_code_drew_it() -> None:
    comment = queues.writer_comment()
    assert re.fullmatch(r"<!-- drawn by _queues\.py [0-9a-f]{12} -->\n", comment)
    assert hashlib.sha256(Path(queues.__file__).read_bytes()).hexdigest()[:12] in comment


def test_a_drawn_chart_starts_with_the_writer_comment(paths: queues.Paths) -> None:
    load(paths).draw(None)
    assert (paths.out / "backlog-queues.svg").read_text(encoding="utf-8").startswith(queues.writer_comment() + "<svg")


def test_review_test_sits_between_test_and_publish_open_for_every_priority(paths: queues.Paths) -> None:
    assert queues.STAGES[queues.STAGES.index("test") + 1] == "review-test" and queues.STAGES[queues.STAGES.index("review-test") + 1] == "publish"
    assert load(paths).controls.queues["review-test"].open_for == "none"
    write_item(paths.backlog, "20261203000020", "Reviewing", "imp, miha, review-test-doing")
    assert queues.stage_of(["review-test-doing"]) == ("review-test", "doing")
    chart = queues.Chart.from_queues(load(paths), "now")
    assert "review-test" in [column.name for column in chart.columns] and "review-test doing: " in chart.to_svg()
    assert '<section class="stage review"><h2>review test</h2>' in queues.Board.from_queues(load(paths), "now").to_html()


def test_move_an_item_with_no_stage_and_unchanged(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).move("000008", "analyse") == "000008: no stage → analyse-todo"
    assert load(paths).move("000002", "code-todo") == "000002: already code-todo"
    assert calls(fake) == ["20261203000008 --set job analyse-todo"]


def test_a_heatless_redraw_still_reads_the_heat(paths: queues.Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queues.build_state, "read_heat", lambda: 2)
    paths.build_controls.write_text("limit = 2\nenforce = true\n", encoding="utf-8")
    queues.Queues.from_paths(paths).redraw()
    assert "heat is heavy" in (paths.out / queues.BUILD_CHART_FILE).read_text(encoding="utf-8")
    queues.Queues.from_paths(paths).redraw(None)
    assert "heat is heavy" not in (paths.out / queues.BUILD_CHART_FILE).read_text(encoding="utf-8")


def test_a_redraw_parses_the_moves_log_once(paths: queues.Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [queues.Move("2026-12-06T10:00:00+08:00", f"20261203{n:06d}", "code-todo", "design-todo", "x").to_json() for n in range(1, 9)]
    paths.out.mkdir(parents=True, exist_ok=True)
    paths.moves.write_text("\n".join(lines) + "\n", encoding="utf-8")
    parsed: list[str] = []
    real = queues.Move.from_json.__func__
    monkeypatch.setattr(queues.Move, "from_json", classmethod(lambda cls, line: parsed.append(line) or real(cls, line)))
    load(paths).redraw()
    assert len(parsed) == len(lines)


def parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    parsed: list[str] = []
    real = queues.backlog.Item.from_path.__func__
    monkeypatch.setattr(queues.backlog.Item, "from_path", classmethod(lambda cls, path: parsed.append(path.name[8:14]) or real(cls, path)))
    return parsed


def test_a_reload_reparses_only_the_items_that_changed(paths: queues.Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    loaded = load(paths)
    parsed = parses(monkeypatch)
    write_item(paths.backlog, "20261203000002", "Beta again", "enh, macs, code-doing")
    (paths.backlog / "20261203000008-slug.md").unlink()
    write_item(paths.backlog, "20261203000030", "New", "job, code-todo")
    again = loaded.reloaded()
    assert sorted(parsed) == ["000002", "000030"]
    assert [item.title for item in again.items if item.id in ("000002", "000008", "000030")] == ["Beta again", "New"]


def test_move_does_not_parse_the_backlog_again_and_does_not_draw(paths: queues.Paths, fake: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    loaded = load(paths)
    parsed = parses(monkeypatch)
    loaded.move("000002", "review-code")
    assert parsed == [] and not (paths.out / "backlog-board.html").exists()


def log_moves(paths: queues.Paths, *rows: tuple[str, str, str, str]) -> queues.Moves:
    moves = queues.Moves(paths.moves)
    for time_, item, source, target in rows:
        moves.append(queues.Move(f"2026-12-07T{time_}+08:00", item, source, target, "x"))
    return moves


def test_waits_run_from_a_stage_todo_to_its_doing(paths: queues.Paths) -> None:
    moves = log_moves(
        paths,
        ("10:00:00", "a", "build-todo", "build-doing"),
        ("10:00:00", "a", "code-done", "test-todo"),
        ("10:10:00", "a", "test-todo", "test-doing"),
        ("10:00:00", "b", "code-done", "test-todo"),
        ("10:30:00", "b", "test-todo", "test-doing"),
        ("10:40:00", "b", "test-doing", "test-todo"),
        ("10:50:00", "b", "test-todo", "test-doing"),
    )
    assert moves.waits() == {"test": [600.0, 1800.0, 600.0]}


def test_a_wait_counts_only_a_move_out_of_that_stages_todo(paths: queues.Paths) -> None:
    moves = log_moves(
        paths,
        ("10:00:00", "a", "code-done", "test-todo"),
        ("10:05:00", "a", "test-todo", "code-todo"),
        ("11:00:00", "a", "code-done", "test-doing"),
    )
    assert moves.waits() == {}


def test_waits_keep_only_those_that_ended_inside_the_period(paths: queues.Paths) -> None:
    moves = log_moves(paths, ("09:00:00", "a", "x", "test-todo"), ("09:10:00", "a", "test-todo", "test-doing"), ("11:00:00", "b", "x", "test-todo"), ("11:30:00", "b", "test-todo", "test-doing"))
    since = queues.datetime.fromisoformat("2026-12-07T10:00:00+08:00")
    assert moves.waits(since) == {"test": [1800.0]}
    assert moves.waits(until=since) == {"test": [600.0]}


def test_the_waits_report_gives_median_and_p90_by_stage(paths: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    log_moves(paths, *[row for n, minutes in enumerate((10, 20, 30, 40)) for row in (("10:00:00", f"i{n}", "x", "test-todo"), (f"10:{minutes}:00", f"i{n}", "test-todo", "test-doing"))])
    assert run(paths, "waits") == 0
    assert capsys.readouterr().out.splitlines()[1].split() == ["test", "4", "25.0", "m", "40.0", "m"]


def test_the_waits_report_says_so_when_there_are_none(paths: queues.Paths) -> None:
    assert queues.Moves(paths.moves).report_waits() == "no waits in that period"


def test_the_moves_log_is_read_again_after_it_changes(paths: queues.Paths) -> None:
    moves = queues.Moves(paths.moves)
    assert moves.read() == []
    move = queues.Move("2026-12-06T10:00:00+08:00", "20261203000001", "code-todo", "design-todo", "x")
    moves.append(move)
    assert moves.read() == [move] and moves.backs("20261203000001") == [move]
    moves.append(move)
    assert len(moves.read()) == 2 and len(moves.backs("20261203000001")) == 2


def test_move_to_design_todo_warns_of_a_passed_design(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261206000020", "Designed", "enh, macs, code-todo", plan=("design [d](../2026-12-06-d-design.md)", "review: passed"))
    write_item(paths.backlog, "20261206000021", "Undesigned", "enh, macs, code-todo", plan=("design [e](../2026-12-06-e-design.md)", "review: fixes asked"))
    warned = load(paths).move("000020", "design")
    assert warned.splitlines() == ["000020: code-todo → design-todo", "warning: 000020's Plan names a design that passed review (2026-12-06-d-design.md); it may belong at review-design-done"]
    assert load(paths).move("000021", "design") == "000021: code-todo → design-todo"
    assert "warning" not in load(paths).move("000020", "code")


def test_move_may_skip_and_go_back(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).move("000006", "test") == "000006: analyse-todo → test-todo"
    assert load(paths).move("000006", "code-todo") == "000006: analyse-todo → code-todo"
    assert calls(fake)[-1] == "20261203000006 --set job code-todo"


def test_move_to_doing_refused_past_a_closed_entrance(paths: queues.Paths, fake: Path) -> None:
    run(paths, "entrance", "code", "top")
    with pytest.raises(queues.QueueError, match="queue is open for top and above, so 000002 .high. waits in todo"):
        load(paths).move("000002", "code-doing")
    assert load(paths).move("000003", "code-doing") == "000003: code-todo → code-doing"


def test_move_to_doing_refused_at_the_limit(paths: queues.Paths, fake: Path) -> None:
    run(paths, "limit", "code", "1")
    with pytest.raises(queues.QueueError, match="code has 1 doing, at its limit 1"):
        load(paths).move("000002", "code-doing")
    run(paths, "limit", "code", "2")
    assert load(paths).move("000002", "code-doing") == "000002: code-todo → code-doing"


def test_an_item_that_was_let_in_once_starts_past_the_entrance(paths: queues.Paths, fake: Path) -> None:
    queues.Moves(paths.moves).append(queues.Move("t", "20261203000002", "", "code-doing", "x"))
    run(paths, "entrance", "code", "closed")
    assert load(paths).move("000002", "code-doing") == "000002: code-todo → code-doing"


def test_an_item_put_back_from_doing_to_todo_in_one_queue_waits_below_the_gate_again(paths: queues.Paths, fake: Path) -> None:
    moves = queues.Moves(paths.moves)
    moves.append(queues.Move("t", "20261203000002", "", "code-doing", "x"))
    moves.append(queues.Move("t", "20261203000002", "code-doing", "code-todo", "x"))
    run(paths, "entrance", "code", "closed")
    item = next(item for item in load(paths).items if item.id == "000002")
    assert "waits in todo" in load(paths).may_start(item, "code")
    assert load(paths).split_at_gate("code", [item]) == ([], [item])
    moves.append(queues.Move("t", "20261203000002", "code-todo", "code-doing", "x"))
    assert load(paths).may_start(item, "code") == ""


def test_an_item_bounced_back_from_review_code_resumes_past_the_gate(paths: queues.Paths, fake: Path) -> None:
    moves = queues.Moves(paths.moves)
    moves.append(queues.Move("t", "20261203000002", "", "code-doing", "x"))
    moves.append(queues.Move("t", "20261203000002", "code-doing", "review-code-todo", "x"))
    moves.append(queues.Move("t", "20261203000002", "review-code-doing", "code-todo", "x"))
    run(paths, "entrance", "code", "closed")
    item = next(item for item in load(paths).items if item.id == "000002")
    assert load(paths).split_at_gate("code", [item]) == ([item], [])


def test_a_resumed_item_is_marked_in_the_snapshot_and_drawn_solid(paths: queues.Paths, fake: Path) -> None:
    moves = queues.Moves(paths.moves)
    moves.append(queues.Move("2026-12-07T10:00:00+08:00", "20261203000002", "", "code-doing", "x"))
    moves.append(queues.Move("2026-12-07T10:01:00+08:00", "20261203000002", "code-doing", "review-code-todo", "x"))
    moves.append(queues.Move("2026-12-07T10:02:00+08:00", "20261203000002", "review-code-doing", "code-todo", "x"))
    run(paths, "entrance", "code", "closed")
    snap  = queues.Snapshot.from_queues(load(paths), "now")
    assert snap.items["20261203000002"].reasons == (queues.RESUMED,)
    code  = queues.Chart.from_snapshot(snap).columns[next(index for index, stage in enumerate(snap.stages) if stage.name == "code")]
    assert code.resumed == Counter(high=1) and code.counts[0] == Counter(high=1)
    svg = queues.Chart("now", (code,)).to_svg()
    assert svg.count("resumed past the gate") == 1 and 'fill="#ffd60a"><title>code todo: high 1 resumed' in svg and svg.count('rx="1.5" fill="none" stroke=') == 1


def test_only_an_item_blocked_below_the_gate_is_drawn_as_an_outline() -> None:
    plain  = queues.Column("code", (Counter(medium=1), Counter(), Counter()), "immediate")
    marked = queues.Column("code", (Counter(medium=1), Counter(), Counter()), "immediate", Counter(low=2), resumed=Counter(medium=1))
    assert 'rx="1.5" fill="none" stroke=' not in queues.Chart("now", (plain,)).to_svg()
    drawn = queues.Chart("now", (marked,)).to_svg()
    assert drawn.count('rx="1.5" fill="none" stroke=') == 1 and f'stroke="{queues.PRIORITY_COLORS["low"]}"' in drawn
    assert "code todo: low 2 below the gate: blocked until the gate opens (column total 3)" in drawn
    assert "code todo: medium 1 resumed past the gate: it entered doing before (column total 3)" in drawn


def test_the_count_of_an_outlined_slice_above_the_cut_is_drawn_in_white_whatever_its_priority() -> None:
    column = queues.Column("code", (Counter(top=2, none=98), Counter(), Counter()), None, Counter(medium=98))
    svg    = queues.Chart("now", (column,)).to_svg()
    counts = re.findall(r'class="count" fill="(#[0-9a-f]+)"[^>]*>([^<]+)<', svg)
    assert ("#f2f2f7", "98") in counts and queues.PRIORITY_COLORS["medium"] not in [colour for colour, _ in counts] and 'rx="1.5" fill="none" stroke=' in svg


def test_a_count_of_three_digits_on_an_outlined_slice_is_squeezed_inside_the_outline() -> None:
    column = queues.Column("code", (Counter(top=2), Counter(), Counter()), None, Counter(low=160))
    chart  = queues.Chart("now", (column,))
    fitted = re.findall(r'class="count" fill="#f2f2f7" textLength="([\d.]+)" lengthAdjust="spacingAndGlyphs">(\d+)<', chart.to_svg())
    assert [number for _, number in fitted] == ["160"] and float(fitted[0][0]) <= chart.WIDTH - 1.5
    narrow = queues.Chart("now", (queues.Column("code", (Counter(top=2), Counter(), Counter()), None, Counter(low=99)),)).to_svg()
    wide   = queues.Chart("now", (queues.Column("code", (Counter(high=150, top=3), Counter(), Counter()), None),)).to_svg()
    assert 'class="count"' in narrow and "textLength" not in narrow and 'class="count"' in wide and "textLength" not in wide


def test_move_refusals(paths: queues.Paths) -> None:
    with pytest.raises(queues.QueueError, match="no item 999999"):
        load(paths).move("999999", "code")
    with pytest.raises(queues.QueueError, match="unknown stage"):
        load(paths).move("000002", "release")
    write_item(paths.backlog, "20261104000001", "Twin", "imp")
    with pytest.raises(queues.QueueError, match="matches more than one item"):
        load(paths).move("000001", "code")


def test_entrance_and_limit_write_the_controls_file(paths: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(paths, "entrance", "code", "top") == 0
    assert run(paths, "limit", "code", "2") == 0
    assert capsys.readouterr().out.splitlines() == ["code · no limit · open for top and above", "code · limit 2 · open for top and above"]
    assert 'open-for = "top"' in paths.controls.read_text(encoding="utf-8")


def test_main_reports_errors(paths: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(paths, "move", "999999", "code") == 1
    assert run(paths, "limit", "code", "lots") == 1
    assert "queues.py: no item 999999" in capsys.readouterr().err


def test_main_show_next_and_board(paths: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(paths, "show", "test") == 0 and run(paths, "next", "code") == 0 and run(paths, "board") == 0
    out = capsys.readouterr().out
    assert "test · 1 todo, 0 doing /" in out and "000003 immediate Gamma" in out and "wrote" in out


def board_for(paths: queues.Paths) -> str:
    queues.Moves(paths.moves).append(queues.Move("2026-12-07T10:00:00+08:00", "20261203000002", "test-doing", "code-todo", "x"))
    paths.builds.write_text(json.dumps({"claims": [{"item": "000001", "state": "held"}, {"item": "000002", "state": "waiting"}]}), encoding="utf-8")
    return queues.Board.from_queues(load(paths), "now").to_html()


def test_board_has_cards_marks_and_columns(paths: queues.Paths) -> None:
    page = board_for(paths)
    assert "<h1>Backlog board</h1>" in page and "as of now" in page and "<h2>code</h2>" in page
    assert re.search(r'<a class="chip waiting" style="--repo:#[0-9a-f]+" href="#i20261203000005" title="Eps">000005</a>', page) and '<a class="chip held" style="--repo:' in page
    assert "Waiting on the user <span" in page and "done <span>" in page and "<h3>code doing</h3>" in page
    assert '<small class="back">↩</small>' in page and "back from test · round 2" in page and "build waiting" in page and '<small class="mark">⚙</small>' in page
    assert '<span class="repo" style="color:' in page and ">macs</span>" in page and "<h2>closed · last day</h2>" in page and 'id="i20261203000007"' in page
    assert page.index(">000003<") < page.index(">000002<")


def test_board_has_one_panel_per_item_and_titles_only_there(paths: queues.Paths) -> None:
    page = board_for(paths)
    assert page.count('id="i20261203000005"') == 1 and page.count('href="#i20261203000005"') == 2
    assert '<a href="../product-backlog/20261203000005-slug.md">open the item</a> · <a href="#">close</a>' in page
    outside = re.sub(r'<div class="info".*?</div>', "", page)
    assert "Alpha" not in re.sub(r"<[^>]*>", "", outside) and "Alpha" in page
    assert ".info:target{display:block}" in page


def test_two_items_sharing_six_digits_get_two_panels(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261204000001", "Twin A", "bug, code-todo")
    write_item(paths.backlog, "20261205000001", "Twin B", "bug, code-todo")
    page = board_for(paths)
    assert 'id="i20261204000001"' in page and 'id="i20261205000001"' in page
    assert 'href="#i20261204000001" title="Twin A">000001' in page and 'href="#i20261205000001" title="Twin B">000001' in page


def test_chart_has_a_fixed_height_and_shows_every_item_without_a_cut_or_a_wait_count(paths: queues.Paths) -> None:
    for number in range(100, 180):
        write_item(paths.backlog, f"20261207000{number}", f"Many {number}", "enh, analyse-todo", priority="none" if number < 120 else "high")
    run(paths, "entrance", "analyse", "high")
    queues_ = load(paths)
    above, below = queues_.split_at_gate("analyse", queues_.members("analyse", "todo"))
    chart = queues.Chart.from_queues(queues_, "now")
    svg   = chart.to_svg()
    assert len(below) == 21 and len(above) == 60 and "wait</text>" not in svg
    assert int(re.search(r'<svg[^>]* height="(\d+)"', svg).group(1)) == chart.HEIGHT
    assert 'class="total"' not in svg and "limit" not in svg
    assert "analyse todo: none 21 " in svg and "analyse todo: high " in svg and 'class="unranked"' not in svg


def test_chart_without_a_cut_or_a_gate_has_neither_mark() -> None:
    column = queues.Column("code", (Counter(macs=3), Counter(macs=1), Counter()), None)
    svg = queues.Chart("now", (column,)).to_svg()
    assert "<polyline" not in svg and 'class="below">' not in svg and 'class="gate"' not in svg


def test_a_column_with_items_below_the_gate_draws_a_thick_barrier_between_the_held_and_the_let_in() -> None:
    column = queues.Column("code", (Counter(high=2), Counter(), Counter()), "high +", Counter(low=3))
    svg = queues.Chart("now", (column,)).to_svg()
    chart = queues.Chart("now", (column,))
    lines = re.findall(rf'<line x1="[\d.-]+" y1="([\d.]+)" x2="[\d.]+" y2="[\d.]+" class="gate" {queues.BARRIER}/>', svg)
    assert "stroke-dasharray" not in svg and float(lines[-1]) == pytest.approx(chart.BASE - 3 * chart.unit) and "wait</text>" not in svg
    assert f'stroke="{queues.Chart.BACK}" stroke-width="4"/>' in svg


def test_a_gate_line_is_drawn_only_over_items_it_holds_back_and_between_the_cut_segment_and_the_slices_when_they_run_off() -> None:
    none = queues.Chart("now", (queues.Column("code", (Counter(high=2), Counter(), Counter()), "high +"),))
    many = queues.Chart("now", (queues.Column("code", (Counter(high=2), Counter(), Counter()), "high +", Counter(low=107, none=52)),))
    svg  = many.to_svg()
    assert 'class="gate"' not in none.to_svg()
    assert re.findall(r'y1="([\d.]+)"[^>]*class="gate"', svg) == [str(float(many.BASE - many.PLOT + many.SLICE))]
    assert svg.index('class="gate"') > svg.index("</g>", svg.index("code todo: none 52 ")) and re.findall(r'class="count"[^>]*>([^<]+)<', svg) == ["107", "2"]


def test_an_item_with_one_repo_takes_its_colour_and_the_rest_are_several(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000050", "Two", "bug, macs, miha")
    write_item(paths.backlog, "20261203000051", "Every", "bug, all")
    queues_ = load(paths)
    repos   = {item.id: queues.repo_of(item) for item in queues_.items}
    assert repos["000002"] == "macs" and repos["000001"] == "arch"
    assert repos["000050"] == repos["000051"] == repos["000008"] == queues.SEVERAL


def test_the_chart_has_no_state_marks_under_its_columns(paths: queues.Paths) -> None:
    svg = queues.Chart.from_queues(load(paths), "now").to_svg()
    assert 'height="3" rx="1"' not in svg and ">to do</text>" not in svg and ">doing</text>" not in svg


def test_the_scale_always_runs_0_to_100_with_a_grid_line_every_10() -> None:
    for counts in (Counter(high=12), Counter(top=213)):
        chart = queues.Chart("now", (queues.Column("code", (counts, Counter(), Counter()), None),))
        svg   = chart.to_svg()
        assert chart.top == 100 and chart.step == 10 and chart.unit == 4
        assert svg.count('class="axis" text-anchor="end"') == 11 and ">0</text>" in svg and ">100</text>" in svg and ">110</text>" not in svg
        assert svg.count('stroke="#2c2c2e"') == 10


def test_a_column_over_100_cuts_the_segment_that_crosses_the_top_and_slices_the_ones_above_it() -> None:
    column = queues.Column("analyse", (Counter(top=10), Counter(), Counter()), "high +", Counter(medium=100, none=20), (Counter(top=5), Counter(), Counter()))
    chart  = queues.Chart("now", (column,))
    svg    = chart.to_svg()
    base, roof = chart.BASE, chart.PLOT - 2 * chart.SLICE
    drawn  = [(float(y), float(height), fill) for y, height, fill in re.findall(r'<rect x="[\d.]+" y="([\d.]+)" width="14" height="([\d.]+)" rx="1.5" fill="(#[0-9a-f]+|none)"', svg)]
    assert drawn == [
        (base - 80, 79, "none"),
        (base - roof, roof - 80 - 1, "none"),
        (base - roof - chart.SLICE, chart.SLICE - 1, queues.PRIORITY_COLORS["top"]),
        (base - chart.PLOT, chart.SLICE - 1, queues.PRIORITY_COLORS["top"]),
    ]
    assert svg.count('fill="url(#hatch)"') == 1 and "(column total 135)" in svg
    counts = [(float(y), fill, number) for y, fill, number in re.findall(r'y="([\d.]+)" class="count" fill="(#[0-9a-f]+)"[^>]*>([^<]+)<', svg)]
    assert counts == [
        (base - roof + chart.SLICE / 2 + 3, "#f2f2f7", "100"),
        (base - roof - chart.SLICE + chart.SLICE / 2 + 3, "#f2f2f7", "5"),
        (base - chart.PLOT + chart.SLICE / 2 + 3, "#f2f2f7", "10"),
    ]
    assert re.findall(r'y1="([\d.]+)"[^>]*class="gate"', svg) == [str(float(base - roof))]
    assert ".count{font-size:8px;text-anchor:middle}" in svg and 'class="over"' not in svg
    assert 'class="count"' not in queues.Chart("now", (queues.Column("code", (Counter(low=100), Counter(), Counter()), None),)).to_svg()


def test_a_column_stacks_by_priority_first_with_each_prioritys_held_items_just_below_its_moving_ones() -> None:
    column = queues.Column("code", (Counter(immediate=2, high=3), Counter(), Counter()), None, held=(Counter(immediate=1, high=1), Counter(), Counter()))
    svg    = queues.Chart("now", (column,)).to_svg()
    bottom_up = re.findall(r"<title>code todo: (\w+) (\d+)( held)?", svg)
    assert bottom_up == [("high", "1", " held"), ("high", "3", ""), ("immediate", "1", " held"), ("immediate", "2", "")]


def test_a_segment_below_the_top_is_cut_when_the_slices_above_it_need_its_room() -> None:
    chart = queues.Chart("now", (queues.Column("code", (Counter(none=98, high=2, top=2), Counter(), Counter()), None),))
    svg   = chart.to_svg()
    assert re.findall(r'class="count"[^>]*>([^<]+)<', svg) == ["98", "2", "2"]
    assert f'height="{float(chart.PLOT - 2 * chart.SLICE - 1)}" rx="1.5" fill="{queues.PRIORITY_COLORS["none"]}"' in svg


def test_one_item_is_four_pixels_less_the_gap() -> None:
    svg = queues.Chart("now", (queues.Column("code", (Counter(low=1), Counter(), Counter()), None),)).to_svg()
    assert float(re.search(rf'height="([\d.]+)" rx="1.5" fill="{queues.PRIORITY_COLORS["low"]}"', svg).group(1)) == 3


def test_a_bracket_names_each_macro_stage_over_its_stages() -> None:
    columns = tuple(queues.Column(name, (Counter(), Counter(), Counter()), None) for name in queues.STAGES)
    svg     = queues.Chart("now", columns).to_svg()
    names   = re.findall(r'class="macro">([^<]+)</text>', svg)
    assert names == [f"{escape(name)} (0 of 0)" for name in queues.MACRO_STAGES] and len(re.findall(rf'<path d="M[^"]+" fill="none" {queues.BARRIER}/>', svg)) == 4
    assert 'class="label">closed<' not in svg
    assert names == ["Understand (0 of 0)", "Design (0 of 0)", "Make (0 of 0)", "Release (0 of 0)"]
    assert svg.index(">Make (0 of 0)<") < svg.index('class="label">code<')


def test_a_macro_stage_label_counts_x_of_y_leaving_only_the_items_below_the_entrance_out_of_x() -> None:
    code = queues.Column("code", (Counter(low=2), Counter(top=1), Counter()), "high +", Counter(low=3), (Counter(), Counter(high=1), Counter(none=4)))
    test = queues.Column("test", (Counter(), Counter(), Counter(medium=5)), None)
    side = queues.Column("design", (Counter(low=7), Counter(), Counter()), None)
    svg  = queues.Chart("now", (side, code, test)).to_svg()
    assert re.findall(r'class="macro">([^<]+)</text>', svg) == ["Design (7 of 7)", "Make (13 of 16)"]


def test_a_bracket_is_left_out_when_none_of_its_stages_is_drawn() -> None:
    svg = queues.Chart("now", (queues.Column("code", (Counter(), Counter(), Counter()), None),)).to_svg()
    assert re.findall(r'class="macro">([^<]+)</text>', svg) == ["Make (0 of 0)"]


def test_priority_none_is_a_grey_bar_like_any_other_and_there_is_no_far_left_column(paths: queues.Paths) -> None:
    svg = queues.Chart.from_queues(load(paths), "now").to_svg()
    assert ": none " in svg and f'fill="{queues.PRIORITY_COLORS["none"]}"><title>' in svg
    assert 'class="unranked"' not in svg and ">no priority</text>" not in svg and ">low priority</text>" not in svg


def test_build_always_has_three_columns_and_every_column_is_fourteen_wide(paths: queues.Paths) -> None:
    chart = queues.Chart.from_queues(load(paths), "now")
    assert len(chart.columns[-1].counts) == 3 and queues.Chart.WIDTH == 14
    assert 'width="12"' not in chart.to_svg()


def test_every_column_has_a_small_grey_baseline_mark_even_when_empty() -> None:
    column = queues.Column("code", (Counter(), Counter(), Counter()), None)
    svg    = queues.Chart("now", (column,)).to_svg()
    assert svg.count('height="2" rx="1" fill="#48484a"') == 3


def test_a_columns_blocks_follow_priority_order_highest_on_top() -> None:
    column = queues.Column("code", (Counter({"low": 2, "top": 1, "immediate": 1, "medium": 1}), Counter(), Counter()), None)
    svg    = queues.Chart("now", (column,)).to_svg()
    ys     = {priority: float(re.search(rf'y="([\d.]+)"[^>]*fill="#[0-9a-f]+"><title>code todo: {priority} ', svg).group(1)) for priority in ("immediate", "top", "medium", "low")}
    assert ys["immediate"] < ys["top"] < ys["medium"] < ys["low"]
    assert f'fill="{queues.PRIORITY_COLORS["immediate"]}"><title>code todo: immediate' in svg and queues.PRIORITY_COLORS["immediate"] == "#ffffff"


def test_every_stage_gap_has_a_thin_grey_divider_and_a_macro_stage_gap_a_thick_one() -> None:
    columns = tuple(queues.Column(name, (Counter(), Counter(), Counter()), None) for name in ("analyse", "review-analysis", "design", "build"))
    svg     = queues.Chart("now", columns).to_svg()
    assert svg.count('stroke="#3a3a3c" stroke-width="1"') == 2 and len(re.findall(rf'<line [^>]*{queues.BARRIER}', svg)) == 1 and 'x1="13.0"' not in svg


def test_the_macro_stages_cover_every_stage_in_order_then_the_closed_stage() -> None:
    assert tuple(stage for stages in queues.MACRO_STAGES.values() for stage in stages) == (*queues.STAGES, queues.CLOSED)
    assert queues.MACRO_STAGES["Release"] == ("publish", "install", "switch-over", "closed") and queues.CLOSED not in queues.STAGES


def test_the_closed_stage_is_drawn_last_in_release_and_always_empty(paths: queues.Paths) -> None:
    # the user, 2026-12-11 20:14: a closed micro stage in Release whose columns never hold data, so a closed item disappears
    write_item(paths.backlog, "20261211000001", "Switched", "job, switch-over-done")
    write_item(paths.backlog, "20261211000002", "Shut", "job", status="done")
    chart  = queues.Chart.from_queues(load(paths), "now")
    svg    = chart.to_svg()
    closed = chart.columns[-1]
    assert [column.name for column in chart.columns[-2:]] == ["switch-over", queues.CLOSED]
    assert closed.total == 0 and len(closed.counts) == 3 and closed.gate is None and closed.entrance_words == []
    assert "<title>closed " not in svg
    assert 'class="label">closed<' in svg
    assert "switch-over done: high 1 " in svg and "Shut" not in svg
    assert re.findall(r'class="macro">(Release[^<]+)</text>', svg) == ["Release (1 of 1)"]
    assert queues.MACRO_STARTS == {"analyse", "design", "code", "publish"}


def test_build_is_a_stage_between_review_code_and_test() -> None:
    assert queues.MACRO_STAGES["Make"] == ("code", "review-code", "build", "test", "review-test")
    assert queues.STAGES.index("build") == queues.STAGES.index("review-code") + 1 == queues.STAGES.index("test") - 1
    assert queues.QUEUES == queues.STAGES and queues.HEAVY_STAGES == {"build", "test", "publish"} and "build" in queues.BUILD_STAGES
    assert queues.parse_target("build-doing") == ("build", "doing") and queues.parse_target("build") == ("build", "todo")


def test_an_item_at_the_build_stage_takes_the_building_and_waiting_marks(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000060", "Builder", "bug, arch, build-doing")
    write_item(paths.backlog, "20261203000061", "Waiter", "bug, arch, build-todo")
    paths.builds.write_text(json.dumps({"claims": [{"item": "000060", "state": "held"}, {"item": "000061", "state": "waiting"}]}), encoding="utf-8")
    snap = queues.Snapshot.from_queues(load(paths), "now")
    assert snap.items["20261203000060"].reasons == (queues.BUILDING,) and snap.items["20261203000061"].reasons == (queues.BUILD_WAIT,)


def test_a_build_todo_item_with_no_claim_gets_no_waiting_mark(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000062", "Unclaimed", "bug, arch, build-todo")
    snap = queues.Snapshot.from_queues(load(paths), "now")
    assert snap.items["20261203000062"].reasons == ()


def test_a_test_item_with_a_waiting_claim_says_it_waits_for_a_test_run_not_a_build(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000063", "Built", "bug, arch, test-todo")
    write_item(paths.backlog, "20261203000064", "Testing", "bug, arch, test-doing")
    paths.builds.write_text(json.dumps({"claims": [{"item": "000063", "state": "waiting"}, {"item": "000064", "state": "waiting"}]}), encoding="utf-8")
    snap = queues.Snapshot.from_queues(load(paths), "now")
    assert snap.items["20261203000063"].reasons == snap.items["20261203000064"].reasons == (queues.TEST_WAIT,)
    assert queues.TEST_WAIT == "waiting for a test run" and queues.BUILD_WAIT == "waiting for a build"


def test_a_build_doing_item_with_no_claim_gets_no_waiting_mark(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000065", "Mid build", "bug, arch, build-doing")
    snap = queues.Snapshot.from_queues(load(paths), "now")
    assert snap.items["20261203000065"].reasons == ()


def write_pool(paths: queues.Paths, body: str = "") -> None:
    paths.controls.write_text(body or '[heavy]\nopen-for = "high"\nlimit = 3\nenforce = true\n', encoding="utf-8")


def test_a_claim_moves_the_item_in_the_view_and_never_its_tag(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000070", "Held", "bug, arch, build-todo")
    write_item(paths.backlog, "20261203000071", "Queued", "bug, arch, test-doing")
    write_item(paths.backlog, "20261203000072", "Early", "bug, arch, code-doing")
    write_item(paths.backlog, "20261203000073", "Plain", "bug, arch, build-doing")
    paths.builds.write_text(json.dumps({"claims": [{"item": "000070", "state": "granted"}, {"item": "20261203000071", "state": "waiting"}, {"item": "000072", "state": "held"}]}), encoding="utf-8")
    loaded = load(paths)
    assert sorted(item.id for item in loaded.members("build", "doing")) == ["000070", "000073"] and loaded.members("build", "todo") == []
    assert "000071" in [item.id for item in loaded.members("test", "todo")] and "000071" not in [item.id for item in loaded.members("test", "doing")]
    assert "000072" in [item.id for item in loaded.members("code", "doing")]
    assert "build-todo" in next(item for item in loaded.items if item.id == "000070").tags


def test_the_stages_that_share_the_pool_take_no_limit_of_their_own(paths: queues.Paths, tmp_path: Path) -> None:
    target = tmp_path / "limited.toml"
    target.write_text('[build]\nopen-for = "high"\nlimit = 3\n', encoding="utf-8")
    with pytest.raises(queues.QueueError, match="heavy pool's"):
        queues.Controls.from_path(target)
    target.write_text('[build]\nopen-for = "high"\nlimit = "none"\n', encoding="utf-8")
    assert queues.Controls.from_path(target).queues["build"].limit is None
    with pytest.raises(queues.QueueError, match="heavy pool's"):
        queues.Controls.from_path(target).changed("test", None, "2")
    queues.Controls.from_path(target).to_path(target)
    assert "limit" not in target.read_text(encoding="utf-8").split("[test]")[1].split("[")[0]
    assert run(paths, "limit", "publish", "1") == 1


def test_the_heavy_pool_is_read_kept_and_drives_the_build_view(paths: queues.Paths) -> None:
    write_pool(paths)
    loaded = load(paths)
    assert loaded.controls.pool == queues.Control("high", 3, {"enforce": True})
    assert loaded.build_state().controls == queues.build_state.BuildControls(3, "medium", True)
    run(paths, "entrance", "code", "top")
    assert "[heavy]" in paths.controls.read_text(encoding="utf-8") and load(paths).controls.pool == loaded.controls.pool


def test_without_a_pool_the_old_file_still_decides(paths: queues.Paths) -> None:
    paths.build_controls.write_text("limit = 3\n", encoding="utf-8")
    assert load(paths).controls.pool is None and load(paths).build_state().controls.limit == 3


@pytest.mark.parametrize(("entrance", "open_for"), [(None, "none"), ("immediate", "ubermax"), ("top", "immediate"), ("medium", "high"), ("none", "low")])
def test_the_entrance_and_open_for_say_the_same_thing_both_ways(entrance: str | None, open_for: str) -> None:
    assert queues.open_for_entrance(entrance) == open_for
    assert queues.build_state.BuildControls.from_pool(open_for, 2, False).entrance == entrance


def test_migrate_heavy_copies_the_old_file_once(paths: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(queues.QueueError, match="nothing to migrate"):
        load(paths).migrate_heavy()
    paths.build_controls.write_text('limit = 3\nenforce = true\nentrance = "medium"\n', encoding="utf-8")
    assert run(paths, "migrate-heavy") == 0
    assert "copied from" in capsys.readouterr().out
    assert load(paths).controls.pool == queues.Control("high", 3, {"enforce": True})
    assert run(paths, "migrate-heavy") == 1


def test_the_chart_has_no_legend_and_no_gate_word_on_the_axis() -> None:
    code = queues.Column("code", (Counter(low=1), Counter(), Counter()), "high +", Counter(low=2))
    svg  = queues.Chart("now", (code,)).to_svg()
    assert ">immediate</text>" not in svg and ">low</text>" not in svg and ">gate</text>" not in svg
    assert "high +" not in svg


def test_each_stage_column_has_a_small_muted_entrance_label_in_words_and_its_limit() -> None:
    cases = [
        ("low +",    None, ["low and above"]),
        ("medium +", 2,    ["medium and above", "limit 2"]),
        ("immediate", None, ["immediate only"]),
        ("closed",   0,    ["closed", "limit 0"]),
        (None,       None, []),
        (None,       3,    ["limit 3"]),
    ]
    for gate, limit, words in cases:
        svg = queues.Chart("now", (queues.Column("code", (Counter(), Counter(), Counter()), gate, limit=limit),)).to_svg()
        assert re.findall(r'class="entrance"[^>]*>([^<]+)</text>', svg) == words


def test_the_entrance_label_sits_above_the_plot_and_is_read_from_the_controls(paths: queues.Paths) -> None:
    chart = queues.Chart.from_queues(load(paths), "now")
    svg   = chart.to_svg()
    assert len(re.findall(r'class="entrance"', svg)) == sum(len(column.entrance_words) for column in chart.columns)
    assert all(float(y) < chart.BASE - chart.PLOT for y in re.findall(r'<text x="[\d.]+" y="([\d.]+)" class="entrance"', svg))
    assert ".entrance{fill:#8e8e93" in svg


def test_the_chart_has_no_build_column_since_the_build_words_show_the_builds(paths: queues.Paths) -> None:
    paths.builds.write_text(json.dumps({"claims": [{"item": "000002", "state": "held"}, {"item": "none", "state": "waiting"}]}), encoding="utf-8")
    chart = queues.Chart.from_queues(load(paths), "now")
    assert "build-queue" not in [column.name for column in chart.columns] and not re.search(r"build-queue (todo|doing|done):", chart.to_svg())
    assert "build" in [column.name for column in chart.columns]


def test_the_strip_groups_follow_the_stage_order(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000040", "P", "bug, publish-todo, needs-human")
    write_item(paths.backlog, "20261203000041", "N", "bug, needs-human")
    page = board_for(paths)
    strip = page.split("<main>")[0]
    assert strip.index("code doing") < strip.index("publish to do") < strip.index("no stage")


def test_split_at_gate_matches_the_board(paths: queues.Paths) -> None:
    run(paths, "entrance", "code", "top")
    queues_ = load(paths)
    above, below = queues_.split_at_gate("code", queues_.members("code", "todo"))
    assert [item.id for item in above] == ["000003"] and [item.id for item in below] == ["000002"]


def test_board_leaves_out_old_closed_items(paths: queues.Paths) -> None:
    old = time.time() - 3 * 86400
    os.utime(next(paths.backlog.glob("*000007-slug.md")), (old, old))
    assert "000007" not in queues.Board.from_queues(load(paths), "now").to_html()


def test_claims_from_a_list_or_missing_file(tmp_path: Path) -> None:
    other = queues.Paths(tmp_path, tmp_path / "q.toml", tmp_path, tmp_path / "none.json")
    assert queues.Queues.from_paths(other).claims() == []
    other.builds.write_text(json.dumps([{"item": "1"}]), encoding="utf-8")
    assert queues.Queues.from_paths(other).claims() == [queues.Claim("1", "held")]
    assert queues.Queues.from_paths(other).build_state().controls.limit == 2


def test_the_chart_says_how_fresh_it_is_what_is_ready_but_idle_and_how_the_builds_stand(paths: queues.Paths) -> None:
    # 093539: one line the user can glance at, "ready but idle: 0", in place of asking whether everything goes as fast as it can
    paths.builds.write_text(json.dumps({"claims": [{"item": "000001", "state": "held"}, {"item": "000003", "state": "granted"}, {"item": "000002", "state": "waiting"}]}), encoding="utf-8")
    snap = queues.Snapshot.from_queues(load(paths), "now")
    assert re.fullmatch(r"data as of \d\d:\d\d · ready but idle: 3 \(oldest 0 min\) · builds: held 2 of 2, waiting 1", snap.pulse)
    assert queues.Snapshot.from_json(json.loads(json.dumps(snap.to_json()))).pulse == snap.pulse
    assert f'class="stamp">{snap.pulse}</text>' in queues.Chart.from_snapshot(snap).to_svg()


def test_the_chart_line_with_nothing_ready_and_no_build_limit(paths: queues.Paths) -> None:
    run(paths, "limit", "code", "0")
    run(paths, "limit", "analyse", "0")
    paths.controls.write_text(paths.controls.read_text(encoding="utf-8") + '\n[heavy]\nlimit = "none"\n', encoding="utf-8")
    assert re.fullmatch(r"data as of \d\d:\d\d · ready but idle: 0 · builds: held 0, no limit, waiting 0", queues.Snapshot.from_queues(load(paths), "now").pulse)


def test_chart_stacks_counts_and_marks_closed_entrances(paths: queues.Paths) -> None:
    run(paths, "entrance", "design", "high")
    chart = queues.Chart.from_queues(load(paths), "now")
    svg   = chart.to_svg()
    assert svg.startswith("<svg") and svg.endswith("</svg>\n") and ">Backlog queues<" not in svg and "font-weight" not in svg
    assert f'<text x="{chart.EDGE + 4}" y="{chart.HEIGHT - 9}" class="stamp">data as of ' in svg and ".stamp{fill:#8e8e93;font-size:8px}" in svg
    assert 'class="stamp">now</text>' in queues.Chart("now", chart.columns).to_svg()
    assert queues.PRIORITY_COLORS["high"] in svg
    assert "high +" not in svg and ">review<" in svg and ">code<" in svg and ">build<" in svg and ">build-queue<" not in svg and "done · last day" not in svg
    paths.build_controls.write_text('limit = 2\n', encoding="utf-8")
    assert "limit" not in queues.Chart.from_queues(load(paths), "now").to_svg()


def test_closed_time_comes_from_the_moves_log(paths: queues.Paths, fake: Path) -> None:
    old = time.time() - 3 * 86400
    os.utime(next(paths.backlog.glob("*000007-slug.md")), (old, old))
    queues.Moves(paths.moves).append(queues.Move("2099-01-01T00:00:00+00:00", "20261203000007", "install-doing", "closed", "x"))
    assert [item.id for item in load(paths).closed_lately()] == ["000007"]


def test_close_sets_status_and_tags_and_logs(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).close("000001") == "000001: closed"
    log = fake.read_text(encoding="utf-8").splitlines()
    assert any("--set done" in line for line in log) and not any("untried" in line for line in log)
    write_item(paths.backlog, "20261203000090", "Old switched", "job, untried, switch-over-done")
    assert load(paths).close("000090") == "000090: closed"
    tags = [line for line in fake.read_text(encoding="utf-8").splitlines() if "000090" in line and "tags" in line]
    assert tags and not any("untried" in line or "switch-over" in line for line in tags) and all("job" in line for line in tags)
    assert queues.Moves(paths.moves).read()[-1].target == "closed"
    with pytest.raises(queues.QueueError, match="already done"):
        load(paths).close("000007")
    assert run(paths, "close", "000008") == 0


def test_waiting_lists_by_stage_then_priority(paths: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    write_item(paths.backlog, "20261203000009", "Plan", "job, needs-human")
    out = load(paths).needs_human(None, False).splitlines()
    assert out[0].startswith("code-doing") and "Eps" in out[0] and "Plan" in out[1] and out[1].startswith("no stage")
    assert run(paths, "needs-human") == 0 and "Eps" in capsys.readouterr().out
    for each in paths.backlog.glob("2026*.md"):
        each.unlink()
    assert load(paths).needs_human(None, False) == "nothing is waiting on the user"


def test_a_paused_item_flagged_needs_human_is_not_waiting_on_user(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000070", "Paused one", "job, needs-human, pause")
    now = load(paths)
    assert "Paused one" not in now.needs_human(None, False) and "Eps" in now.needs_human(None, False)
    assert "20261203000070" not in queues.Snapshot.from_queues(now, "now").flagged
    page = queues.Board.from_queues(now, "now").to_html()
    assert 'id="i20261203000070"' not in page
    assert "(waiting on the user)" not in now._mark(next(item for item in now.items if item.id == "000070"))
    assert "(paused)" in now._mark(next(item for item in now.items if item.id == "000070"))


def test_done_is_a_state_that_counts_nowhere(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).move("000002", "code-done") == "000002: code-todo → code-done"
    write_item(paths.backlog, "20261203000009", "Fin", "job, code-done")
    assert load(paths).doing("code") == 1 and "000009" not in load(paths).next("code")


def test_chart_with_nothing_in_it(tmp_path: Path) -> None:
    (tmp_path / "b").mkdir()
    svg = queues.Chart.from_queues(queues.Queues.from_paths(queues.Paths(tmp_path / "b", tmp_path / "q.toml", tmp_path, tmp_path / "x.json")), "now").to_svg()
    assert "<rect" in svg


@pytest.fixture
def waves(tmp_path: Path) -> queues.Paths:
    folder = tmp_path / "pb"
    folder.mkdir()
    design = "docs/2026-12-06-x-design.md"
    write_item(folder, "20261203000001", "Imm", "bug, immediate, design-done, code-doing, review-todo, test-todo, release-todo", priority="top")
    write_item(folder, "20261203000002", "NowDesign", "bug, now, design-doing", plan=(f"{design} written",))
    write_item(folder, "20261203000003", "NowReviewed", "bug, now, design-doing", plan=(f"{design}, design review: passed",))
    write_item(folder, "20261203000004", "NowAllDone", "bug, now, design-done, code-done, review-done, test-done, release-done")
    write_item(folder, "20261203000005", "NextDesigned", "bug, next", plan=(f"{design} written",))
    write_item(folder, "20261203000006", "NextPassed", "bug, next", plan=(f"{design} review: passed",))
    write_item(folder, "20261203000007", "NextBare", "bug, next")
    write_item(folder, "20261203000008", "Uber", "bug, uber", priority="top")
    write_item(folder, "20261203000009", "Queued", "bug, now, code-todo")
    write_item(folder, "20261203000010", "Closed", "bug, now", status="done")
    write_item(folder, "20261203000011", "NowBare", "bug, now")
    (folder / "_index.md").write_text("---\npriorities: [immediate, top, high, medium, low, none]\n---\n", encoding="utf-8")
    return queues.Paths(folder, tmp_path / "q.toml", tmp_path / "out", tmp_path / "b.json")


def test_migrate_dry_run_maps_every_wave(waves: queues.Paths, fake: Path) -> None:
    out = load(waves).migrate(True)
    assert out.splitlines() == [
        "000001: immediate → code-doing, priority immediate",
        "000002: now → review-design-todo",
        "000003: now → design-doing",
        "000004: now → publish-done, needs-human",
        "000005: next → review-design-todo",
        "000006: next → review-design-done, needs-human",
        "000007: next → analyse-todo",
        "000008: uber → analyse-todo",
        "  the user: 000008 is top in uber; it would now start ahead of next items",
        "000009: now → code-todo",
        "000011: now → design-todo",
        "standing item: Full regression run across every repo, test-todo, priority low",
        "closed items keep their wave tags, as history",
    ]
    assert calls(fake) == []


def test_migrate_writes_tags_and_the_immediate_priority(waves: queues.Paths, fake: Path) -> None:
    load(waves).migrate(False)
    log = calls(fake)
    assert "20261203000001 --set bug code-doing" in log and "20261203000001 --set immediate" in log
    assert "20261203000008 --set bug analyse-todo" in log and not any("000010" in line for line in log)
    assert sum("--set immediate" in line for line in log) == 1
    assert any(line.startswith("new ") and "--priority low" in line for line in fake.read_text(encoding="utf-8").splitlines())


def test_migrate_refuses_without_the_immediate_priority(waves: queues.Paths, fake: Path) -> None:
    (waves.backlog / "_index.md").write_text("---\npriorities: [top, high]\n---\n", encoding="utf-8")
    with pytest.raises(queues.QueueError, match="lack immediate"):
        load(waves).migrate(False)
    assert "needs: _index.md's priorities lack immediate" in load(waves).migrate(True)
    assert calls(fake) == []


def test_migrate_files_the_standing_item_once_and_reports_failure(waves: queues.Paths, fake: Path) -> None:
    write_item(waves.backlog, "20261203000099", queues.STANDING, "imp, test-todo", priority="low")
    assert not any("standing" in line for line in load(waves).migrate(True).splitlines())
    for each in waves.backlog.glob("2026*.md"):
        each.unlink()
    (fake.parent / "pbl-tools").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    with pytest.raises(queues.backlog.BacklogError, match="pbl-tools failed to file the item"):
        load(waves).migrate(False)


def test_migrate_with_nothing_to_do(paths: queues.Paths) -> None:
    for each in paths.backlog.glob("2026*.md"):
        each.unlink()
    out = load(paths).migrate(True)
    assert "standing item" in out and "000" not in out.split("standing")[0]


def test_main_migrate_dry_run(waves: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(waves, "migrate", "--dry-run") == 0
    assert "000001: immediate → code-doing" in capsys.readouterr().out


def test_needs_human_flags_and_clears(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).needs_human("000002", False) == "000002: needs the user"
    assert calls(fake)[-1] == "20261203000002 --set enh macs code-todo needs-human"
    assert load(paths).needs_human("000005", False) == "000005: already flagged"
    assert load(paths).needs_human("000005", True) == "000005: cleared"
    assert load(paths).needs_human("000002", True) == "000002: already clear"


def test_migrate_turns_status_waiting_into_the_tag(waves: queues.Paths, fake: Path) -> None:
    write_item(waves.backlog, "20261203000050", "Held", "bug, code-todo", status="waiting")
    out = load(waves).migrate(False)
    log = fake.read_text(encoding="utf-8")
    assert "000050: none → code-todo, needs-human" in out
    assert "20261203000050 --set bug code-todo needs-human" in log and "20261203000050 --set todo" in log


def test_split_files_a_child_per_repo_and_keeps_the_parent_at_the_earliest(paths: queues.Paths, fake: Path) -> None:
    out = load(paths).split("000002", ["macs", "miha"]).splitlines()
    assert out[0] == "000002: split into 2 children, at code-todo (its least advanced child's stage)" and len(out) == 3 and out[1].endswith("macs, code-todo")
    log = fake.read_text(encoding="utf-8")
    assert "--title Beta (macs) --slug - --priority high --tags enh macs code-todo parent-000002" in log
    assert "20261203000002 --set" not in log and queues.Moves(paths.moves).read()[-1].target == "split"
    child = next(paths.backlog.glob("*-child.md"))
    assert "- Parent: [000002](" in child.read_text(encoding="utf-8")
    assert "- Child (macs): [" in next(paths.backlog.glob("*000002-slug.md")).read_text(encoding="utf-8")


def test_split_moves_a_parent_from_an_earlier_stage_to_code_todo(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, macs, design-done")
    assert load(paths).split("000020", ["macs"]).startswith("000020: split into 1 children, at code-todo")
    assert "20261203000020 --set bug arch macs code-todo" in fake.read_text(encoding="utf-8")


def test_a_parent_is_never_started_and_counts_toward_no_limit(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-doing", priority="immediate")
    write_item(paths.backlog, "20261203000021", "Kid", "bug, macs, parent-000020, code-todo", priority="immediate")
    write_item(paths.backlog, "20261203000023", "Parent two", "bug, arch, code-todo", priority="immediate")
    write_item(paths.backlog, "20261203000024", "Kid two", "bug, macs, parent-000023, code-todo", priority="immediate")
    loaded = load(paths)
    assert loaded.doing("code") == 1
    assert "000020" not in loaded.next("code") and "000023" not in loaded.next("code") and "000021" in loaded.next("code")
    assert loaded.is_parent(loaded._find("000020")) and not loaded.is_parent(loaded._find("000021"))


def test_the_show_header_leaves_a_parent_out_of_its_todo_count(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-todo")
    write_item(paths.backlog, "20261203000021", "Kid", "bug, macs, parent-000020, code-todo")
    assert load(paths).head("code").startswith("code · 3 todo,")


def test_a_childs_move_moves_the_parent_to_the_earliest_child(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-todo")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, code-todo")
    write_item(paths.backlog, "20261203000022", "Kid B", "bug, miha, parent-000020, code-todo")
    assert "000020" not in load(paths).move("000021", "code-doing")
    out = load(paths).move("000022", "code-doing")
    assert "000020" not in out
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, code-doing")
    assert "20261203000020 --set bug arch review-code-todo" not in fake.read_text(encoding="utf-8")
    out = load(paths).move("000022", "review-code-todo")
    assert "000020: code-todo → code-doing (its least advanced child)" in out
    assert "20261203000020 --set bug arch code-doing" in fake.read_text(encoding="utf-8")


def test_a_fresh_parent_becomes_doing_when_its_child_starts(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-todo")
    write_item(paths.backlog, "20261203000021", "Kid", "bug, macs, parent-000020, code-todo")
    out = load(paths).move("000021", "code-doing")
    assert "000020: code-todo → code-doing (its least advanced child)" in out
    assert "20261203000020 --set doing" in calls(fake)


def test_closing_a_child_lets_the_parent_follow_the_rest(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-todo")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, code-todo")
    write_item(paths.backlog, "20261203000022", "Kid B", "bug, miha, parent-000020, test-doing")
    out = load(paths).close("000021")
    assert "000020: code-todo → test-doing (its least advanced child)" in out


def test_check_names_a_parent_that_lags_its_children(paths: queues.Paths, tmp_path: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-todo")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, test-todo")
    lines = queue_check.Check.from_queues(load(paths), tmp_path, tmp_path).lines()
    assert any(line.startswith("000020") and "least advanced child is at test-todo → queues.py move 000020 test-todo" in line for line in lines)


def test_quiet_check_prints_nothing_when_all_is_well_and_the_lines_when_not(paths: queues.Paths, tmp_path: Path) -> None:
    for stale in paths.backlog.glob("2*.md"):
        stale.unlink()
    (paths.out / queues.CHECK_FILE).parent.mkdir(parents=True, exist_ok=True)
    load(paths).draw()
    assert queues.run_check(load(paths), tmp_path, quiet=True) == ""
    assert queues.run_check(load(paths), tmp_path) == "nothing looks behind"
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-todo")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, test-todo")
    out = queues.run_check(load(paths), tmp_path, quiet=True)
    assert out.startswith("000020") and out.endswith("\n")


def test_duty_lines_name_an_item_newly_waiting_on_user_and_files_left_uncommitted(paths: queues.Paths, tmp_path: Path) -> None:
    for stale in paths.backlog.glob("2*.md"):
        stale.unlink()
    write_item(paths.backlog, "20261203000030", "Asks", "bug, arch, code-doing, needs-human")
    check = queue_check.Check.from_queues(load(paths), tmp_path, tmp_path)
    assert any(line.startswith("000030") and "newly waiting on the user" in line for line in check.duty_lines())
    later = queue_check.Check(load(paths), [], now=check.now + timedelta(hours=3))
    assert not any("newly waiting" in line for line in later.duty_lines())
    root = paths.backlog.parents[1]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "docs" / "plans").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "plans" / "p.md").write_text("x", encoding="utf-8")
    assert any("sit uncommitted" in line for line in later.duty_lines())
    assert not any("sit uncommitted" in line for line in check.duty_lines())


def test_check_gives_a_parent_only_its_parent_line(paths: queues.Paths, tmp_path: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch, code-todo")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, test-todo")
    check = queue_check.Check.from_queues(load(paths), tmp_path, tmp_path)
    staged = [item.id for item in check._staged()]
    assert "000021" in staged
    assert "000020" not in staged


def test_split_refuses_bad_repos_and_failures(paths: queues.Paths, fake: Path) -> None:
    with pytest.raises(queues.QueueError, match="not nope"):
        load(paths).split("000002", ["nope"])
    with pytest.raises(queues.QueueError, match="not \\(none\\)"):
        load(paths).split("000002", [])
    (fake.parent / "pbl-tools").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    with pytest.raises(queues.backlog.BacklogError, match="pbl-tools failed to file the item"):
        load(paths).split("000002", ["macs"])


def test_the_parent_closes_with_its_last_child(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, switch-over-done")
    write_item(paths.backlog, "20261203000022", "Kid B", "bug, miha, parent-000020, code-doing")
    assert load(paths).close("000021") == "000021: closed\n000020: no stage → code-doing (its least advanced child)"
    write_item(paths.backlog, "20261203000022", "Kid B", "bug, miha, parent-000020", status="dropped")
    assert load(paths).close("000021").splitlines()[-1] == "000020: closed"
    assert load(paths).parent_of(load(paths)._find("000022")).id == "000020"
    assert load(paths).parent_of(load(paths)._find("000020")) is None


def test_the_board_groups_children_under_their_parent(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000030", "Parent", "bug, arch")
    write_item(paths.backlog, "20261203000031", "Kid", "bug, macs, parent-000030, code-todo")
    write_item(paths.backlog, "20261203000032", "Orphan", "bug, parent-999999, code-todo")
    page = board_for(paths)
    assert re.search(r'<span class="group"><a class="chip" style="--repo:#[0-9a-f]+" href="#i20261203000030" title="Parent">000030<small class="mark">◆</small></a><a class="chip" style="--repo:#[0-9a-f]+" href="#i20261203000031"', page)
    assert 'id="i20261203000030"' in page
    assert "<h2>switch over</h2>" in page


def test_append_plan_keeps_the_section_tidy(tmp_path: Path) -> None:
    target = tmp_path / "x.md"
    target.write_text("# T\n\n## Plan\n- a\n\n\n## Other\ntext\n", encoding="utf-8")
    queues.append_plan(target, "b")
    assert target.read_text(encoding="utf-8") == "# T\n\n## Plan\n\n- a\n- b\n\n\n## Other\ntext\n"


def test_status_follows_the_first_doing(paths: queues.Paths, fake: Path) -> None:
    load(paths).move("000002", "code-doing")
    assert "20261203000002 --set doing" in calls(fake)
    assert queues.Migration.status_for("doing", "done") == ""


def test_drop_sets_status_dropped_and_logs(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).drop("000001") == "000001: dropped"
    assert any("--set dropped" in line for line in calls(fake))
    assert queues.Moves(paths.moves).read()[-1].target == "dropped"
    assert run(paths, "drop", "000008") == 0


def test_dropping_the_last_child_closes_the_parent(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, code-doing")
    write_item(paths.backlog, "20261203000022", "Kid B", "bug, miha, parent-000020", status="done")
    assert load(paths).drop("000021").splitlines()[-1] == "000020: closed"


def test_dropping_every_child_drops_the_parent(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "bug, arch")
    write_item(paths.backlog, "20261203000021", "Kid A", "bug, macs, parent-000020, code-doing")
    write_item(paths.backlog, "20261203000022", "Kid B", "bug, miha, parent-000020", status="dropped")
    assert load(paths).drop("000021").splitlines()[-1] == "000020: dropped"


def test_split_skips_a_repo_that_has_a_child(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000021", "Kid A", "enh, macs, parent-000002, code-doing")
    out = load(paths).split("000002", ["macs", "miha"]).splitlines()
    assert out[0] == "000002: split into 1 children, at code-todo (its least advanced child's stage)" and out[1] == "macs: already has a child, skipped"
    assert len(out) == 3 and out[2].endswith("miha, code-todo")


def test_board_shows_each_gate_under_the_heading_and_in_the_todo_list(paths: queues.Paths) -> None:
    run(paths, "entrance", "code", "top")
    page = board_for(paths)
    assert '<h2>code</h2><p class="note">top +</p>' in page
    todo = page[page.index("to do <span>", page.index("<h2>code</h2>")):]
    assert todo.index("000003") < todo.index('<div class="gate">+1 below the gate</div>') < todo.index("000002")
    run(paths, "entrance", "code", "high")
    assert board_for(paths).count("below the gate</div>") == 0
    run(paths, "entrance", "code", "none")
    page = board_for(paths).split("<h2>review code</h2>")[0].split("<h2>code</h2>")[1]
    assert '<p class="note">fully open</p>' in page and 'class="gate"' not in page


def test_the_old_entrance_key_is_refused_and_the_chart_label_is_short(tmp_path: Path) -> None:
    old = tmp_path / "old.toml"
    old.write_text("[code]\nentrance = \"low\"\n", encoding="utf-8")
    with pytest.raises(queues.QueueError, match="says entrance"):
        queues.Controls.from_path(old)
    assert [queues.Control(p).short_gate for p in ("none", "ubermax", "immediate", "medium")] == [None, "closed", "immediate", "medium +"]



def test_note_adds_a_dated_plan_line_and_prints_the_sha(paths: queues.Paths, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(paths, "note", "000002", "hello there") == 0
    text = (paths.backlog / "20261203000002-slug.md").read_text(encoding="utf-8")
    assert re.search(r"## Plan\n\n- \d{4}-\d\d-\d\d \d\d:\d\d[+-]\d\d:\d\d: hello there\n", text)
    assert re.search(r"000002: noted; 20261203000002-slug.md sha=[0-9a-f]{12}", capsys.readouterr().out)


def test_move_with_a_note_moves_then_notes_and_a_refused_move_leaves_no_note(paths: queues.Paths, fake: Path) -> None:
    out = load(paths).move("000002", "review-code", "branch pushed")
    assert out.startswith("000002: code-todo → review-code-todo\n000002: noted")
    assert "branch pushed" in (paths.backlog / "20261203000002-slug.md").read_text(encoding="utf-8")
    run(paths, "entrance", "code", "top")
    with pytest.raises(queues.QueueError):
        load(paths).move("000006", "code-doing", "should not appear")
    assert "should not appear" not in (paths.backlog / "20261203000006-slug.md").read_text(encoding="utf-8")


def test_an_item_is_found_by_its_path_and_a_twin_error_names_both(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261204000002", "Twin", "job, code-todo")
    found = load(paths)
    assert found.note(str(paths.backlog / "20261204000002-slug.md"), "x").startswith("000002: noted")
    with pytest.raises(queues.QueueError, match="20261203000002, 20261204000002"):
        found.note("000002", "x")


def test_items_below_analyses_gate_are_stacked_under_its_gate_line(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261208000001", "Low one", "enh, analyse-todo", priority="low")
    write_item(paths.backlog, "20261208000002", "Low two", "enh, analyse-todo", priority="low")
    write_item(paths.backlog, "20261208000003", "Mid", "enh, analyse-todo", priority="medium")
    run(paths, "entrance", "analyse", "medium")
    chart = queues.Chart.from_queues(load(paths), "now")
    assert chart.columns[0].below == Counter(low=2, none=1)
    svg = chart.to_svg()
    assert svg.index("analyse todo: low 2 ") < svg.index("analyse todo: medium 1 ") < svg.index('class="gate"')


def test_the_left_scale_sits_just_left_of_analyse_with_no_divider_there() -> None:
    chart  = queues.Chart("now", (queues.Column("analyse", (Counter(low=3), Counter(), Counter()), None), queues.Column("code", (Counter(low=1), Counter(), Counter()), None)))
    placed = chart._placed()
    svg    = chart.to_svg()
    assert placed[0][2] == chart.left + chart.GAP and chart.left == chart.EDGE + chart.label_width + 6
    assert f'x1="{chart.left}" y1="{chart.BASE - chart.PLOT}" x2="{chart.left}" y2="{chart.BASE}"' in svg and f'x1="{placed[0][2] - 11}" y1="{chart.BASE - chart.PLOT}"' not in svg
    assert f'x1="{placed[1][2] - 11}" y1="{chart.BASE - chart.PLOT}"' in svg


def test_the_chart_draws_no_building_or_waiting_words_however_many_builds_there_are(paths: queues.Paths) -> None:
    paths.builds.write_text('{"claims": [{"item": "000001", "state": "held"}, {"item": "000002", "state": "waiting"}, {"item": "000003", "state": "waiting"}]}', encoding="utf-8")
    chart = queues.Chart.from_queues(load(paths), "now")
    svg   = chart.to_svg()
    assert 'class="build"' not in svg and ">building<" not in svg and ">waiting<" not in svg and "building: " not in svg and "waiting: " not in svg


def builds(paths: queues.Paths) -> tuple[dict[tuple[str, str], list[str]], dict[tuple[str, str], list[str]]]:
    found: tuple[dict[tuple[str, str], list[str]], dict[tuple[str, str], list[str]]] = ({}, {})
    snap = queues.Snapshot.from_queues(load(paths), "now")
    for stage in snap.stages:
        for state in queues.STATES:
            entries = [entry for entry in snap.entries(stage.states[state]) if not entry.parts]
            for kind, named in enumerate(({queues.BUILDING}, {queues.BUILD_WAIT, queues.TEST_WAIT})):
                if ids := [entry.id for entry in entries if named & set(entry.reasons)]:
                    found[kind][(stage.name, state)] = ids
    return found


def test_only_items_a_running_claim_names_count_as_building(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000009", "Same repo", "imp, arch, code-doing")
    write_item(paths.backlog, "20261203000010", "Listed", "imp, arch, test-doing")
    paths.builds.write_text('{"claims": [{"item": "000001", "state": "held", "items": ["000010"]}]}', encoding="utf-8")
    building, waiting = builds(paths)
    assert building == {("code", "doing"): ["000001"], ("test", "doing"): ["000010"]} and waiting == {}


def test_a_claim_marks_only_the_items_still_at_a_stage_a_build_belongs_to(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000009", "Switched over", "imp, arch, switch-over-done")
    write_item(paths.backlog, "20261203000010", "Installed", "imp, arch, install-done")
    write_item(paths.backlog, "20261203000011", "Testing", "imp, arch, test-doing")
    for state in ("held", "waiting"):
        paths.builds.write_text(f'{{"claims": [{{"item": "000011", "state": "{state}", "items": ["000009", "000010"]}}]}}', encoding="utf-8")
        building, waiting = builds(paths)
        marked = building or waiting
        assert marked == {("test", "doing" if state == "held" else "todo"): ["000011"]} and not (building and waiting)


def test_items_waiting_for_a_build_are_those_a_waiting_claim_names_and_never_held(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000009", "To test", "imp, macs, test-todo")
    write_item(paths.backlog, "20261203000010", "Testing", "imp, miha, test-doing")
    write_item(paths.backlog, "20261203000011", "Flagged", "imp, miha, test-todo, needs-human")
    write_item(paths.backlog, "20261203000012", "Paused", "imp, miha, code-doing, pause")
    paths.builds.write_text('{"claims": [{"item": "000002", "state": "waiting"}, {"item": "000011", "state": "waiting", "items": ["000012"]}]}', encoding="utf-8")
    building, waiting = builds(paths)
    assert building == {} and waiting == {("code", "todo"): ["000002"]}


def test_a_claim_reads_its_items_list() -> None:
    assert queues.Claim("000001", "held", ("000002",)).named == ("000001", "000002")


def test_an_item_behind_several_claims_counts_once_and_a_claim_with_no_item_counts_nothing(paths: queues.Paths) -> None:
    paths.builds.write_text('{"claims": [{"item": "000001", "state": "waiting"}, {"item": "000001", "state": "held"}, {"item": "none", "state": "held"}]}', encoding="utf-8")
    building, waiting = builds(paths)
    assert building == {("code", "doing"): ["000001"]} and waiting == {}


def test_the_small_tag_sits_after_the_kind_tags_and_before_the_repos() -> None:
    assert backlog.order_tags(["macs", "small", "ux", "code-todo", "bug"]) == ["bug", "ux", "small", "macs", "code-todo"]


def test_size_small_adds_the_tag_with_a_plan_note_and_full_removes_it(paths: queues.Paths, fake: Path) -> None:
    assert load(paths).size("000002", "small", "one repo, names the change, no wire") == "000002: small"
    assert calls(fake) == ["20261203000002 --set enh small macs code-todo"]
    assert "small: one repo, names the change, no wire" in (paths.backlog / "20261203000002-slug.md").read_text(encoding="utf-8")
    write_item(paths.backlog, "20261203000020", "Tiny", "enh, small, macs, code-todo")
    assert load(paths).size("000020", "small", "") == "000020: already small"
    assert load(paths).size("000020", "full", "") == "000020: full"
    assert calls(fake)[-1] == "20261203000020 --set enh macs code-todo"
    assert load(paths).size("000002", "full", "") == "000002: already full"


def test_size_refuses_another_size(paths: queues.Paths) -> None:
    with pytest.raises(queues.QueueError, match="small or full"):
        load(paths).size("000002", "medium", "")


def test_size_runs_from_the_command_line(paths: queues.Paths, fake: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(paths, "size", "000002", "small", "--note", "clear") == 0
    assert "000002: small" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run(paths, "size", "000002", "medium")


def test_a_small_item_wears_the_mark_in_show_next_and_the_board(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000021", "Lighter", "enh, small, macs, code-todo", priority="medium")
    loaded = load(paths)
    assert "Lighter  »" in loaded.show("code") and "Beta  »" not in loaded.show("code")
    assert "Lighter »" in loaded.next("code")
    page = queues.Board.from_queues(loaded, "now").to_html()
    assert page.count('<small class="mark">»</small>') == 1 and "small: lighter path" in page
    assert "<span><b>»</b>small: lighter path</span>" in page


def test_the_chart_leaves_a_split_parent_out_so_it_is_not_counted_twice(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000040", "Parent", "bug, arch, macs, code-todo", priority="immediate")
    write_item(paths.backlog, "20261203000041", "Kid one", "bug, macs, parent-000040, code-todo", priority="immediate")
    write_item(paths.backlog, "20261203000042", "Kid two", "bug, arch, parent-000040, code-doing", priority="immediate")
    write_item(paths.backlog, "20261203000043", "Plain", "bug, arch, code-todo", priority="immediate")
    code = next(column for column in queues.Chart.from_queues(load(paths), "now").columns if column.name == "code")
    assert code.total == 7
    assert code.counts[0]["immediate"] == 3


def test_the_board_still_lists_a_parent_marked_with_its_childrens_stages(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000040", "Parent", "bug, arch, macs, code-todo")
    write_item(paths.backlog, "20261203000041", "Kid one", "bug, macs, parent-000040, code-todo")
    write_item(paths.backlog, "20261203000042", "Kid two", "bug, arch, parent-000040, review-code-done")
    page = board_for(paths)
    assert 'id="i20261203000040"' in page and "parent: 000041 code todo, 000042 review-code done" in page
    assert "<small class=\"mark\">◆</small>" in page
    assert queues.Entry.from_json(queues.Snapshot.from_queues(load(paths), "now").items["20261203000040"].to_json()).parts


def test_show_and_the_summary_treat_a_parent_like_the_chart(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000040", "Parent", "bug, arch, macs, code-todo")
    write_item(paths.backlog, "20261203000041", "Kid one", "bug, macs, parent-000040, code-todo")
    loaded = load(paths)
    assert "000040 high      Parent  ◆" in loaded.show("code")
    code = next(line for line in queues.Snapshot.from_queues(loaded, "now").summary(Path("x")).splitlines() if line.startswith("code "))
    assert "to do 3" in code


def test_the_pick_order_is_priority_then_further_through_the_stages_then_older(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000050", "Old early", "imp, arch, design-done", priority="top")
    write_item(paths.backlog, "20261203000051", "Late", "imp, arch, test-todo", priority="top")
    write_item(paths.backlog, "20261203000052", "New early", "imp, arch, design-done", priority="top")
    write_item(paths.backlog, "20261203000053", "Low but far", "imp, arch, install-done", priority="low")
    ours   = {"000050", "000051", "000052", "000053"}
    picked = [item.id for item in sorted(load(paths).items, key=queues.sort_key) if item.id in ours]
    assert picked == ["000051", "000050", "000052", "000053"]


def test_a_threshold_file_saying_closed_is_read_as_ubermax_and_shown_as_closed(tmp_path: Path) -> None:
    path = tmp_path / "queues.toml"
    path.write_text('[install]\nopen-for = "closed"\nlimit = "none"\n', encoding="utf-8")
    control = queues.Controls.from_path(path).queues["install"]
    assert control.open_for == "ubermax" and control.gate == "closed" and control.short_gate == "closed"
    assert not control.admits("immediate") and 'open-for = "ubermax"' in control.to_toml("install")


EDITING_PBL = """#!/bin/sh
field="$1"; shift
while [ $# -gt 0 ] && [ "$1" != --set ]; do
  case "$1" in --backlog) dir="$2";; --id) id="$2";; esac
  shift
done
if [ $# -eq 0 ]; then echo "fake pbl-tools: no --set in the arguments" >&2; exit 2; fi
shift
file=$(ls "$dir"/"$id"*.md)
case "$field" in
  tags) list=$(echo "$*" | sed 's/ /, /g'); sed "s/^tags: .*/tags: [$list]/" "$file" > "$file.new";;
  status) sed "s/^status: .*/status: $*/" "$file" > "$file.new";;
esac
mv "$file.new" "$file"
"""


def test_the_fake_pbl_tools_fails_loudly_when_set_is_missing(real: None) -> None:
    done = subprocess.run(["pbl-tools", "tags", "--id", "1"], capture_output=True, text=True, timeout=10)
    assert done.returncode != 0 and "no --set" in done.stderr


@pytest.fixture
def real(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    tools = tmp_path_factory.mktemp("real-bin")
    exe   = tools / "pbl-tools"
    exe.write_text(EDITING_PBL, encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    monkeypatch.setenv("MICA_AGENT", "tester")


@pytest.fixture
def mail(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(queues, "send_mail", lambda address, subject, body, low=False: sent.append((address, subject, body)) or True)
    return sent


def tags_of(paths: queues.Paths, ident: str) -> tuple[str, ...]:
    return next(item.tags for item in load(paths).items if item.id == ident)


def switch(paths: queues.Paths, *stages: str, word: str = "notify") -> None:
    for stage in stages:
        assert run(paths, word, stage, "on") == 0


def test_start_pass_and_fail_give_the_stage_and_refuse_the_wrong_ones(paths: queues.Paths, real: None) -> None:
    write_item(paths.backlog, "20261203000030", "Reviewing", "imp, arch, review-code-todo")
    loaded = load(paths)
    assert loaded.start("000002") == "000002: code-todo → code-doing"
    assert "enh" in tags_of(paths, "000002") and "code-doing" in tags_of(paths, "000002")
    with pytest.raises(queues.QueueError, match="not at a todo: start needs it there"):
        loaded.start("000002")
    with pytest.raises(queues.QueueError, match="nothing to send back to: use pass"):
        loaded.send_back("000002")
    assert loaded.finish("000002") == "000002: code-doing → code-done"
    with pytest.raises(queues.QueueError, match="not at a doing: pass needs it there"):
        loaded.finish("000002")
    loaded.start("000030")
    assert loaded.send_back("000030", "found a bug") == "000030: review-code-doing → code-todo\n000030: noted; 20261203000030-slug.md sha=" + hashlib.sha256((paths.backlog / "20261203000030-slug.md").read_bytes()).hexdigest()[:12]
    with pytest.raises(queues.QueueError, match="no stage"):
        loaded.start("000008")


def test_the_words_work_from_the_command_line(paths: queues.Paths, real: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(paths, "start", "000002") == 0 and run(paths, "pass", "000002", "--note", "built") == 0
    write_item(paths.backlog, "20261203000031", "Reviewing", "imp, review-code-doing")
    assert run(paths, "fail", "000031") == 0
    assert "code-todo" in tags_of(paths, "000031") and "code-done" in tags_of(paths, "000002")
    assert "000002: code-todo → code-doing" in capsys.readouterr().out


def test_each_move_is_logged_with_the_way_it_was_made(paths: queues.Paths, real: None) -> None:
    loaded = load(paths)
    loaded.start("000002")
    loaded.move("000002", "review-code")
    loaded.finish("000001", by="odd")
    assert [move.by for move in queues.Moves(paths.moves).read()] == ["stage-move", "move", "odd"]
    assert queues.Move.from_json('{"time": "t", "item": "i", "from": "a", "to": "b", "who": "w"}').by == ""


def test_a_second_writer_works_on_a_fresh_read_not_the_one_it_loaded(paths: queues.Paths, real: None) -> None:
    stale = load(paths)
    write_item(paths.backlog, "20261203000002", "Beta", "enh, macs, code-doing")
    with pytest.raises(queues.QueueError, match="not at a todo"):
        stale.start("000002")


@pytest.mark.parametrize("stage, expected", [
    ("analyse", "review-analysis"), ("review-analysis", None), ("design", "review-design"), ("review-design", None), ("code", "review-code"),
    ("review-code", "build"), ("build", "test"), ("test", "review-test"), ("review-test", None), ("publish", "install"), ("install", "switch-over"), ("switch-over", None),
])
def test_the_advance_table_has_one_answer_for_each_stage(paths: queues.Paths, stage: str, expected: str | None) -> None:
    item = next(each for each in load(paths).items if each.id == "000008")
    assert queues.Queues._next_stage(item, stage) == expected


def test_a_small_item_skips_review_test(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000032", "Small", f"job, test-done, {backlog.SMALL}")
    item = next(each for each in load(paths).items if each.id == "000032")
    assert queues.Queues._next_stage(item, "test") == "publish"


def test_the_sweep_advances_each_unheld_done_one_hop_and_leaves_the_rest(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    write_item(paths.backlog, "20261203000040", "Moves on", "job, analyse-done")
    write_item(paths.backlog, "20261203000041", "Held", "job, code-done, needs-human")
    write_item(paths.backlog, "20261203000042", "Gate", "job, review-design-done")
    write_item(paths.backlog, "20261203000043", "End", "job, switch-over-done")
    write_item(paths.backlog, "20261203000044", "Small", f"job, test-done, {backlog.SMALL}")
    write_item(paths.backlog, "20261203000045", "Parent", "job, design-done")
    write_item(paths.backlog, "20261203000046", "Child", "job, design-todo, parent-000045")
    switch(paths, *queues.STAGES, word="advance")
    assert run(paths, "sweep") == 0
    assert "review-analysis-todo" in tags_of(paths, "000040") and "code-done" in tags_of(paths, "000041")
    assert "review-design-done" in tags_of(paths, "000042") and "switch-over-done" in tags_of(paths, "000043")
    assert "publish-todo" in tags_of(paths, "000044") and "design-done" in tags_of(paths, "000045")
    assert [(move.item, move.by) for move in queues.Moves(paths.moves).read() if move.target == "review-analysis-todo"] == [("20261203000040", "advance")]


def test_a_finish_moves_the_item_on_once_and_a_switch_off_moves_nothing(paths: queues.Paths, real: None) -> None:
    loaded = load(paths)
    loaded.finish("000001")
    assert "code-done" in tags_of(paths, "000001")
    switch(paths, "code", word="advance")
    assert "review-code-todo" in tags_of(paths, "000001")
    write_item(paths.backlog, "20261203000050", "Next", "job, code-doing")
    assert "000050: code-doing → code-done\n000050: code-done → review-code-todo" == load(paths).finish("000050")
    assert "review-code-todo" in tags_of(paths, "000050")


def test_a_switch_is_kept_and_read_back_and_refused_when_wrong(paths: queues.Paths, mail: list[tuple[str, str, str]]) -> None:
    assert run(paths, "notify", "code", "on") == 0
    control = load(paths).controls.queues["code"]
    assert control.notify and not control.advance and "notify = true" in control.to_toml("code")
    assert run(paths, "notify", "code", "off") == 0 and not load(paths).controls.queues["code"].notify
    with pytest.raises(queues.QueueError, match="a switch is notify or advance"):
        load(paths).set_switch("code", "notify", "maybe")
    with pytest.raises(queues.QueueError, match="a switch is notify or advance"):
        load(paths).set_switch("heavy", "notify", "on")
    assert not queues.Control().notify and not queues.Control().advance


def test_a_notice_goes_to_the_coordinator_once_for_each_item_that_may_start(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    switch(paths, "code")
    assert run(paths, "sweep") == 0 and run(paths, "sweep") == 0
    assert sorted((address, subject) for address, subject, _ in mail) == [("arch/coord-code", "000002 code: ready"), ("arch/coord-code", "000003 code: ready")]
    assert "brief its agent; the agent calls `stage-move start`" in mail[0][2] and "(immediate)" in mail[0][2]
    assert all(notice.sent for notice in queues.Notices(paths.out / "notices.jsonl").read().values())


def test_a_sent_back_item_is_told_again(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    switch(paths, "code")
    run(paths, "sweep")
    queues.Moves(paths.moves).append(queues.Move("2026-12-07T12:00:00+08:00", "20261203000002", "review-code-doing", "code-todo", "x"))
    run(paths, "sweep")
    assert [subject for _, subject, _ in mail].count("000002 code: ready") == 2


def test_a_stage_with_notify_off_sends_nothing(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    switch(paths, "design")
    run(paths, "sweep")
    assert mail == [] and not (paths.out / "notices.jsonl").exists()


def test_no_notice_for_a_held_item_a_closed_entrance_or_a_full_limit(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    assert run(paths, "limit", "code", "1") == 0
    switch(paths, "code")
    run(paths, "sweep")
    assert mail == []
    assert run(paths, "entrance", "code", "ubermax") == 0 and run(paths, "limit", "code", "none") == 0
    run(paths, "sweep")
    assert mail == []


def test_a_finish_that_frees_a_slot_sends_the_held_notice(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    run(paths, "limit", "code", "1")
    switch(paths, "code")
    assert mail == []
    out = load(paths).finish("000001")
    assert [subject for _, subject, _ in mail] == ["000003 code: ready"] and "000003: told arch/coord-code (code)" in out


def test_a_notice_waits_at_a_gate_for_its_gate_agent(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    write_item(paths.backlog, "20261203000060", "Waiting", "job, review-design-done")
    write_item(paths.backlog, "20261203000061", "Held", "job, review-design-done, pause")
    switch(paths, "review-design")
    run(paths, "sweep")
    assert [(address, subject) for address, subject, _ in mail] == [("arch/gate-design", "000060 review-design: ready")]
    assert "decide it at the gate" in mail[0][2]


def test_a_failed_mail_leaves_the_move_done_and_the_notice_owed(paths: queues.Paths, real: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    sent: list[str] = []
    monkeypatch.setattr(queues, "send_mail", lambda address, subject, body: False)
    switch(paths, "code")
    assert "mail to arch/coord-code failed; the notice is still owed" in capsys.readouterr().out
    assert len(queues.Notices(paths.out / "notices.jsonl").owed()) == 2
    monkeypatch.setattr(queues, "send_mail", lambda address, subject, body: sent.append(subject) or True)
    run(paths, "sweep")
    run(paths, "sweep")
    assert sorted(sent) == ["000002 code: ready", "000003 code: ready"] and queues.Notices(paths.out / "notices.jsonl").owed() == []


def test_a_notice_for_an_item_that_is_gone_is_skipped(paths: queues.Paths, mail: list[tuple[str, str, str]]) -> None:
    notices = queues.Notices(paths.out / "notices.jsonl")
    notices.write(queues.Notice("20269999999999", "code-todo", "", None, "arch/coord-code"))
    assert load(paths).deliver() == [] and mail == []


def test_a_notice_another_process_sent_meanwhile_is_not_sent_again(paths: queues.Paths, mail: list[tuple[str, str, str]]) -> None:
    notices = queues.Notices(paths.out / "notices.jsonl")
    owed    = queues.Notice("20261203000002", "code-todo", "", None, "arch/coord-code")
    notices.write(owed)
    notices.write(queues.Notice("20261203000002", "code-todo", "", "2026-12-07T12:00:00+08:00", "arch/coord-code"))
    assert load(paths)._deliver(notices, owed) == "" and mail == []


def test_the_recipient_map_names_a_coordinator_for_every_stage_and_never_lead_arch_or_user() -> None:
    assert set(queues.RECIPIENTS) == set(queues.STAGES) and set(queues.GATE_RECIPIENTS) == queues.GATES
    for address in (*queues.RECIPIENTS.values(), *queues.GATE_RECIPIENTS.values()):
        assert address.startswith("arch/") and "lead-arch" not in address and "leadarch" not in address and "user" not in address.lower()


def test_send_back_names_an_earlier_stage_for_each_stage_it_lists() -> None:
    assert all(queues.STAGES.index(back) < queues.STAGES.index(stage) for stage, back in queues.SEND_BACK.items())
    assert queues.SEND_BACK["review-test"] == "test"


def test_siblings_advanced_in_one_sweep_leave_the_parent_at_the_next_stage(paths: queues.Paths, real: None) -> None:
    write_item(paths.backlog, "20261203000080", "Parent", "job, code-doing")
    write_item(paths.backlog, "20261203000081", "First", "job, code-done, parent-000080")
    write_item(paths.backlog, "20261203000082", "Second", "job, code-done, parent-000080")
    switch(paths, "code", word="advance")
    assert "review-code-todo" in tags_of(paths, "000081") and "review-code-todo" in tags_of(paths, "000082")
    assert "review-code-todo" in tags_of(paths, "000080")


def test_an_owed_notice_that_is_out_of_date_is_voided_not_sent(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    switch(paths, "code")
    mail.clear()
    notices = queues.Notices(paths.out / "notices.jsonl")
    notices.write(queues.Notice("20261203000001", "code-todo", "", None, "arch/coord-code"))
    notices.write(queues.Notice("20269999999999", "code-todo", "", None, "arch/coord-code"))
    assert load(paths).deliver() == [] and mail == [] and notices.owed() == []
    assert {notice.sent for notice in notices.read().values()} >= {queues.VOID}


def test_an_owed_notice_to_an_archived_engineer_is_voided_and_the_lead_eng_told(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    notices = queues.Notices(paths.out / "notices.jsonl")
    notices.write(queues.Notice("20261203000002", "code-todo", "", None, "macs/engineer"))
    switch(paths, "code", word="pull")
    run(paths, "sweep")
    assert "macs/engineer" not in [address for address, _, _ in mail]
    assert ("macs/lead-eng", "000002 work waiting in code") in [(address, subject) for address, subject, _ in mail]
    assert notices.owed() == []


def test_a_heavy_item_tagged_doing_owes_no_ready_notice_whatever_its_claim_view(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]], monkeypatch: pytest.MonkeyPatch) -> None:
    write_item(paths.backlog, "20261203000090", "Yielded", "job, build-doing")
    monkeypatch.setattr(queues.Queues, "view_of", lambda self, item: ("build", "todo") if "build-doing" in item.tags else queues.stage_of(item.tags))
    switch(paths, "build")
    assert not [subject for _, subject, _ in mail if "000090" in subject]


def test_a_test_that_does_not_stub_the_mailer_reaches_only_the_fake_fx_macromail(paths: queues.Paths, fake_fx_macromail: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    The tester mails that reached the real outbox came from an unstubbed notify, even with the test's own PATH (send_mail also adds ~/.local/bin, where the real one is).
    """
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert queues.send_mail("arch/coord-code", "000002 work waiting in code: Beta (high)", "body")
    sent = fake_fx_macromail.read_text(encoding="utf-8")
    assert "send --address arch/coord-code" in sent and "subject: 000002 work waiting in code: Beta (high)" in sent


def test_send_mail_runs_fx_macromail_with_the_subject_and_body(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(queues, "MAIL_FAILURES", str(tmp_path / "mail-failures.log"))
    seen: dict[str, object] = {}

    def run_(command: list[str], **kwargs: object) -> object:
        seen.update(command=command, **kwargs)
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(queues.subprocess, "run", run_)
    assert queues.send_mail("arch/coord-code", "000002 code: ready", "body")
    assert seen["command"] == ["fx-macromail", "send", "--address", "arch/coord-code"] and seen["input"] == "---\nsubject: 000002 code: ready\n---\nbody\n"
    assert not (tmp_path / "mail-failures.log").exists()
    monkeypatch.setattr(queues.subprocess, "run", lambda *args, **kwargs: type("Done", (), {"returncode": 1, "stderr": "fx-microharness:\n not found", "stdout": ""})())
    assert not queues.send_mail("a", "s", "b")
    assert "to a (s): exit 1: fx-microharness: not found" in (tmp_path / "mail-failures.log").read_text(encoding="utf-8")

    def missing(*args: object, **kwargs: object) -> object:
        raise FileNotFoundError("no fx-macromail")

    monkeypatch.setattr(queues.subprocess, "run", missing)
    assert not queues.send_mail("a", "s", "b")
    assert "could not start fx-macromail: no fx-macromail" in (tmp_path / "mail-failures.log").read_text(encoding="utf-8")


def test_the_failure_log_follows_a_root_re_aimed_after_import(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # stage-move runs a copy of this module and points ROOT at arch's docs only after importing it
    monkeypatch.setattr(queues, "MAIL_FAILURES", "mail-failures.log")
    monkeypatch.setattr(queues, "ROOT", tmp_path)
    (tmp_path / "queues").mkdir()
    monkeypatch.setattr(queues.subprocess, "run", lambda *args, **kwargs: type("Done", (), {"returncode": 1, "stderr": "no harness", "stdout": ""})())
    assert not queues.send_mail("a", "s", "b")
    assert "exit 1: no harness" in (tmp_path / "queues" / "mail-failures.log").read_text(encoding="utf-8")


def test_a_log_that_cannot_be_written_does_not_hide_the_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(queues, "MAIL_FAILURES", str(tmp_path / "no-folder" / "mail-failures.log"))
    monkeypatch.setattr(queues.subprocess, "run", lambda *args, **kwargs: type("Done", (), {"returncode": 1, "stderr": "", "stdout": ""})())
    assert not queues.send_mail("a", "s", "b")


RACER = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import _queues as queues
counter = Path(sys.argv[3])
with queues.Lock(Path(sys.argv[2])):
    value = int(counter.read_text())
    time.sleep(0.05)
    counter.write_text(str(value + 1))
"""


def test_processes_contending_for_the_lock_never_lose_a_write(tmp_path: Path) -> None:
    counter = tmp_path / "counter"
    counter.write_text("0")
    script  = tmp_path / "racer.py"
    script.write_text(RACER, encoding="utf-8")
    racers  = [queues.subprocess.Popen([sys.executable, str(script), str(Path(queues.__file__).parent), str(tmp_path / "queues.lock"), str(counter)]) for _ in range(6)]
    assert [racer.wait() for racer in racers] == [0] * 6
    assert counter.read_text() == "6"


def test_a_lock_held_too_long_is_a_clear_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queues, "LOCK_WAIT", 0.1)
    path = tmp_path / "queues.lock"
    with queues.Lock(path):
        with pytest.raises(queues.QueueError, match="another move holds"), queues.Lock(path):
            pass
    with queues.Lock(path):
        assert path in queues.HELD
    assert path not in queues.HELD


def test_a_failed_lock_is_logged_and_a_quick_one_is_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queues, "LOCK_WAIT", 0.1)
    path = tmp_path / "queues.lock"
    with queues.Lock(path):
        assert not (tmp_path / queues.WAITS_FILE).exists()
        with pytest.raises(queues.QueueError), queues.Lock(path):
            pass
    assert re.search(r"failed 0\.\d\ds pid=\d+ queues.lock", (tmp_path / queues.WAITS_FILE).read_text(encoding="utf-8"))


def test_a_note_does_not_wait_for_the_queue_lock(paths: queues.Paths) -> None:
    with queues.Lock(paths.out / queues.LOCK_FILE):
        assert run(paths, "note", "000002", "while a move holds the lock") == 0
    assert "while a move holds the lock" in (paths.backlog / "20261203000002-slug.md").read_text(encoding="utf-8")


def test_an_item_edit_waits_for_another_edit(paths: queues.Paths) -> None:
    with backlog.item_lock(paths.backlog), pytest.raises(backlog.BacklogError, match="another edit holds"), backlog.item_lock(paths.backlog, wait=0.05):
        pass


def test_the_edit_lock_still_holds_when_an_item_file_is_replaced(paths: queues.Paths) -> None:
    item = paths.backlog / "20261203000002-slug.md"
    with backlog.item_lock(paths.backlog):
        temp = item.with_suffix(".tmp")
        temp.write_text(item.read_text(encoding="utf-8"), encoding="utf-8")
        os.replace(temp, item)
        with pytest.raises(backlog.BacklogError, match="another edit holds"), backlog.item_lock(paths.backlog, wait=0.05):
            pass


def test_an_edit_that_changes_nothing_starts_no_pbl_tools(paths: queues.Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []
    monkeypatch.setattr(backlog.subprocess, "run", lambda *args, **kwargs: calls.append(args))
    item = load(paths).items[0]
    backlog.set_with_pbl(paths.backlog, item, "tags", "--set", " ".join(item.tags))
    backlog.set_with_pbl(paths.backlog, item, "status", "--set", item.status)
    backlog.set_with_pbl(paths.backlog, item, "priority", "--set", item.priority)
    assert calls == []
    assert backlog._unchanged(replace_tags(item), ["tags", "--set", "-"])


def replace_tags(item: backlog.Item) -> backlog.Item:
    return dataclasses.replace(item, tags=())


def test_a_notice_that_cannot_get_the_lock_leaves_the_move_standing_and_says_so(paths: queues.Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: queues.Queues, notices: queues.Notices, notice: queues.Notice) -> None:
        raise queues.QueueError("another move holds it")

    queue = load(paths)
    queues.Notices(paths.out / queues.NOTICES_FILE).write(queues.Notice("20261203000002", "code-todo", "t", None, "arch/coord-code"))
    monkeypatch.setattr(queues.Queues, "_void", refuse)
    assert "the move went through; the notice to arch/coord-code is still owed" in "\n".join(queue.deliver())


def pull_items(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000070", "Ours", "imp, arch, code-todo", priority="medium")
    write_item(paths.backlog, "20261203000071", "Ours held", "imp, arch, code-todo, pause", priority="top")
    write_item(paths.backlog, "20261203000072", "Several", "imp, arch, miha, code-todo", priority="immediate")
    write_item(paths.backlog, "20261203000073", "Ours to review", "imp, arch, review-code-todo")


def test_arch_has_no_lead_eng_so_its_pull_notices_go_to_coord_code(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    switch(paths, "code", "review-code", word="pull")
    run(paths, "sweep")
    addresses = {address for address, _, _ in mail}
    assert "arch/lead-eng" not in addresses and "arch/coord-code" in addresses and "macs/lead-eng" in addresses


def test_a_move_into_a_pulled_stage_wakes_that_repos_lead_eng_once(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    switch(paths, "code", "review-code", word="pull")
    run(paths, "sweep")
    assert sorted((address, subject) for address, subject, _ in mail) == [
        ("arch/coord-code", "000070 code: ready"), ("arch/coord-code", "000073 review-code: ready"),
        ("macs/lead-eng", "000002 work waiting in code"), ("miha/lead-eng", "000003 work waiting in code"),
    ]
    assert "claim it with stage-move --item next" in mail[0][2]


def test_an_item_of_several_repos_is_left_to_the_coordinator_and_gets_no_wake(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    switch(paths, "code", word="pull")
    assert "000072 work waiting in code" not in [subject for _, subject, _ in mail]
    assert not any(subject.startswith("000072") for _, subject, _ in mail)
    switch(paths, "code")
    assert [(address, subject) for address, subject, _ in mail][-1] == ("arch/coord-code", "000072 code: ready")


def test_with_pull_off_no_wake_goes(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    run(paths, "sweep")
    assert mail == []


def test_pull_is_for_code_and_review_code_only(paths: queues.Paths) -> None:
    with pytest.raises(queues.QueueError, match="pull is for code and review-code only, not build"):
        load(paths).set_switch("build", "pull", "on")
    assert not queues.Control().pull


def test_a_claim_takes_the_top_item_of_the_callers_repo_and_skips_held_and_several_repo_items(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    switch(paths, "code", word="pull")
    out = load(paths).claim("arch/lead-eng", "taking it")
    assert out.startswith("000070: code-todo → code-doing\n000070: noted;") and "code-doing" in tags_of(paths, "000070")
    assert "claimed by arch/lead-eng: taking it" in "\n".join(next(item.plan for item in load(paths).items if item.id == "000070"))
    assert load(paths).claim("arch/lead-eng") == "nothing to claim"
    assert load(paths).claim("miha/lead-eng").startswith("000003: code-todo → code-doing")
    assert [move.by for move in queues.Moves(paths.moves).read()] == ["stage-move", "stage-move"]


def test_a_claim_refuses_a_wrong_role_a_wrong_code_and_pull_off(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    with pytest.raises(queues.QueueError, match="pull is off for code"):
        load(paths).claim("arch/lead-eng")
    switch(paths, "code", word="pull")
    for address in ("arch/designer", "arch/reviewer-2", "arch/engineer", "arch/engineer-2", "arch/reviewer", "nowhere/lead-eng", "arch"):
        with pytest.raises(queues.QueueError, match="can't claim"):
            load(paths).claim(address)
    assert load(paths).claim("arch/bli-000070-engineer").startswith("000070: code-todo → code-doing")
    with pytest.raises(queues.QueueError, match="pull is off for review-code"):
        load(paths).claim("arch/bli-000073-code-reviewer")


def test_lead_eng_claims_from_review_code_when_code_is_empty(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    switch(paths, "review-code", word="pull")
    assert load(paths).claim("arch/lead-eng").startswith("000073: review-code-todo → review-code-doing")


def test_a_claim_honours_the_limit(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    pull_items(paths)
    run(paths, "limit", "code", "1")
    switch(paths, "code", word="pull")
    assert load(paths).claim("arch/lead-eng") == "nothing to claim"


def test_a_claim_works_from_the_command_line(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]], capsys: pytest.CaptureFixture[str]) -> None:
    pull_items(paths)
    switch(paths, "code", word="pull")
    assert run(paths, "claim", "arch/lead-eng", "--note", "x") == 0 and run(paths, "claim", "arch/lead-eng") == 0
    out = capsys.readouterr().out
    assert "000070: code-todo → code-doing" in out and "nothing to claim" in out


# 093539: push is the user's nudge, run by lead-arch in place of a relayed mail

def test_push_tells_the_owner_again_naming_user_and_puts_the_item_first_among_its_priority(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]], capsys: pytest.CaptureFixture[str]) -> None:
    write_item(paths.backlog, "20261203000050", "Late", "job, arch, code-todo", priority="high")
    switch(paths, "code")
    run(paths, "sweep")
    mail.clear()
    assert run(paths, "push", "000050", "--note", "the user wants it today") == 0
    assert "000050: pushed at code-todo" in capsys.readouterr().out
    assert [(address, subject) for address, subject, _ in mail] == [("arch/coord-code", "000050 code: ready (the user pushed it)")]
    assert "the user pushed it" in mail[0][2]
    assert [line.split()[0] for line in load(paths).next("code").splitlines()] == ["000003", "000050", "000002"]
    assert "pushed" in tags_of(paths, "000050") and "Late  (pushed)" in load(paths).show("code")
    assert "pushed: the user wants it today" in next(item for item in load(paths).items if item.id == "000050").path.read_text(encoding="utf-8")
    assert [(move.source, move.target) for move in queues.Moves(paths.moves).read() if move.by == queues.BY_PUSH] == [("code-todo", "code-todo")]


def test_the_push_mark_clears_when_the_item_starts_and_a_doing_item_gets_none(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    assert load(paths).push("000002").startswith("000002: pushed at code-todo")
    load(paths).start("000002")
    assert "pushed" not in tags_of(paths, "000002")
    assert load(paths).push("000001").startswith("000001: pushed at code-doing")
    assert "pushed" not in tags_of(paths, "000001")


def test_push_says_why_an_item_cannot_start_yet(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    assert run(paths, "entrance", "code", "ubermax") == 0
    assert "it can't start yet: the code queue is closed" in load(paths).push("000002")


def test_push_refuses_an_item_at_no_stage_closed_or_held(paths: queues.Paths, real: None) -> None:
    for ident, why in (("000008", "at no stage"), ("000007", "at no stage"), ("000004", "held")):
        with pytest.raises(queues.QueueError, match=why):
            load(paths).push(ident)


def test_a_push_is_not_an_arrival_for_waits_or_the_idle_count(paths: queues.Paths) -> None:
    log_moves(paths, ("10:00:00", "20261203000002", "design-done", "code-todo"), ("11:00:00", "20261203000002", "code-todo", "code-todo"))
    assert load(paths).idle(datetime.fromisoformat("2026-12-07T12:00:00+08:00"))[1] == 120
    log_moves(paths, ("12:00:00", "20261203000002", "code-todo", "code-doing"))
    assert queues.Moves(paths.moves).waits()["code"] == [7200.0]


def test_an_item_tagged_all_is_no_single_repo_and_goes_to_the_coordinator_not_all_engineer(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    write_item(paths.backlog, "20261203000074", "Every repo", "imp, all, code-todo")
    switch(paths, "code", word="pull")
    assert not any(address.startswith("all/") for address, _, _ in mail)
    switch(paths, "code")
    assert ("arch/coord-code", "000074 code: ready") in [(address, subject) for address, subject, _ in mail]


def flag_move(paths: queues.Paths, item: str, who: str, by: str = "stage-move") -> None:
    queues.Moves(paths.moves).append(queues.Move("2026-12-09T10:00:00+11:00", item, "code-todo", "code-doing", who, by))


def flags(mail: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    return [each for each in mail if "has no bli- name" in each[1]]


def test_the_sweep_flags_a_numbered_role_agent_once(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    flag_move(paths, "20261203000001", "2026-12-09-100000+1100-engineer-7")
    assert run(paths, "sweep") == 0
    assert [(each[0], each[1]) for each in flags(mail)] == [("arch/coord-code", "000001 agent engineer-7 has no bli- name")]
    assert run(paths, "sweep") == 0
    assert len(flags(mail)) == 1


def test_the_sweep_does_not_flag_bli_standing_or_other_names(paths: queues.Paths, real: None, mail: list[tuple[str, str, str]]) -> None:
    for who in ("2026-12-09-100000+1100-bli-094735-engineer", "2026-12-09-100000+1100-engineer", "2026-12-09-100000+1100-coord-code", "2026-12-09-100000+1100-bli-1-engineer-7"):
        flag_move(paths, "20261203000001", who)
    flag_move(paths, "20261203000001", "2026-12-09-100000+1100-engineer-8", by="move")
    flag_move(paths, "20261203000007", "2026-12-09-100000+1100-engineer-9")
    assert run(paths, "sweep") == 0
    assert flags(mail) == []


def test_a_failed_flag_mail_is_tried_again(paths: queues.Paths, real: None, monkeypatch: pytest.MonkeyPatch) -> None:
    flag_move(paths, "20261203000001", "2026-12-09-100000+1100-engineer-7")
    monkeypatch.setattr(queues, "send_mail", lambda address, subject, body, low=False: False)
    run(paths, "sweep")
    assert not (paths.out / queues.FLAGS_FILE).exists()
    sent: list[str] = []
    monkeypatch.setattr(queues, "send_mail", lambda address, subject, body, low=False: sent.append(subject) or True)
    run(paths, "sweep")
    assert "000001 agent engineer-7 has no bli- name" in sent


def test_new_files_an_item_through_pbl_tools_and_prints_its_path(paths: queues.Paths, fake: Path, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    assert run(paths, "new", "--title", "Fresh", "--priority", "high", "--tags", "imp arch") == 0
    printed = capsys.readouterr().out.splitlines()[0]
    assert Path(printed).exists() and Path(printed).parent == paths.backlog
    [line] = fake.read_text(encoding="utf-8").splitlines()
    assert "--title Fresh --slug - --priority high --tags imp arch" in line
    capsys.readouterr()
    assert run(paths, "new", "--title", "Bare") == 0
    last = fake.read_text(encoding="utf-8").splitlines()[-1]
    assert "--priority" not in last and "--tags" not in last


def test_a_stage_is_active_unless_switched_off_and_the_switch_is_kept(paths: queues.Paths) -> None:
    assert queues.Control().active and load(paths).controls.queues["code"].active
    assert run(paths, "active", "code", "off") == 0
    control = load(paths).controls.queues["code"]
    assert not control.active and "active = false" in control.to_toml("code")
    assert run(paths, "active", "code", "on") == 0 and load(paths).controls.queues["code"].active


def test_the_last_stage_cannot_be_switched_off(paths: queues.Paths) -> None:
    with pytest.raises(queues.QueueError, match="switch-over"):
        load(paths).set_switch("switch-over", "active", "off")
    assert load(paths).set_switch("switch-over", "active", "on") == "switch-over · active on"


def plan_text(paths: queues.Paths, ident: str) -> str:
    return next(paths.backlog.glob(f"2026*{ident}-*.md")).read_text(encoding="utf-8")


def switched_off(paths: queues.Paths, *stages: str) -> None:
    for stage in stages:
        assert run(paths, "active", stage, "off") == 0


def test_a_move_ahead_into_an_off_stage_lands_in_the_next_stage_that_is_on_and_says_what_it_passed(paths: queues.Paths, real: None) -> None:
    write_item(paths.backlog, "20261203000030", "Built", "imp, review-code-done")
    switched_off(paths, "build", "test")
    assert load(paths).move("000030", "build-todo").splitlines()[0] == "000030: review-code-done → review-test-todo"
    assert "review-test-todo" in tags_of(paths, "000030")
    assert "passed through build, test (off)" in plan_text(paths, "000030")


def test_finishing_in_a_stage_switched_off_passes_the_item_on(paths: queues.Paths, real: None) -> None:
    switched_off(paths, "code")
    assert load(paths).finish("000001").splitlines()[0] == "000001: code-doing → review-code-todo"
    assert "passed through code (off)" in plan_text(paths, "000001")


def test_nothing_starts_or_is_reached_at_an_off_stage(paths: queues.Paths, real: None) -> None:
    switched_off(paths, "code")
    with pytest.raises(queues.QueueError, match="code is off: switch it on with queue-controls first"):
        load(paths).move("000006", "code-doing")
    with pytest.raises(queues.QueueError, match="code is off"):
        load(paths).move("000006", "code-done")


def test_a_send_back_walks_past_an_off_stage_and_is_refused_where_nothing_is_further_back(paths: queues.Paths, real: None) -> None:
    write_item(paths.backlog, "20261203000030", "Reviewing", "imp, review-test-doing")
    switched_off(paths, "test")
    assert load(paths).send_back("000030").splitlines()[0] == "000030: review-test-doing → code-todo"
    assert "passed through test (off)" in plan_text(paths, "000030")
    write_item(paths.backlog, "20261203000031", "Second", "imp, review-code-doing")
    switched_off(paths, "code")
    with pytest.raises(queues.QueueError, match="code is off and has nothing further back"):
        load(paths).send_back("000031")
    assert "review-code-doing" in tags_of(paths, "000031")


def test_a_move_back_to_an_off_stage_follows_the_send_back_walk(paths: queues.Paths, real: None) -> None:
    write_item(paths.backlog, "20261203000030", "Late", "imp, review-test-todo")
    switched_off(paths, "test")
    assert load(paths).move("000030", "test-todo").splitlines()[0] == "000030: review-test-todo → code-todo"


def test_turning_a_stage_off_passes_on_its_todo_and_done_items_and_leaves_its_doing(paths: queues.Paths, real: None, capsys: pytest.CaptureFixture[str]) -> None:
    write_item(paths.backlog, "20261203000030", "Finished", "imp, code-done")
    capsys.readouterr()
    switched_off(paths, "code")
    out = capsys.readouterr().out
    assert "000002: code-todo → review-code-todo" in out and "000003: code-todo → review-code-todo" in out and "000030: code-done → review-code-todo" in out
    assert "code-doing" in tags_of(paths, "000001") and "review-code-todo" in tags_of(paths, "000002")


def test_advance_lands_in_the_next_stage_that_is_on(paths: queues.Paths, real: None) -> None:
    switch(paths, "code", word="advance")
    switched_off(paths, "review-code")
    assert load(paths).finish("000001").splitlines()[:2] == ["000001: code-doing → code-done", "000001: code-done → build-todo"]


def test_a_small_item_passes_from_test_over_an_off_stage_to_the_next_one_that_is_on(paths: queues.Paths, real: None) -> None:
    write_item(paths.backlog, "20261203000030", "Small", "imp, small, test-done")
    small = next(item for item in load(paths).items if item.id == "000030")
    assert queues.following(small, "test") == "publish"
    assert queues.column_breach(small) == (queues.FREE_DONE, "publish-todo")
    assert queues.column_breach(small, off=frozenset({"publish"})) == (queues.FREE_DONE, "install-todo")


def test_a_fact_whose_target_stage_is_off_is_skipped(paths: queues.Paths, real: None) -> None:
    switched_off(paths, "review-code")
    assert load(paths).apply_facts([("000001", "code-doing", "review-code-todo", "merged")]) == ""
    assert "code-doing" in tags_of(paths, "000001")


def test_an_off_stage_starts_nothing_and_shows_off(paths: queues.Paths, real: None) -> None:
    switch(paths, "code", word="pull")
    write_item(paths.backlog, "20261203000070", "Ours", "imp, arch, code-doing", priority="medium")
    switched_off(paths, "code")
    write_item(paths.backlog, "20261203000071", "Stale", "imp, arch, code-todo", priority="medium")
    loaded = load(paths)
    assert loaded.next("code") == "code is off: nothing starts here"
    assert loaded.may_start(next(item for item in loaded.items if item.id == "000071"), "code") == "code is off: nothing starts here"
    with pytest.raises(queues.QueueError, match="code is off: nothing starts here"):
        loaded.claim("arch/lead-eng")
    assert loaded.head("code").endswith(" · off")
    assert not loaded.head("review-code").endswith(" · off")
    assert "· off" in loaded.show("code").splitlines()[0]


def test_the_sweep_passes_on_what_it_finds_in_an_off_stage_and_leaves_a_held_item(paths: queues.Paths, real: None) -> None:
    switched_off(paths, "code")
    write_item(paths.backlog, "20261203000071", "Stale", "imp, code-todo")
    write_item(paths.backlog, "20261203000072", "Done", "imp, code-done")
    write_item(paths.backlog, "20261203000073", "Held", "imp, code-done, needs-human")
    lines = load(paths).pass_over_off().splitlines()
    assert lines[0] == "000071: code-todo → review-code-todo" and "000072: code-done → review-code-todo" in lines
    assert "review-code-todo" in tags_of(paths, "000071") and "code-done" in tags_of(paths, "000073")
    assert load(paths).pass_over_off() == ""


def test_an_off_stage_is_dimmed_on_the_chart_and_marked_on_the_board_and_the_snapshot_keeps_it(paths: queues.Paths, real: None) -> None:
    switched_off(paths, "build")
    snap = queues.Snapshot.from_queues(load(paths), "now")
    assert [stage.name for stage in snap.stages if not stage.active] == ["build"]
    assert [stage.name for stage in queues.Snapshot.from_json(json.loads(json.dumps(snap.to_json()))).stages if not stage.active] == ["build"]
    old = snap.to_json()
    for stage in old["stages"]:  # type: ignore[union-attr]
        del stage["active"]
    assert all(stage.active for stage in queues.Snapshot.from_json(old).stages)
    html = queues.Board.from_snapshot(snap).to_html()
    assert '<p class="note">off · ' in html and html.count('<p class="note">off · ') == 1
    svg = queues.Chart.from_snapshot(snap).to_svg()
    assert 'class="label off">build<' in svg and 'class="entrance off">off<' in svg and svg.count('class="label off"') == 1


def test_an_active_column_draws_as_before(paths: queues.Paths) -> None:
    svg = queues.Chart("now", (queues.Column("code", (Counter(low=1), Counter(), Counter()), None),)).to_svg()
    assert ' off"' not in svg and "opacity" not in svg.replace("fill-opacity", "")


def test_advance_from_a_gate_still_stops_there_even_with_the_next_stage_off(paths: queues.Paths) -> None:
    gate = next(item for item in load(paths).items if item.id == "000001")
    assert queues.Queues._next_stage(gate, "review-design") is None
    assert queues.Queues._next_stage(gate, "design") == "review-design"


def test_a_parent_with_unfiled_repos_stays_at_its_stage_when_a_child_finishes(paths: queues.Paths, fake: Path) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "enh, scki, macs, isos, code-doing")
    write_item(paths.backlog, "20261203000021", "Kid", "enh, scki, parent-000020, code-doing")
    out = load(paths).move("000021", "switch-over-done")
    assert "000020" not in out
    assert "20261203000020 --set" not in calls(fake)


def test_least_advanced_ignores_a_gap_for_arch(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "enh, arch, macs, code-doing")
    write_item(paths.backlog, "20261203000021", "Kid", "enh, macs, parent-000020, test-todo")
    board = load(paths)
    assert board.least_advanced(board.parent_of(board.items[-1])) == ("test", "todo")


def test_a_closed_child_still_counts_as_filed(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "enh, scki, macs, code-doing")
    write_item(paths.backlog, "20261203000021", "Kid A", "enh, scki, parent-000020, switch-over-done", status="done")
    write_item(paths.backlog, "20261203000022", "Kid B", "enh, macs, parent-000020, test-todo")
    board = load(paths)
    assert board.least_advanced(board.parent_of(board.items[-1])) == ("test", "todo")


def test_the_last_child_closing_leaves_a_parent_with_unfiled_repos_open(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "enh, scki, macs, code-doing")
    write_item(paths.backlog, "20261203000021", "Kid", "enh, scki, parent-000020, switch-over-done")
    assert "000020" not in load(paths).close("000021")


def test_a_parent_tagged_all_has_no_unfiled_repo_and_follows_its_child(paths: queues.Paths) -> None:
    write_item(paths.backlog, "20261203000020", "Parent", "enh, all, code-doing")
    write_item(paths.backlog, "20261203000021", "Kid", "enh, macs, parent-000020, test-todo")
    board  = load(paths)
    parent = board.parent_of(board.items[-1])
    assert board.unfiled_repos(parent) == []
    assert board.least_advanced(parent) == ("test", "todo")
