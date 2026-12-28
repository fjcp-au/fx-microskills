#!/usr/bin/env python3

"""
Starts FXMacroscope from last known good, the copy of the suite kept beside production, once each of its programs can read your data.
Standard library only, and Python 3.9 (the Mac's own): it is copied into last known good as `launch`, and finds its folder from where it is.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from datetime import datetime, timezone
from pathlib  import Path


APP:        str            = "FXMacroscope"
CHECK_DATA: str            = "--check-data"
LIMIT:      int            = 60
LACKS_FLAG: re.Pattern[str] = re.compile(r"unexpected argument|unrecognized arguments|unknown (?:option|argument)|no such option", re.IGNORECASE)
LAUNCHED:   str            = "launcher-started"


def main(home: Path | None = None, state: Path | None = None) -> int:
    home  = home  or Path.home()
    state = state or Path(os.environ.get("XDG_STATE_HOME") or home / ".local" / "state") / "fx-agents"
    root  = Path(__file__).resolve().parent
    app   = root / "Applications" / f"{APP}.app"

    try:
        busy = running(home / "Applications" / f"{APP}.app")
    except OSError:
        print(f"not starting: could not tell whether {APP} is running", file=sys.stderr)
        return 1
    if busy:
        print(f"{APP} is running from production: quit it, then run {Path(sys.argv[0]).name} again", file=sys.stderr)
        return 1
    if not app.is_dir():
        print(f"{app} isn't there: last known good has no {APP}", file=sys.stderr)
        return 1

    unreadable, unchecked = check_data(root)
    if unreadable:
        print("not starting: last known good can't read your data:\n  " + "\n  ".join(unreadable), file=sys.stderr)
        return 1
    if unchecked:
        print(f"not checked against your data (no {CHECK_DATA} yet): {', '.join(unchecked)}")

    if not start(app):
        print(f"couldn't start {app}", file=sys.stderr)
        return 1
    record(state)
    print(f"started {APP} from {root}; the switch takes effect once {APP} is quit and started this way (to go back, quit it and open it as usual)")
    return 0


def start(app: Path) -> bool:
    """
    By the app's own path, with the caller's environment as it is: nothing is set
    """
    return subprocess.run(["/usr/bin/open", str(app)], check=False).returncode == 0


def running(app: Path) -> bool:
    """
    Whether the app runs; -a, or pgrep leaves out its callers' parents (every agent runs under FXMacroscope); OSError when it can't tell (exit 2 or more)
    """
    done = subprocess.run(["pgrep", "-a", "-f", f"{app}/Contents/MacOS/"], check=False, capture_output=True)
    if done.returncode >= 2:
        raise OSError(f"pgrep exited {done.returncode}")
    return done.returncode == 0


def programs(root: Path) -> list[Path]:
    own = [p for p in (root / "bin").iterdir() if p.is_file() and not p.is_symlink()] if (root / "bin").is_dir() else []
    uvs = list((root / "uv" / "bin").iterdir()) if (root / "uv" / "bin").is_dir() else []
    return sorted([*own, *uvs])


def check_data(root: Path) -> tuple[list[str], list[str]]:
    """
    What each program says of the real data (never changing it): the reasons it can't read it, and the programs with no check yet
    """
    unreadable, unchecked = [], []

    for program in programs(root):
        if not program.exists():
            unchecked.append(f"{program.name} (nothing behind it)")
            continue
        try:
            done = subprocess.run([str(program), CHECK_DATA], check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=LIMIT)
        except (OSError, subprocess.TimeoutExpired):
            unreadable.append(f"{program.name} wouldn't run, or took over {LIMIT} seconds")
            continue
        if done.returncode == 0:
            continue
        if done.returncode == 2 and LACKS_FLAG.search(done.stderr):
            unchecked.append(program.name)
        elif done.returncode == 1:
            unreadable.extend(f"{program.name}: {reason(line)}" for line in done.stdout.splitlines() if line.strip())
        else:
            unreadable.append(f"{program.name} failed (exit {done.returncode}): {done.stderr.strip()[:200]}")
    return unreadable, unchecked


def reason(line: str) -> str:
    try:
        found = json.loads(line)
        return f"{found['path']}: {found['reason']}"
    except (ValueError, KeyError, TypeError):
        return line.strip()


def record(state: Path) -> None:
    path = state / "install-record.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    state.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps((data if isinstance(data, dict) else {}) | {LAUNCHED: datetime.now(timezone.utc).isoformat()}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
