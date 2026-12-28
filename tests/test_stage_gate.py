"""
Tests of safe-scripts/_stage_gate.py: the check that an item is at STAGE-doing
"""

from pathlib import Path

import pytest

import _stage_gate


STAMP = "20261201123456"
ITEM = "123456"


class Space:
    """
    A macrospace in tmp_path: arch folder with a backlog, a queues.toml, and a microspace inside it
    """

    def __init__(self, base: Path) -> None:
        self.base = base
        self.config = base / ".macrospace"
        self.arch = base / "arch"
        self.backlog = self.arch / "docs" / "product-backlog"
        self.queues = self.arch / "docs" / "queues"
        self.config.mkdir()
        self.backlog.mkdir(parents=True)
        self.queues.mkdir()
        (self.base / "ms").mkdir()
        (self.config / "config.toml").write_text('[queues]\nhome = "arch"\n', encoding="utf-8")

    def item(self, tags: str, stamp: str = STAMP, name: str = "title") -> Path:
        path = self.backlog / f"{stamp}-{name}.md"
        path.write_text(f"---\ntitle: x\n{tags}\n---\n", encoding="utf-8")
        return path

    def thresholds(self, text: str) -> None:
        (self.queues / "queues.toml").write_text(text, encoding="utf-8")


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Space:
    made = Space(tmp_path)
    monkeypatch.setattr(_stage_gate, "microspace_root", lambda: made.base / "ms")
    return made


def refusal(call) -> str:
    with pytest.raises(SystemExit) as caught:
        call()
    return str(caught.value)


# MARK: require_item_in_doing


def test_no_item_is_refused_and_says_none_is_allowed_only_when_it_is() -> None:
    assert "needs --item" in refusal(lambda: _stage_gate.require_item_in_doing(None, "release", "tool", allow_none=False))
    assert "(or none)" in refusal(lambda: _stage_gate.require_item_in_doing(None, "release", "tool", allow_none=True))
    assert "(or none)" not in refusal(lambda: _stage_gate.require_item_in_doing(None, "release", "tool", allow_none=False))


def test_none_passes_only_where_allowed() -> None:
    assert _stage_gate.require_item_in_doing("none", "release", "tool", allow_none=True) is None
    assert "takes no 'none' item" in refusal(lambda: _stage_gate.require_item_in_doing("none", "release", "tool", allow_none=False))


def test_an_item_that_is_not_six_digits_is_refused() -> None:
    assert "or none" in refusal(lambda: _stage_gate.require_item_in_doing("12", "release", "tool", allow_none=True))
    assert "'12'" in refusal(lambda: _stage_gate.require_item_in_doing("12", "release", "tool", allow_none=False))


def test_an_item_in_the_doing_state_of_the_stage_passes(space: Space) -> None:
    space.item("tags: [build-release-doing, other]")
    assert _stage_gate.require_item_in_doing(ITEM, "build-release", "tool", allow_none=False) is None


def test_an_item_at_another_stage_is_refused_with_the_threshold(space: Space) -> None:
    space.item("tags: [code-todo]")
    space.thresholds('[build-release]\nopen-for = "immediate"\n')
    message = refusal(lambda: _stage_gate.require_item_in_doing(ITEM, "build-release", "tool", allow_none=False))
    assert f"{ITEM} is at code-todo, not build-release-doing" in message
    assert "open for immediate only" in message


def test_an_item_with_no_stage_tag_is_said_to_have_no_stage(space: Space) -> None:
    space.item("tags: [bundle]")
    assert "is at no stage" in refusal(lambda: _stage_gate.require_item_in_doing(ITEM, "release", "tool", allow_none=False))


# MARK: queues_home


def test_home_comes_from_the_config(tmp_path: Path) -> None:
    (tmp_path / ".macrospace").mkdir()
    (tmp_path / ".macrospace" / "config.toml").write_text('[queues]\nhome = "arch"\n', encoding="utf-8")
    assert _stage_gate.queues_home(tmp_path) == tmp_path / "arch"


def test_the_local_config_wins(tmp_path: Path) -> None:
    (tmp_path / ".macrospace").mkdir()
    (tmp_path / ".macrospace" / "config.toml").write_text('[queues]\nhome = "arch"\n', encoding="utf-8")
    (tmp_path / ".macrospace" / "config.local.toml").write_text('[queues]\nhome = "wow"\n', encoding="utf-8")
    assert _stage_gate.queues_home(tmp_path) == tmp_path / "wow"


@pytest.mark.parametrize("text", ["", "[queues]\n", '[queues]\nhome = ""\n', "[queues]\nhome = 3\n", "queues = 3\n"])
def test_a_config_with_no_usable_home_is_refused(tmp_path: Path, text: str) -> None:
    (tmp_path / ".macrospace").mkdir()
    (tmp_path / ".macrospace" / "config.toml").write_text(text, encoding="utf-8")
    assert "[queues] home is not set" in refusal(lambda: _stage_gate.queues_home(tmp_path))


def test_no_config_at_all_is_refused(tmp_path: Path) -> None:
    (tmp_path / ".macrospace").mkdir()
    assert "[queues] home is not set" in refusal(lambda: _stage_gate.queues_home(tmp_path))


def test_a_local_config_with_no_home_falls_through_to_the_shared_one(tmp_path: Path) -> None:
    (tmp_path / ".macrospace").mkdir()
    (tmp_path / ".macrospace" / "config.local.toml").write_text("[other]\n", encoding="utf-8")
    (tmp_path / ".macrospace" / "config.toml").write_text('[queues]\nhome = "arch"\n', encoding="utf-8")
    assert _stage_gate.queues_home(tmp_path) == tmp_path / "arch"


@pytest.mark.parametrize("kind", ["broken toml", "not utf-8", "a folder"])
def test_an_unreadable_config_is_refused(tmp_path: Path, kind: str) -> None:
    (tmp_path / ".macrospace").mkdir()
    path = tmp_path / ".macrospace" / "config.toml"
    if kind == "broken toml":
        path.write_text("[", encoding="utf-8")
    elif kind == "not utf-8":
        path.write_bytes(b"\xff\xfe")
    else:
        path.mkdir()
    assert "cannot read" in refusal(lambda: _stage_gate.queues_home(tmp_path))


# MARK: arch_folder


def test_the_arch_folder_is_found_above_the_microspace(space: Space) -> None:
    assert _stage_gate.arch_folder() == space.arch


def test_no_macrospace_above_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_stage_gate, "microspace_root", lambda: tmp_path / "nowhere")
    monkeypatch.setattr(Path, "is_dir", lambda self: False)
    assert "no macrospace above" in refusal(_stage_gate.arch_folder)


def test_a_missing_backlog_folder_is_refused(space: Space) -> None:
    space.backlog.rmdir()
    assert "must be a real folder" in refusal(_stage_gate.arch_folder)


def test_a_linked_arch_folder_is_refused(space: Space, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    space.arch.rename(elsewhere)
    space.arch.symlink_to(elsewhere)
    assert "must be a real folder" in refusal(_stage_gate.arch_folder)


# MARK: item_tags


def test_the_tags_of_an_item_are_listed(space: Space) -> None:
    space.item("tags: [a,  b , ,c]")
    assert _stage_gate.item_tags(space.backlog, ITEM) == ["a", "b", "c"]


def test_an_empty_tag_list_is_empty(space: Space) -> None:
    space.item("tags: []")
    assert _stage_gate.item_tags(space.backlog, ITEM) == []


@pytest.mark.parametrize("stamps", [[], [STAMP, "20261202123456"]])
def test_an_item_that_matches_none_or_many_is_refused(space: Space, stamps: list[str]) -> None:
    for each in stamps:
        space.item("tags: [a]", stamp=each)
    assert "not one" in refusal(lambda: _stage_gate.item_tags(space.backlog, ITEM))


def test_a_file_whose_name_is_not_a_stamp_is_not_an_item(space: Space) -> None:
    (space.backlog / "notes-123456.md").write_text("tags: [a]\n", encoding="utf-8")
    (space.backlog / "123456.md").write_text("tags: [a]\n", encoding="utf-8")
    assert "matches 0 backlog items" in refusal(lambda: _stage_gate.item_tags(space.backlog, ITEM))


def test_a_linked_item_is_refused(space: Space, tmp_path: Path) -> None:
    real = tmp_path / "real.md"
    real.write_text("tags: [a]\n", encoding="utf-8")
    (space.backlog / f"{STAMP}-title.md").symlink_to(real)
    assert "not a link" in refusal(lambda: _stage_gate.item_tags(space.backlog, ITEM))


def test_an_item_with_no_tags_line_is_refused(space: Space) -> None:
    space.item("title: nothing")
    assert "has no tags line" in refusal(lambda: _stage_gate.item_tags(space.backlog, ITEM))


# MARK: threshold


@pytest.mark.parametrize(
    "value, words",
    [
        ("none", "open to every priority"),
        ("ubermax", "closed"),
        ("immediate", "open for immediate only"),
        ("high", "open for high and above"),
    ],
)
def test_the_threshold_is_put_in_words(space: Space, value: str, words: str) -> None:
    space.thresholds(f'[test]\nopen-for = "{value}"\n')
    assert _stage_gate.threshold(space.arch, "test") == words


def test_a_stage_with_no_open_for_is_open_to_every_priority(space: Space) -> None:
    space.thresholds("[test]\n")
    assert _stage_gate.threshold(space.arch, "test") == "open to every priority"


@pytest.mark.parametrize("text", [None, "[other]\n", "["])
def test_an_unreadable_or_incomplete_queues_file_gives_the_unknown_words(space: Space, text: str | None) -> None:
    if text is not None:
        space.thresholds(text)
    assert "unknown threshold" in _stage_gate.threshold(space.arch, "test")
