# ---
# description: "reply to a macromail message, so the thread can be followed: posts the reply to the message's sender (and its conversation) and prints its id; runs fx-macromail reply. The body starts with a front matter block holding the subject (---, subject: ..., ---). A thread stops at 10 messages. Low is for a reply nobody must act on within minutes: it is gathered with other mail, and is refused with urgent. Run it sandboxed: if it fails, use fx-macromail through run-shell and tell the human"
#
# args:
#   - name:        message
#     description: "the id of the message answered, with or without its .md"
#     required:    true
#
#   - name:        body
#     description: "the reply: front matter with the subject, then the content"
#     required:    true
#
#   - name:        urgent
#     description: "true: mark it urgent (rate limited)"
#     arg-type:    boolean
#
#   - name:        low
#     description: "true: mark it low, a reply nobody must act on within minutes (not with urgent)"
#     arg-type:    boolean
#
# denied-hint: "this mail tool was refused by the sandbox: likely the agent started before an fx-microskills install, and a restart fixes it. Don't retry unsandboxed. Use fx-macromail through run-shell and tell the human."
# when:        a message asked for something and you have done it or have an answer
# timeout:     60
# stdout:      the new message's id
# ---

import sys

from argparse import ArgumentParser
from pathlib  import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "safe-scripts"))

from _git      import boolean_arg
from _run_argv import microbox_args, run_argv, word_arg


def main() -> int:
    parser = ArgumentParser(prog="mail-reply")
    parser.add_argument("--message", type=word_arg, required=True)
    parser.add_argument("--body",    required=True)
    parser.add_argument("--urgent",  type=boolean_arg, default=False)
    parser.add_argument("--low",     type=boolean_arg, default=False)
    args = parser.parse_args()

    argv = ["fx-macromail", "reply", *microbox_args(), "--message", args.message, "--input", "-"]
    argv += ["--urgent"] if args.urgent else []
    argv += ["--low"]    if args.low    else []
    return run_argv(argv, stdin=args.body)


if __name__ == "__main__":
    raise SystemExit(main())
