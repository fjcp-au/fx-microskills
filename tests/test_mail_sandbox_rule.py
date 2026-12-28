"""
154105 misk-1: the mail tools always run sandboxed, and nothing suggests an unsandboxed retry
"""

import pytest
import yaml

from test_front_matter import REPO, front_matter


MAIL = ("mail-send", "mail-reply", "mail-read", "mail-check", "mail-archive", "mail-keep")


def meta(name: str) -> dict:
    return yaml.safe_load(front_matter(REPO / "unsafe-scripts" / f"{name}.py"))


@pytest.mark.parametrize("name", MAIL)
def test_each_mail_tool_says_to_run_sandboxed_and_what_to_do_instead(name: str) -> None:
    text = meta(name)["description"]

    assert "Run it sandboxed" in text
    assert "fx-macromail through run-shell" in text and "tell the human" in text


@pytest.mark.parametrize("name", MAIL)
def test_each_mail_tool_has_a_denied_hint_without_an_unsandboxed_retry(name: str) -> None:
    hint = meta(name)["denied-hint"]

    assert "Don't retry unsandboxed" in hint
    assert "fx-macromail through run-shell" in hint and "tell the human" in hint
    assert "started before an fx-microskills install" in hint
    assert "unsandboxed: true" not in hint


def test_the_rule_names_every_mail_tool_in_the_sandbox_section() -> None:
    text    = (REPO / "rules" / "tool-policy-rules.md").read_text(encoding="utf-8")
    section = text.split("## The sandbox and its escape hatch")[1].split("\n## ")[0]

    assert all(f"`{name}`" in section for name in MAIL)
    assert "never pass `unsandboxed`" in section
    assert "`fx-macromail` through `run-shell`" in section
    assert "tell the human" in section


def test_the_rule_adds_no_new_section() -> None:
    text = (REPO / "rules" / "tool-policy-rules.md").read_text(encoding="utf-8")

    assert "mail" not in "".join(line for line in text.splitlines() if line.startswith("## ")).lower()


def test_the_mail_skill_points_to_the_rule() -> None:
    text = (REPO / "skills" / "fx-macromail-micro-skill" / "SKILL.md").read_text(encoding="utf-8")

    assert "never pass `unsandboxed`" in text and "tool-policy-rules" in text
