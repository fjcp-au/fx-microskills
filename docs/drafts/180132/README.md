# Draft for 180132: resync `_queues.py` with arch

- Brings misk's copy of arch's `docs/queues.py` up to arch main `a16446cb2`.
- Nothing here is live: the user copies the files in.


## What changed

- **161442:** `problem_key`, so the sweep prints a problem once whatever its age.
- **172718:** `PULL_OVERRIDE = {"arch": "arch/coord-code"}`, used by `_told`.
- **172702:** `LOOP_TOLD = "arch/coord-code"`.
- The misk edits are kept: `_` imports and `write_nofollow` writes.


## What the user copies where

- `_queues.py` to `local-reported-scripts/_queues.py`
- `test_queues.py` to `tests/queue_code/test_queues.py`
- `test_queue_check.py` to `tests/queue_code/test_queue_check.py`
- Then edit the pin note in `local-reported-scripts/README.md`: `_queues.py` now matches arch `a16446cb2`, and the other files stay at `c26b84132`.
- Installing the script copy into `~/.config/fx-agents/reported-scripts.local/` is the usual step after.


## What was checked

- The three files were run in a scratch copy of the repo under `tmp/`, with no live file touched.
- `tests/queue_code`: 440 passed (no coverage run).
- `test_queues.py` keeps misk's own mail fixture (`no_real_mail`) and its guard test (`test_a_test_that_does_not_stub_the_mailer_reaches_only_the_fake_fx_macromail`), which arch's copy lacks.
- The `_queue_check.py` source needs no change.
