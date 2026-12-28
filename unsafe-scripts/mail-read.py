# ---
# description: "read macromail of this microspace: every new message (oldest first, each under a ===== ID ===== divider), or one message by id from the inbox or the archive; runs fx-macromail read and changes nothing. Run it sandboxed: if it fails, use fx-macromail through run-shell and tell the human"
#
# args:
#   - name:        new
#     description: "true: print every new message; give this or id"
#     arg-type:    boolean
#
#   - name:        id
#     description: "the id of one message, with or without its .md; give this or new"
#
# denied-hint: "this mail tool was refused by the sandbox: likely the agent started before an fx-microskills install, and a restart fixes it. Don't retry unsandboxed. Use fx-macromail through run-shell and tell the human."
# when:        macromail has arrived, or you need to read one message again
# timeout:     60
# stdout:      each message's front matter, then its content
# ---

import sys

from argparse import ArgumentParser
from pathlib  import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "safe-scripts"))

from _git      import boolean_arg
from _run_argv import microbox_args, run_argv, word_arg


def main() -> int:
    parser = ArgumentParser(prog="mail-read")
    parser.add_argument("--new", type=boolean_arg, default=False)
    parser.add_argument("--id",  type=word_arg)
    args = parser.parse_args()

    if args.new == (args.id is not None):
        parser.error("give exactly one of new (true) or id")

    which = ["--new"] if args.new else ["--message", args.id]
    return run_argv(["fx-macromail", "read", *microbox_args(), *which])


if __name__ == "__main__":
    raise SystemExit(main())
