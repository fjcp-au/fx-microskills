"""
No script folder holds a link, and each script that imports a shared helper finds it the way MICA runs it
"""

import subprocess
import sys

from pathlib import Path

import pytest


REPO    = Path(__file__).parent.parent
FOLDERS = ("safe-scripts", "unsafe-scripts")
HELPERS = ("_git", "_links", "_repo_config")

# the toolbox's runner: isolated mode, only the script's own directory appended to sys.path; the script is imported, not run
RUNNER = "import os, runpy, sys\nscript = sys.argv.pop(1)\nsys.path.append(os.path.dirname(os.path.realpath(script)))\nrunpy.run_path(script, run_name='not_main')\n"

SCRIPTS = sorted(
    path
    for folder in FOLDERS[1:]
    for path in (REPO / folder).glob("*.py")
    if any(f"from {helper} " in path.read_text(encoding="utf-8") for helper in HELPERS)
)


def test_no_file_in_a_script_folder_is_a_link() -> None:
    links = [path for folder in FOLDERS for path in (REPO / folder).rglob("*") if path.is_symlink()]

    assert links == []


def test_there_are_scripts_to_check() -> None:
    assert len(SCRIPTS) >= 3


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: f"{path.parent.name}/{path.name}")
def test_a_script_finds_its_helpers_outside_conftests_path(script: Path, tmp_path: Path) -> None:
    result = subprocess.run([sys.executable, "-I", "-c", RUNNER, str(script)], cwd=tmp_path, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
