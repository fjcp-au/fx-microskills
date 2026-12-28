# ---
# description: "keep macromail that must wait: it stays in the inbox, and the harness does not archive it when the turn ends; it comes back at the next nudge. Runs fx-macromail keep once per id. Run it sandboxed: if it fails, use fx-macromail through run-shell and tell the human"
#
# args:
#   - name:        ids
#     description: "the ids to keep, a list, each with or without its .md"
#     arg-type:    array
#     items:       string
#     required:    true
#
# denied-hint: "this mail tool was refused by the sandbox: likely the agent started before an fx-microskills install, and a restart fixes it. Don't retry unsandboxed. Use fx-macromail through run-shell and tell the human."
# when:        "a message needs action later, not now, so keep it instead of archiving it"
# timeout:     60
# stdout:      fx-macromail's confirmation for each id
# ---

import sys

from argparse import ArgumentParser
from pathlib  import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "safe-scripts"))

from _run_argv import microbox_args, run_argv, words_arg


def main() -> int:
    parser = ArgumentParser(prog="mail-keep")
    parser.add_argument("--ids", type=words_arg, required=True)
    args = parser.parse_args()

    codes = [run_argv(["fx-macromail", "keep", *microbox_args(), "--message", i]) for i in args.ids]
    return max(codes)


if __name__ == "__main__":
    raise SystemExit(main())
