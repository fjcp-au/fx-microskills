"""
What the mail scripts and _stage_gate.py share from the git helpers: the microspace root and the true/false argument type

The rest of the git helpers moved to fx-agentic-wow (063610); the last commit holding them is in README.md
"""

import os

from argparse import ArgumentTypeError
from pathlib  import Path


def microspace_root() -> Path:
    try:
        return Path(os.environ["MICA_MICROSPACE_ROOT"])
    except KeyError:
        raise SystemExit(
            "ERROR: MICA_MICROSPACE_ROOT is not set; run this script through MICA, "
            "or set it to the repo's root directory when running it by hand"
        ) from None


def boolean_arg(raw: str) -> bool:
    """
    An argparse type for a boolean argument, which MICA passes as true or false
    """
    match raw:
        case "true":  return True
        case "false": return False
        case _:       raise ArgumentTypeError(f"expected true or false, got {raw!r}")
