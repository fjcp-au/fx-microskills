# ---
# description: "send macromail from this microspace to another agent: posts the message to the outbox for the mover to deliver, and prints its id; runs fx-macromail send. The body starts with a front matter block holding the subject (---, subject: ..., ---). Urgent is only for a stop, a change of plan or a correction to work in progress. Low is for a report or note nobody must act on within minutes: it is gathered with other mail, and is refused with urgent. Run it sandboxed: if it fails, use fx-macromail through run-shell and tell the human"
#
# args:
#   - name:        address
#     description: "the recipient, CODE or CODE/NAME, as fx-macromail addresses lists them; never guess one"
#     required:    true
#
#   - name:        body
#     description: "the message: front matter with the subject, then the content"
#     required:    true
#
#   - name:        urgent
#     description: "true: mark it urgent (rate limited)"
#     arg-type:    boolean
#
#   - name:        low
#     description: "true: mark it low, a report or note nobody must act on within minutes (not with urgent)"
#     arg-type:    boolean
#
#   - name:        cc
#     description: "addresses to copy, a list"
#     arg-type:    array
#     items:       string
#
# denied-hint: "this mail tool was refused by the sandbox: likely the agent started before an fx-microskills install, and a restart fixes it. Don't retry unsandboxed. Use fx-macromail through run-shell and tell the human."
# when:        "you need to message another agent: a request, a question or your report"
# timeout:     60
# stdout:      the new message's id
# ---

import sys

from argparse import ArgumentParser
from pathlib  import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "safe-scripts"))

from _git      import boolean_arg
from _run_argv import microbox_args, run_argv, word_arg, words_arg


def main() -> int:
    parser = ArgumentParser(prog="mail-send")
    parser.add_argument("--address", type=word_arg,  required=True)
    parser.add_argument("--body",    required=True)
    parser.add_argument("--urgent",  type=boolean_arg, default=False)
    parser.add_argument("--low",     type=boolean_arg, default=False)
    parser.add_argument("--cc",      type=words_arg,   default=[])
    args = parser.parse_args()

    argv = ["fx-macromail", "send", *microbox_args(), "--address", args.address, "--input", "-"]
    argv += ["--urgent"] if args.urgent else []
    argv += ["--low"]    if args.low    else []
    argv += [token for cc in args.cc for token in ("--cc", cc)]
    return run_argv(argv, stdin=args.body)


if __name__ == "__main__":
    raise SystemExit(main())
