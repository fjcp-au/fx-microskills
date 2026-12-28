"""
Fixtures for testing the scripts in-process
"""

import os
import runpy
import sys

from collections.abc import Callable
from pathlib         import Path

import pytest


SCRIPTS_DIR  = Path(__file__).parent.parent / "safe-scripts"
UNSAFE_DIR   = Path(__file__).parent.parent / "unsafe-scripts"

sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.append(str(UNSAFE_DIR))

type ExitCode  = int
type RunScript = Callable[..., ExitCode]

CLT = "/Library/Developer/CommandLineTools"


@pytest.fixture(autouse=True)
def developer_dir_for_apple_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    102339: in the sandbox /usr/bin/git (Apple's shim) starts xcodebuild on every call, about 3 s,
    unless DEVELOPER_DIR names the Command Line Tools.
    """
    if os.path.isdir(CLT):
        monkeypatch.setenv("DEVELOPER_DIR", CLT)


@pytest.fixture(autouse=True)
def no_ambient_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    # 015748: the role check reads the caller from MICA_AGENT, so a run inside an item agent must not leak in
    monkeypatch.delenv("MICA_AGENT", raising=False)


@pytest.fixture(autouse=True)
def no_cargo_target_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    The scripts honor a CARGO_TARGET_DIR of the environment as cargo does, so no test starts with the machine's
    """
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)


@pytest.fixture
def run_script(monkeypatch: pytest.MonkeyPatch) -> RunScript:
    def run(name: str, **flags: str) -> ExitCode:
        path = next(p for d in (SCRIPTS_DIR, UNSAFE_DIR) if (p := d / f"{name}.py").exists())
        argv = [str(path), *(token for key, value in flags.items() for token in (f"--{key}", value))]
        monkeypatch.setattr(sys, "argv", argv)

        try:
            runpy.run_path(str(path), run_name="__main__")
        except SystemExit as e:
            match e.code:
                case None:      return 0
                case int(code): return code
                case message:
                    print(message, file=sys.stderr)
                    return 1

        raise AssertionError(f"{name} returned without raising SystemExit")

    return run
