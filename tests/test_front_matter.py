"""
Every curated script's front matter parses as MICA parses it (PyYAML safe_load semantics), so none is skipped
"""

import re

from pathlib import Path

import pytest
import yaml


REPO    = Path(__file__).parent.parent
SCRIPTS = sorted(p for d in ("safe-scripts", "unsafe-scripts") for p in (REPO / d).glob("*.py") if not p.name.startswith("_"))

# fx-microprotocol's scripts.rs: a marker line is "---" behind comment characters; each block line loses one prefix
MARKER = re.compile(r"^\s*[#/ ]*---\s*$")
PREFIX = re.compile(r"^\s*[#/]+[ \t]?")


def front_matter(path: Path) -> str:
    lines  = path.read_text(encoding="utf-8").splitlines()
    starts = [i for i, line in enumerate(lines) if MARKER.match(line)]
    assert len(starts) >= 2, f"{path.name} has no front matter block"
    return "\n".join(PREFIX.sub("", line, count=1) for line in lines[starts[0] + 1 : starts[1]])


def test_there_are_scripts_to_check() -> None:
    assert SCRIPTS


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_front_matter_is_valid_yaml_with_a_description_and_args(path: Path) -> None:
    meta = yaml.safe_load(front_matter(path))

    assert isinstance(meta, dict), f"{path.name}: front matter is not a mapping"
    assert isinstance(meta.get("description"), str) and meta["description"].strip()
    assert isinstance(meta.get("args"), list)

    for arg in meta["args"]:
        assert isinstance(arg, dict) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", arg.get("name", "")), arg
        assert isinstance(arg.get("description"), str), arg

    for key in ("stdout", "stdin"):
        assert key not in meta or isinstance(meta[key], str), f"{path.name}: {key} is not a string"


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_no_script_uses_the_report_key_because_the_reported_tier_does_that_job(path: Path) -> None:
    assert "report" not in yaml.safe_load(front_matter(path))


STAYS = {
    "rules":          {"tool-policy-rules.md"},
    "safe-scripts":   {"_git.py", "_links.py", "_repo_config.py", "_run_argv.py", "_stage_gate.py", "cache-report.py"},
    "unsafe-scripts": {"mail-archive.py", "mail-check.py", "mail-keep.py", "mail-read.py", "mail-reply.py", "mail-send.py"},
}
SKILLS_STAY = {"fx-agents-config", "fx-agents-install", "fx-agents-migrate", "fx-agents-start", "fx-macromail-micro-skill"}


def files_under(folder: str) -> set[str]:
    return {str(p.relative_to(REPO / folder)) for p in (REPO / folder).rglob("*") if p.is_file() and p.name != ".gitkeep" and "__pycache__" not in p.parts}


@pytest.mark.parametrize("folder", sorted(STAYS))
def test_only_the_files_that_stay_in_misk_are_in_its_folders(folder: str) -> None:
    assert files_under(folder) == STAYS[folder]


def test_only_the_skills_that_stay_in_misk_are_here() -> None:
    assert {p.name for p in (REPO / "skills").iterdir() if p.is_dir()} == SKILLS_STAY


@pytest.mark.parametrize("folder", ["roles", "reported-scripts", "local-reported-scripts"])
def test_the_folders_that_moved_to_fx_agentic_wow_hold_no_file(folder: str) -> None:
    assert not (REPO / folder).exists() or not files_under(folder)


def test_no_tool_name_is_curated_in_two_tiers() -> None:
    names = [path.name for path in SCRIPTS]

    assert sorted(name for name in set(names) if names.count(name) > 1) == []
