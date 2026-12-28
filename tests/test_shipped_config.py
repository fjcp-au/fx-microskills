"""
Checks of the shipped config files against the installed fx-microharness (they run at build-test, once its release is installed)
"""

import importlib.util
import re
import shutil
import subprocess

from pathlib import Path

import pytest

ROOT:     Path          = Path(__file__).resolve().parent.parent
INSTALL:  Path          = ROOT / "skills" / "fx-agents-install" / "fx-agents-install.py"
REFERENCE: Path         = ROOT / "skills" / "fx-agents-config" / "config-reference.md"
OLDEST:   tuple[int, ...] = (3, 116, 0)
VERSION:  re.Pattern[str] = re.compile(r"(\d+)\.(\d+)\.(\d+)")
OLDEST_TEXT: str        = ".".join(map(str, OLDEST))


def harness() -> str:
    if not (found := shutil.which("fx-microharness")):
        pytest.fail(f"fx-microharness is not installed: install miha {OLDEST_TEXT} or later before this runs")
    return found


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([harness(), *args], capture_output=True, text=True, timeout=60)


def test_the_installed_fx_microharness_is_new_enough() -> None:
    said = run("--version").stdout
    found = VERSION.search(said)

    assert found and tuple(int(n) for n in found.groups()) >= OLDEST, f"installed {said.strip()!r}: --check --defaults and --reference --defaults need {OLDEST_TEXT} or later"


@pytest.mark.parametrize("name", ["microspace.toml"])
def test_the_shipped_defaults_load_as_tier_1(name: str) -> None:
    done = run("--check", "--defaults", str(ROOT / name))

    assert done.returncode == 0, done.stdout + done.stderr


def test_the_config_links_are_the_ones_fx_microharness_declares() -> None:
    spec = importlib.util.spec_from_file_location("fx_agents_install", INSTALL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    said = run("--check").stdout
    line = next((l for l in said.splitlines() if l.startswith("installer links:")), None)

    assert line, f"--check prints no 'installer links:' line:\n{said}"
    assert set(line.removeprefix("installer links:").split()) - set(module.RETIRED_LINKS) == set(module.CONFIG_LINKS)


def test_the_config_reference_is_what_fx_microharness_prints() -> None:
    done = run("--reference", "--defaults", str(ROOT / "microspace.toml"))

    assert done.returncode == 0, done.stderr
    assert REFERENCE.read_text(encoding="utf-8") == done.stdout, f"regenerate it: fx-microharness --reference --defaults microspace.toml > {REFERENCE.relative_to(ROOT)}"
