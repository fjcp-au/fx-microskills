"""
The tool block stays short (161916): short `when` lines, each distinct
"""

import yaml

from test_front_matter import SCRIPTS, front_matter


WHEN_MAX            = 90


def meta(name: str) -> dict:
    path = next(each for each in SCRIPTS if each.name == name)
    return yaml.safe_load(front_matter(path))


def test_every_when_line_is_short() -> None:
    long = {each.name: len(when) for each in SCRIPTS if len(when := yaml.safe_load(front_matter(each))["when"]) > WHEN_MAX}

    assert not long


def test_every_when_line_is_distinct() -> None:
    lines = [yaml.safe_load(front_matter(each))["when"] for each in SCRIPTS]

    assert all(each and each.strip() for each in lines)
    assert len(lines) == len(set(lines))

