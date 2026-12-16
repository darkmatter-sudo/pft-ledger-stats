# PR #769 review: validator doctor reports the node's error, not the usage text

Independent Linux review of [postfiatorg/postfiatl1v2 PR #769](https://github.com/postfiatorg/postfiatl1v2/pull/769)
(bradsbots, "Report the node's error, not the usage text, when a validator doctor command fails", fixes #768).

- head `58975ad245345ec99c10e81e9ddd6ef785adc8ea`, base = main `2449b304bb087eac56c1e31291bc5eea5d4d7a68`
- The PR changes `run_command` in `scripts/testnet-validator-doctor` (+8 -0, head L146-L153) and adds
  `python/tests/test_validator_doctor_command_error.py` (+173).
- An earlier review by citadelculture checked the last-marker choice and the 1,000-character cap on
  synthetic strings and did not run the upstream tests. This review adds: the doctor tests at base, head and
  red on two Pythons, the node's real usage text rebuilt from the pinned Rust source, a 125-case harness on
  real child processes, 10 mutants, and a line check of the PR's "Not in this PR" list.

## Run it

```
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
bash review-run.sh l1v2 <new-empty-scratch-dir>      # prints CHECK lines, ends "RESULT fails=0"
bash fresh-clone.sh <commit-of-this-folder> [<review id>]   # anonymous clone + full re-run + URL checks
```

Needs git, python3 (stdlib only), curl. If docker and `python:3.12-slim` are present the tests also run there
with `--network none`. The node is not built or run.

## Files

| file | what |
|---|---|
| `review-run.sh` | the whole review, steps 1-8 (pins, tests, usage rebuild, harness, mutants, list check) |
| `usage_from_source.py` | rebuilds the exact stderr of `print_usage()` (debug and release) from `runtime_helpers.rs` |
| `child.py` | stub child process: writes given bytes to stdout/stderr, then exits (or SIGKILLs itself) |
| `harness.py` | 125 cases through the tree's own `run_command` on real child processes; also prints the wants |
| `compare.py` | grades base and head against the written wants, prints the per-kind table |
| `mutants.py`, `tests/test_mutants.py` | 10 hand-written mutants of `run_command` and their self-test |
| `fresh-clone.sh` | anonymous clone of a pinned commit of this folder, full re-run, raw/review URL checks |
| `logs/01-review-run.log` | the recorded run (`RESULT fails=0`, 36 `CHECK ok`, 0 `CHECK FAIL`) |
| `SHA256SUMS` | sha256 of every other file in this folder |

## Results (line numbers are `logs/01-review-run.log`)

| card item | result | where |
|---|---|---|
| 1. pinned revisions verified | `refs/pull/769/head` = head, main = base, merge-base = base, PR open, unmerged | L7-L13 |
| 1. diff scope | numstat +173 test file, +8 -0 doctor, one hunk inside `run_command` | L14-L16, L36 |
| 1. Python and file hashes | host Python 3.10.12; `python:3.12-slim` `sha256:a6e34c59...` Python 3.12.15; sha256 of the doctor, both old test files, the new test file and `runtime_helpers.rs` at base and head | L4, L40-L52, L58 |
| 1. tests at base | existing doctor tests: Ran 7, OK (host and 3.12) | L205, L208, L363, L366 |
| 1. tests at head, no regression | new + existing: Ran 15, OK (host and 3.12) | L206, L209, L364, L367 |
| 1. red | new test file on the base doctor: Ran 8, `FAILED (failures=11)`: exactly the 5 tests the PR names, 6 subtests + the index reason inside the report test, no ERROR | L207, L210-L211, L365, L368-L380 |
| real usage text | `print_usage()` rebuilt: debug 418 lines / 69,827 bytes (the PR's `--help` count is 418), release 417 / 69,762; each has one `usage:` line, no line starting `error: `, no `error:` anywhere | L383-L387 |
| node prints error, usage, close error in that order | `cli_dispatch.rs` L520-L526 at base | L388-L400 |
| 2. >= 60 shapes on real child processes | 125 cases (96-case matrix: 8 prefixes x 4 usage blocks x 3 closings, + 29 named edges); every base and head result equals its written want | L403-L405, L454-L530, L531-L539 |
| 2. classification | 80 fixed, 39 unchanged, 1 no-error (exit 0), 1 exception at both (invalid UTF-8), 4 changed beyond the fix | L532-L537 |
| 2. changes beyond the fix, explained | see "Findings" 1 and 2 | L454-L456, L509, L540-L542, L550 |
| 3. >= 5 mutants | 10 mutants; 9 non-equivalent all killed; M10 equivalent for these inputs (survives everything) | L587-L610 |
| 3. gaps killed only by this harness | M1 (first marker), M2 (marker without leading newline), M3 (`"error"` prefix), M4 (indented error lines), M6 (no rstrip) survive the PR tests | L598-L601, L603, L609 |
| 3. six-item "Not in this PR" list | all 6 file:line claims hold at base, files unchanged at head; the two side claims hold | L613-L629 |
| 3. list completeness | a 7th site the list does not name: `ops/sol-live/exit_review.py:587` | L631-L634 |
| 5. fresh clone | `logs/02-fresh-clone.log` (added in the commit after the pinned one) | |

## Findings for the PR

None blocks the fix: for every shape the node can print (error line, usage block, optional close error)
head reports exactly the error lines (80 `fixed` cases incl. CRLF, bare CR, stdout-only, exit 2, SIGKILL,
1 MiB stdout, redaction of IPs and secret fields in kept lines).

1. **Quoted `usage:` with no usage block after it** (`harness.py` L42, L77-L80; log L454-L456). When the
   error text itself has a line `usage:` and the node does NOT print its usage block after it (an error from a
   path that skips `print_usage`, or a non-node command run through `run_command`), head still cuts at that
   line: `error: bad flag --x\nusage:\n  --data-dir PATH` becomes `error: bad flag --x`. Base kept all of it.
   The PR text says output "without a `\nusage:\n` line" is unchanged, which is true; this case has the
   marker but not the usage block. Low impact. A tighter test would be to cut only when the remainder starts
   with the usage block's first command line, `  postfiat-node init ` (the rebuilt text's second line in both
   profiles).
2. **Two usage blocks** (`harness.py` L156; log L509, L550): the last block is cut, so the first block's tail
   is shown. `print_usage` runs once per process, so this is not reachable from one node command.
3. **Test gaps** (log L598-L603): M1, M2, M3, M4 and M6 pass all 15 doctor tests. Cases that kill them:
   two `usage:` lines with an error between them (M1, also in citadelculture's review), a usage block with
   nothing before it, e.g. `help` followed by a close error (M2), `error:x` / `errors: 3` lines after the
   usage (M3), an indented `  error: ` line after the usage (M4), a blank line between the error and `usage:` (M6).
4. **List completeness** (log L631-L634): `ops/sol-live/exit_review.py:587` shows the last 300 characters of
   `postfiat-node governance-authorization-sign` stderr (command built at L574-L575), so a failed signing shows
   usage text there too. Not in the PR's list.
5. **Already like this at base, unchanged** (log L505, L530, L546, L571): a stderr of only whitespace is truthy,
   so stdout is never read and the error is `command failed`; one invalid UTF-8 byte makes
   `subprocess.run(text=True)` raise `UnicodeDecodeError` out of `run_command`.

## Verification follow-up (after pin 7158097e9ac0106a0cd1a402f2c402881dd6dfd7)

`review-run.sh` step 6 prints only the first 4 differing case IDs per mutant. `verify-m2-m3.sh` re-runs M2 and
M3 alone with the unchanged pinned `mutants.py` / `harness.py` and prints the full `unittest -v` output and
every killing case (`logs/03-verify-m2-m3.log`, RESULT fails=0):

- M2: Ran 15 tests, OK (L34, L36-L37); killed by 10 of 125 cases (L38-L68): the 9 `m-nothing-{debug,release,short}-*`
  cases (usage block first, no text before it) and `e-usage_first_then_close`.
- M3: Ran 15 tests, OK (L98, L100-L101); killed by 2 of 125 cases (L102-L108): `e-closing_no_space` (`error:nospace`)
  and `e-closing_errors_word` (`errors: 3`).

## Deviations

- The node was not built or run. Its usage text is rebuilt from the pinned Rust source
  (`usage_from_source.py`), which reproduces the 418-line count the PR reports for the built binary.
- Tests ran on host Python 3.10.12 and in `python:3.12-slim` (3.12.15); the PR used 3.12.3. Only the three
  doctor test files ran, not the whole `python/tests` suite.
- The slim image has no `git`, which the doctor calls for its own metadata. The container pass mounts a
  3-line shim that prints git's "not a git repository" line and exits 128; the run checks that host git gives
  the same answer in the same tree (L53-L57).
- Two unpublished rehearsals came first. Dry run 1 found three bugs in this bundle, not in the PR: no `git`
  in the image, M9 wrongly declared equivalent, and an off-by-one line in the exit_review check. All three
  were fixed before the code was frozen. Dry run 2 passed.

AI disclosure: prepared by an AI coding agent operated by darkmatter-sudo. Credit to bradsbots for the patch
and tests, to citadelculture for the earlier review, and to the Post Fiat L1 maintainers.
