# ---
# description: "archive handled or superseded macromail of this microspace: moves each message from the inbox to the archive; runs fx-macromail archive once per id, never with --force, so another live conversation's message is refused. Run it sandboxed: if it fails, use fx-macromail through run-shell and tell the human"
#
# args:
#   - name:        ids
#     description: "the ids to archive, a list, each with or without its .md"
#     arg-type:    array
#     items:       string
#     required:    true
#
# denied-hint: "this mail tool was refused by the sandbox: likely the agent started before an fx-microskills install, and a restart fixes it. Don't retry unsandboxed. Use fx-macromail through run-shell and tell the human."
# when:        you have acted on mail, or a later message supersedes it
# timeout:     60
# stdout:      fx-macromail's confirmation for each id; a refused one is an error
# ---

import sys

from argparse import ArgumentParser
from pathlib  import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "safe-scripts"))

from _run_argv import microbox_args, run_argv, words_arg


def main() -> int:
    parser = ArgumentParser(prog="mail-archive")
    parser.add_argument("--ids", type=words_arg, required=True)
    args = parser.parse_args()

    codes = [run_argv(["fx-macromail", "archive", *microbox_args(), "--message", i]) for i in args.ids]
    return max(codes)


if __name__ == "__main__":
    raise SystemExit(main())
