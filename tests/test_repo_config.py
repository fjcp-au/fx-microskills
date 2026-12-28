import os

from pathlib import Path

import pytest

from _repo_config import REQUIRED, boolean, file_names, load_config, one_of, percentage, text, texts


RULES = {
    "floor":  (percentage,        95),
    "name":   (text,              REQUIRED),
    "tags":   (texts,             []),
    "mode":   (one_of("a", "b"),  "a"),
    "flag":   (boolean,           False),
}


def write(root: Path, content: str) -> None:
    (root / ".microspace").mkdir(exist_ok=True)
    (root / ".microspace" / "probe.toml").write_text(content, encoding="utf-8")


def test_the_values_given_replace_the_defaults(tmp_path: Path) -> None:
    write(tmp_path, 'floor = 0\nname = "x"\ntags = ["t", "u"]\nmode = "b"\nflag = true\n')

    assert load_config(tmp_path, "probe", RULES) == {"floor": 0, "name": "x", "tags": ["t", "u"], "mode": "b", "flag": True}


def test_the_keys_left_out_take_their_defaults(tmp_path: Path) -> None:
    write(tmp_path, 'name = "x"\n')

    assert load_config(tmp_path, "probe", RULES) == {"floor": 95, "name": "x", "tags": [], "mode": "a", "flag": False}


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("",                              "probe.toml needs name"),
        ('name = "x"\nsurprise = 1\n',    "has keys probe doesn't know: surprise; it knows floor, name, tags, mode, flag"),
        ('name = "x"\nfloor = true\n',    "floor must be a whole number from 0 to 100"),
        ('name = "x"\nfloor = 1.5\n',     "floor must be a whole number from 0 to 100"),
        ('name = ""\n',                   "name must be a non-empty string"),
        ('name = "x"\ntags = [1]\n',      "tags must be a list of non-empty strings"),
        ('name = "x"\nmode = "c"\n',      "mode must be one of a, b"),
        ('name = "x"\nflag = "yes"\n',    "flag must be true or false"),
        ("name = \n",                     "is not valid TOML"),
    ],
)
def test_a_wrong_config_exits_with_a_plain_message(tmp_path: Path, content: str, message: str) -> None:
    write(tmp_path, content)

    with pytest.raises(SystemExit) as stopped:
        load_config(tmp_path, "probe", RULES)

    assert str(stopped.value).startswith("ERROR: ")
    assert message in str(stopped.value)


def test_a_missing_config_says_which_file_and_who_reads_it(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stopped:
        load_config(tmp_path, "probe", RULES)

    assert str(stopped.value) == f"ERROR: {tmp_path / '.microspace' / 'probe.toml'} is missing; probe reads this repo's facts from it"


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads anything")
def test_an_unreadable_config_says_so(tmp_path: Path) -> None:
    write(tmp_path, 'name = "x"\n')
    path = tmp_path / ".microspace" / "probe.toml"
    path.chmod(0)

    try:
        with pytest.raises(SystemExit) as stopped:
            load_config(tmp_path, "probe", RULES)
    finally:
        path.chmod(0o644)

    assert f"ERROR: {path} can't be read" in str(stopped.value)


@pytest.mark.parametrize("name", ["a/b", "a\\b", ".", ".."])
def test_file_names_refuse_anything_that_could_leave_the_directory(name: str) -> None:
    with pytest.raises(ValueError, match="must be plain file names"):
        file_names([name])


def test_file_names_pass_plain_names_through() -> None:
    assert file_names(["a.toml", "b"]) == ["a.toml", "b"]
