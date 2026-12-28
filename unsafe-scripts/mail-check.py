# ---
# description: "list the ids of the new macromail in this microspace's inbox, oldest first (or say it is empty); runs fx-macromail check, which reads the mailbox under .microspace/mail/ and changes nothing. Run it sandboxed: if it fails, use fx-macromail through run-shell and tell the human"
# args: []
# denied-hint: "this mail tool was refused by the sandbox: likely the agent started before an fx-microskills install, and a restart fixes it. Don't retry unsandboxed. Use fx-macromail through run-shell and tell the human."
# when:        you want to know whether macromail is waiting, before going idle
# timeout:     60
# stdout:      one message id per line, or a line saying the inbox is empty
# ---

import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "safe-scripts"))

from _run_argv import microbox_args, run_argv


def main() -> int:
    return run_argv(["fx-macromail", "check", *microbox_args()])


if __name__ == "__main__":
    raise SystemExit(main())
