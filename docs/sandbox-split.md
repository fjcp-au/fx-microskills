# Tests inside the sandbox and outside the sandbox

The user, 2026-11-24: get the most tested inside the sandbox; only what cannot run there with any reasonable effort goes into a suite that runs outside the sandbox, and every run outside needs his approval (y/N). AI review is a way of working, for quality and not security, so nothing here depends on a review pass; the sandbox and the approvals are the harness's.

The user, 2026-11-24: the two suites are called **inside the sandbox** and **outside the sandbox** everywhere; where a name needs a short form, it is `inside` and `outside`.


## The convention

- **Nextest profiles:** `inside` (the tests that run inside the sandbox) and `outside` (the tests that must run outside it), defined in the repo's `.config/nextest.toml`
- **Release-gate keys:** `inside-profile` and `outside-profile` in `.microspace/release-gate.toml` (and in `regen-goldens.toml`)
- **Test names:** a test that must run outside the sandbox is named with an `outside_` prefix in Rust (`outside_serves_over_tcp`); in other languages the same prefix in whatever form the language's names take (a Python test function `test_outside_...`, a Swift test `testOutside...`)
- **Words in prose:** "inside the sandbox" and "outside the sandbox", in docs, messages, comments and commit messages; "the inside suite" and "the outside suite" for short

What each repo changes when it moves to the new names:

- **`.config/nextest.toml`:** rename the profiles to `inside` and `outside`; a `default-filter` that selected by the `host_` prefix selects `outside_`, and the other profile takes the rest
- **`.microspace/release-gate.toml`:** `inside-profile` and `outside-profile` for `sandbox-profile` and `host-profile`, with the values the new profile names
- **Tests:** rename each `host_` test (and any module or binary named for the host) to the `outside_` prefix
- **Docs, `AGENTS.md`, skills, comments:** the new words

The retired names, still read by the gate so that no repo breaks before it moves, and to be dropped from every repo's files:

| Retired                                 | Now                                         |
| --------------------------------------- | ------------------------------------------- |
| `sandbox-profile`                       | `inside-profile`                            |
| `host-profile`                          | `outside-profile`                           |
| nextest profiles `sandbox` and `host`   | nextest profiles `inside` and `outside`     |
| `host_` test-name prefix                | `outside_` prefix                           |
| "in-sandbox", "host-only", "host suite" | "inside the sandbox", "outside the sandbox" |

When a config gives both spellings of a key, the new one wins.


## How a script tells where it runs

- **The kernel says:** `_sandbox.is_sandboxed()` calls macOS's `sandbox_check` on its own process; the toolbox does the same for its own tools
- **Why not an argument or a variable:** the model chooses the arguments, and the harness sets no variable for it; a script that took "outside" as an argument would hand the model the host
- **When it can't be asked** (no `ctypes`, no symbol), the answer is "sandboxed", so the tests outside the sandbox never run on a doubt
- **The two forms of one unsafe script:** the plain tool runs inside the sandbox; a call with `unsandboxed: true` runs the same file on the host, behind the user's y/N, and the script sees the difference by asking


## The release-gate section

- **Moved to fx-agentic-wow (063610):** `release-gate` and its profile rules (the table, the one-profile-per-test check, coverage inside the sandbox, the wording for repos) went with the script; the cut text is at b05d7af


## Building a sibling with cargo features

A `build-first` entry may carry a `features` list, passed as one `--features` (the names joined with commas) to that sibling's `cargo build`, in the plain build and the llvm-cov build alike; without the key the build has no features, as before.

```toml
build-first = [{ name = "the micro core", manifest = "../fx-microloop/Cargo.toml", features = ["microloop/unix-endpoint"] }]
```

- **Validated:** `features` must be a list of names in cargo's feature syntax (letters, digits, `_`, `+`, `.`, `/`, `-`, not starting with `-`; so no comma, space or flag); any other key in an entry is refused, as before
- **regen-goldens:** it builds the same siblings from its own script, which is not in this repo; it reads `build-first` the same way once it takes the key (its config can share `_repo_config.py`)


## The same split for a regen-goldens script

For miha's `regen-goldens` (and any script that rewrites files by running tests): when it is split, it becomes one unsafe script, split the same way. Today miha's script is a reported script that runs everything under the profile `ci`, with no config file and no split; this section is the design for its split, which is miha's work.

- **Config:** `.microspace/regen-goldens.toml` would name `inside-profile` and `outside-profile` (and, to match the gate, read the retired `sandbox-profile` and `host-profile`), read with `load_config` from `_repo_config.py`
- **Two profiles:** regen-goldens reads its two profiles, `inside` and `outside`, from that config, the same names the gate uses
- **Plain call:** would regenerate the goldens whose tests run inside the sandbox; the files it writes are inside the repo, where the sandbox rules already allow writes
- **Twin:** would regenerate the goldens whose tests must run outside the sandbox, behind the user's y/N
- **Telling them apart:** the script would copy `_sandbox.py` beside it (a reviewed copy, as `_injected.py` is shared) and calls `is_sandboxed()`
- **Unsorted repo:** the plain call would refuse and names the unsandboxed call, which runs everything as before
