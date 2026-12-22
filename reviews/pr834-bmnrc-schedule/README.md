# PR #834 review: weekday BMNRC readings and stale-data deferral

Independent Linux review of [postfiatorg/postfiatl1v2 PR #834](https://github.com/postfiatorg/postfiatl1v2/pull/834)
by goodalexander, "Run weekday BMNRC readings and defer stale market data". Prepared by an AI coding agent operated by
darkmatter-sudo. Scope, as the PR asks: the BMNRC operator changes only (`ops/b24-live/bmnrc_reading.py`, the new
`test_bmnrc_reading.py`, the user units `bmnrc-nav.service` / `bmnrc-nav.timer` and the runbook section). Offline only:
no issuer keys, wallet, RPC node, prover, issuer transaction or live RPC write. Tests run in a throwaway
`python:3.12-slim` + git image with `--network none`, as an unprivileged user, on scratch trees.

| pin | commit |
|---|---|
| PR head | `42692bac5bbada29c08a8c2d665a674346ba54ef` |
| PR base (branch `ops/nav-r14-issuer-rpc`) | `530c970e23f39815e5979945a93b6f043ffcc31f` |
| host | Ubuntu 22.04.5, systemd 249 (for `systemd-analyze verify` / `calendar`) |
| test image | local `python:3.12-slim` pinned by digest + Debian git; python 3.12.15, pytest 9.0.3 (hash-locked), cryptography 51.0.1 |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner. Steps: 1 pins and PR state; 2 trees `head` and `basereader` (head with `bmnrc_reading.py` from the base); 3 throwaway image + venv (`--require-hashes -r requirements-test.txt`, F1 probe, then `cryptography`); 4 the PR's own pytest command and `systemd-analyze --user verify`; 5 red/green of the PR's 7 tests; 6 one UTC week of timer ticks + mutant control + units vs runbook; 7 edge cases + negative control; 8 cleanup. Ends with `RESULT fails=N` (N = failed `CHECK` lines) |
| `timer_week.py` | runs `systemd-analyze calendar` for each `OnCalendar=` line with `TZ=UTC` and `TZ=Asia/Tokyo`, merges every tick of one Monday-Sunday UTC week and checks: Mon-Fri 275 ticks each, 01:05 first, 23:55 last, every gap 300 s, Sat/Sun 0, nothing 00:00-01:04, same UTC instants in both zones |
| `test_pr834_edges.py` | 10 scratch edge cases (not pushed upstream). Reuses the PR's own fixture; each test asserts the behaviour observed at the head, its docstring says what an operator would expect |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, anonymous postfiatl1v2 clone, the cloned runner end to end, every file of this folder as a pinned raw URL (HTTP 200, byte-identical) |
| `SHA256SUMS` | every other file of this folder at the commit that adds it |
| `logs/01-fresh-clone.log` | the recorded transcript (added in the commit after the pinned one) |

Run: `bash fresh-clone.sh <commit>` or `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (about 3 minutes).

## Results

| # | question | result |
|---|---|---|
| 1 | PR's own checks at head | pytest of the four files: **64 passed, 13 subtests passed**, 1 warning (`websockets.legacy` deprecation). The PR text says 62; the branch's own commit `2be65f6` has 63 test functions in these files, the merge of the base (`42692ba`) adds one more in `test_r14_limits.py`. `systemd-analyze --user verify` of both units: exit 0, no output (needs `XDG_RUNTIME_DIR` set on a host without a user manager) |
| 2 | red/green | all 7 tests of `test_bmnrc_reading.py` fail with the base reader and pass at head |
| 3 | timer | Mon-Fri 275 ticks/day, 01:05 .. 23:55 UTC, every gap 300 s, 0 ticks Sat/Sun, 0 ticks 00:00-01:04; identical UTC instants under `TZ=UTC` and `TZ=Asia/Tokyo` (a Friday 23:55 UTC tick is Saturday in Tokyo and still fires, as intended). `AccuracySec=1s`, `RandomizedDelaySec=0`, `Persistent=false`. A mutant (`Mon..Sun`, `01:00`) fails 10 checks |
| 4 | edge cases | see below; 10/10 behave as recorded, 3 of them fail on the base reader (negative control) |

| edge | case | expected | observed at head |
|---|---|---|---|
| 01 | quote age exactly 120 000 ms | fresh (limit inclusive) | fresh, `price_row` called |
| 02 | age 120 001 ms | deferral, nothing collected | deferral, no collection, no `epoch-1` directory |
| 03 | quote without `timestamp` | clear deferral or refusal | `KeyError` traceback before collection |
| 04 | `timestamp: null` | clear deferral or refusal | `TypeError` traceback before collection |
| 05 | quote 500 ms in the future | refused before collection | passes the scheduled pre-check (only `age > limit` is tested) and goes on to the adapter's `price_row` |
| 06 | collected evidence 1 ms in the future | refused at binding | refused, `expired market data` |
| 07 | second run while `reading.lock` is held | exits without reading inputs | `BlockingIOError` traceback before reading inputs |
| 08 | success at 23:50, tick at 23:55 | skip | `already finalized for <day>`, `run` not called |
| 09 | run starts 23:55, ends after 00:00 | day = start day, next weekday 01:05 runs | as expected |
| 10 | deferred tick | day stays open | no `last-success.json` |

## Findings (none blocks the PR; all are offline observations)

- **F1, test dependencies.** `bmnrc_reading.py` imports `cryptography`, which is not in `requirements-test.txt`, so the
  PR's own pytest command fails at collection in an environment built only from that file. `test_daily.py` needs
  Python 3.12 (PEP 701 f-strings) and `git`. Suggest adding `cryptography` with hashes or naming the extra in the
  runbook's "Checks" block.
- **F2, malformed quotes.** A Felix response without `timestamp` or with `null` ends the service with a traceback
  instead of the deferral line. Nothing is collected, so it is safe; a `require(...)` with a short reason would make
  the journal easier to read.
- **F3, future quotes.** The scheduled pre-check is `now - ts > limit`, so a quote from the future is not deferred
  there. Collected evidence is checked as `0 <= age` at binding (edge 06), so the gap is only before collection; it
  depends on the adapter's `price_row`, which is not in this repo. A `0 <=` bound in the pre-check would match
  `fresh_at_binding`.
- **F4, lock contention.** A second instance (for example a manual `read` while the timer's run is active) exits with
  `BlockingIOError`. Safe; a one-line message would help. The timer itself cannot overlap a running oneshot.
- **Note, schedule.** `Persistent=false` means ticks missed while the host is off are not replayed; the five-minute
  retries cover this during the day, and the runbook does not mention it. Market holidays on weekdays (for example
  Fri 2027-01-01) get the full 275 ticks; with a stale closing quote each tick runs the six-node preflight and then defers.
