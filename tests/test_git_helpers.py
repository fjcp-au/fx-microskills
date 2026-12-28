from argparse import ArgumentTypeError
from pathlib  import Path

import pytest

import _git


def test_microspace_root_unset_gives_a_helpful_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MICA_MICROSPACE_ROOT", raising=False)

    with pytest.raises(SystemExit, match="MICA_MICROSPACE_ROOT is not set"):
        _git.microspace_root()


def test_microspace_root_is_the_variable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MICA_MICROSPACE_ROOT", str(tmp_path))

    assert _git.microspace_root() == tmp_path


def test_boolean_arg() -> None:
    assert _git.boolean_arg("true") is True
    assert _git.boolean_arg("false") is False

    with pytest.raises(ArgumentTypeError, match="expected true or false"):
        _git.boolean_arg("yes")
