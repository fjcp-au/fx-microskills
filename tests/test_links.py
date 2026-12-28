from pathlib import Path

import pytest

from _links import LinkError, cargo_target, walk


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "repo" / "tmp" / "target").mkdir(parents=True)
    return tmp_path / "repo"


def test_a_plain_path_resolves_below_the_real_root(root: Path) -> None:
    assert walk(root, "tmp/target") == root.resolve() / "tmp" / "target"


def test_a_path_that_does_not_exist_yet_resolves_too(root: Path) -> None:
    assert walk(root, "tmp/new/deeper") == root.resolve() / "tmp" / "new" / "deeper"


def test_a_dot_component_is_ignored(root: Path) -> None:
    assert walk(root, "./tmp/./target") == root.resolve() / "tmp" / "target"


def test_the_root_may_be_reached_through_a_link(root: Path, tmp_path: Path) -> None:
    (tmp_path / "front").symlink_to(root)

    assert walk(tmp_path / "front", "tmp") == root.resolve() / "tmp"


@pytest.mark.parametrize("outside", [False, True])
def test_a_linked_directory_is_refused_whether_it_leads_out_or_stays_in(root: Path, tmp_path: Path, outside: bool) -> None:
    (root / "docs").mkdir()
    (root / "tmp" / "target").rmdir()
    (root / "tmp" / "target").symlink_to(tmp_path if outside else root / "docs")

    with pytest.raises(LinkError, match=r"tmp/target is a link"):
        walk(root, "tmp/target")


def test_a_link_at_the_first_component_is_refused(root: Path) -> None:
    (root / "docs").mkdir()
    (root / "tmp" / "target").rmdir()
    (root / "tmp").rmdir()
    (root / "tmp").symlink_to(root / "docs")

    with pytest.raises(LinkError, match=r"repo/tmp is a link"):
        walk(root, "tmp/target/more")


def test_a_dangling_link_is_refused(root: Path, tmp_path: Path) -> None:
    (root / "tmp" / "target").rmdir()
    (root / "tmp" / "target").symlink_to(tmp_path / "nowhere")

    with pytest.raises(LinkError, match="is a link"):
        walk(root, "tmp/target")


def test_a_file_where_a_directory_belongs_is_not_a_link(root: Path) -> None:
    (root / "tmp" / "target").rmdir()
    (root / "tmp" / "target").write_text("x", encoding="utf-8")

    assert walk(root, "tmp/target/deeper") == root.resolve() / "tmp" / "target" / "deeper"


@pytest.mark.parametrize("relative", ["../elsewhere", "tmp/../tmp", "/etc"])
def test_a_path_that_is_not_below_the_repo_is_refused(root: Path, relative: str) -> None:
    with pytest.raises(LinkError, match="is not a path below the repo"):
        walk(root, relative)


def test_the_cargo_target_is_none_without_a_config_or_a_default(root: Path) -> None:
    assert cargo_target(root) is None


def test_the_default_is_used_without_a_config(root: Path) -> None:
    assert cargo_target(root, default="target") == root.resolve() / "target"


@pytest.mark.parametrize("name", ["config.toml", "config"])
def test_the_configured_target_beats_the_default(root: Path, name: str) -> None:
    (root / ".cargo").mkdir()
    (root / ".cargo" / name).write_text('[build]\ntarget-dir = "tmp/target"\n', encoding="utf-8")

    assert cargo_target(root, default="target") == root.resolve() / "tmp" / "target"


@pytest.mark.parametrize("text", ["[build]\ntarget-dir = 3\n", "not toml [", "[build]\n"])
def test_an_unusable_config_falls_back_to_the_default(root: Path, text: str) -> None:
    (root / ".cargo").mkdir()
    (root / ".cargo" / "config.toml").write_text(text, encoding="utf-8")

    assert cargo_target(root, default="target") == root.resolve() / "target"


def test_an_absolute_target_inside_the_repo_is_walked(root: Path) -> None:
    (root / ".cargo").mkdir()
    (root / ".cargo" / "config.toml").write_text(f'[build]\ntarget-dir = "{root.resolve() / "tmp" / "target"}"\n', encoding="utf-8")

    assert cargo_target(root) == root.resolve() / "tmp" / "target"


def test_an_absolute_target_outside_the_repo_is_left_alone(root: Path, tmp_path: Path) -> None:
    (root / ".cargo").mkdir()
    (root / ".cargo" / "config.toml").write_text(f'[build]\ntarget-dir = "{tmp_path / "elsewhere"}"\n', encoding="utf-8")

    assert cargo_target(root, default="target") is None


def test_a_linked_target_is_refused(root: Path, tmp_path: Path) -> None:
    (root / "target").symlink_to(tmp_path)

    with pytest.raises(LinkError, match="repo/target is a link"):
        cargo_target(root, default="target")


def test_the_environment_beats_the_config_as_it_does_in_cargo(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / ".cargo").mkdir()
    (root / ".cargo" / "config.toml").write_text('[build]\ntarget-dir = "tmp/target"\n', encoding="utf-8")
    monkeypatch.setenv("CARGO_TARGET_DIR", "out/env")

    assert cargo_target(root, default="target") == root.resolve() / "out" / "env"


def test_an_empty_environment_value_is_no_value(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CARGO_TARGET_DIR", "")

    assert cargo_target(root, default="target") == root.resolve() / "target"


def test_a_linked_target_from_the_environment_is_refused(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "out").symlink_to(tmp_path)
    monkeypatch.setenv("CARGO_TARGET_DIR", "out/env")

    with pytest.raises(LinkError, match="repo/out is a link"):
        cargo_target(root)


def test_a_target_from_the_environment_outside_the_repo_is_left_alone(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CARGO_TARGET_DIR", str(tmp_path / "shared"))

    assert cargo_target(root, default="target") is None
