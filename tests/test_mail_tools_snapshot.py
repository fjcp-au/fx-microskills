"""
The mail-* tools are always loaded, so their definitions sit in every agent's cached prefix: a change to their front matter must be deliberate (113149)
"""

import json
import os

from pathlib import Path
from typing  import Any

import yaml

from test_front_matter import REPO, SCRIPTS, front_matter


SNAPSHOT = Path(__file__).parent / "snapshots" / "mail-tools.json"
UPDATE   = "UPDATE_SNAPSHOTS"


def mail_tools() -> dict[str, Any]:
    return {path.stem: yaml.safe_load(front_matter(path)) for path in SCRIPTS if path.stem.startswith("mail-")}


def render(tools: dict[str, Any]) -> str:
    return json.dumps(tools, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_the_mail_tools_front_matter_is_the_snapshot() -> None:
    now = render(mail_tools())

    if os.environ.get(UPDATE):
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(now, encoding="utf-8")

    assert now == SNAPSHOT.read_text(encoding="utf-8"), f"a mail tool's description or arguments changed: it is a prompt change, so review it, then run with {UPDATE}=1 to update {SNAPSHOT.relative_to(REPO)}"


def test_every_mail_tool_is_in_the_snapshot() -> None:
    assert sorted(mail_tools()) == sorted(json.loads(SNAPSHOT.read_text(encoding="utf-8")))


def test_there_are_mail_tools() -> None:
    assert mail_tools()
