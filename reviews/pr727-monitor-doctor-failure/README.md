# PR #727 review: monitor snapshot and alert when the RPC doctor finds a problem

Independent Linux review of [postfiatorg/postfiatl1v2 PR #727](https://github.com/postfiatorg/postfiatl1v2/pull/727)
(bradsbots, "Write the monitor snapshot and alert when the RPC doctor finds a problem", fixes #724).

- base (merge base) `b8794b5979c5d8aa2c30bcf6d2a15f88e9f10535`, head `b9d77ce167d26d2d89fe32299183dd2a70985e8a`,
  main `2449b304bb087eac56c1e31291bc5eea5d4d7a68` (137 commits ahead of the base)
- The PR changes `main()` in `scripts/testnet-monitor-snapshot` (+10 -1, head L898-L907) and adds two tests to
  `python/tests/test_monitor_snapshot.py` (+85).
- An earlier COMMENT review by citadelculture exists. This review adds: the monitor tests at base, head, head
  merged onto main and red, on two Pythons; a 52-case harness on real child processes, including the REAL
  `testnet-rpc-doctor` talking TCP to fake RPC servers; 9 mutants; and a line-by-line check of the alert
  envelope against `docs/runbooks/incident-response.md`.

## Run it

```
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
bash review-run.sh l1v2 <new-empty-scratch-dir>      # prints CHECK lines, ends "RESULT fails=0"
bash fresh-clone.sh <commit-of-this-folder> [<review id>]   # anonymous clone + full re-run + URL checks
```

Needs git, python3 (stdlib only), curl. If docker and `python:3.12-slim` are present the tests also run there
with `--network none`. No node is built or run; everything listens on 127.0.0.1 only.

## Files

| file | what |
|---|---|
| `review-run.sh` | the whole review, steps 1-8 (pins, merge, tests, harness, mutants, runbook contract) |
| `harness.py` | 52 cases; each runs `python3 scripts/testnet-monitor-snapshot ...` as a real child in a copy of the tree; also prints the written wants |
| `fake_doctor.py` | scripted `scripts/testnet-rpc-doctor` (37 cases): writes a given report (or none, a directory, bad JSON), prints, exits N or SIGKILLs itself |
| `stub_sdk.py` | `target/debug/postfiat-rpc-sdk` stand-in so the REAL doctor runs (15 cases) against harness.py's fake RPC servers |
| `compare.py` | grades base, head and merged against the wants, checks every spooled envelope, prints the class table |
| `mutants.py`, `tests/test_mutants.py` | 9 hand-written mutants and their self-test |
| `fresh-clone.sh` | anonymous clone of a pinned commit of this folder, full re-run, raw/review URL checks |
| `logs/01-review-run.log` | the recorded run (`RESULT fails=0`, 41 `CHECK ok`, 0 `CHECK FAIL`) |
| `SHA256SUMS` | sha256 of every other file in this folder |

## Results (line numbers are `logs/01-review-run.log`)

| card item | result | where |
|---|---|---|
| 1. pins | `refs/pull/727/head` = head, main today = pinned main, merge-base(main, head) = base; PR open, unmerged | L9-L18 |
| 1. diff scope | numstat +85 test file, +10 -1 monitor, one hunk in `main()`; main changed none of the 4 files since the base | L19-L45 |
| 1. merge results | `git merge --no-ff` of head into main: clean, tree `818ac65a...`; merged tree differs from main only in the PR's 2 files; all 4 files byte-identical at head and merged | L47-L56, L72-L75 |
| 1. Python and hashes | host Python 3.10.12; `python:3.12-slim` Python 3.12.15; sha256 of monitor, doctor, test file and runbook at base, head, merged | L5, L60-L71, L78 |
| 1. base | Ran 15, OK (host and 3.12) | L188, L192, L307, L311 |
| 1. head / merged | Ran 17 (15 existing + 2 new), OK (host and 3.12); both new tests absent at base | L189-L190, L193-L196, L308-L309, L312-L315 |
| 1. red | head test file on the base monitor: Ran 17, `FAILED (errors=1)`: `test_failed_rpc_doctor_report_still_writes_critical_snapshot_and_alert` raises the base `RuntimeError` (the bug itself); the stale-report test also passes on base (it guards a regression, it is not red) | L191, L197, L310, L316 |
| 2. >= 40 cases, real child processes | 52 cases (37 fake doctor + 15 real doctor); every base, head and merged result equals its written want; merged = head in all 52 | L319-L374, L381-L382 |
| 2. exits, snapshots, statuses, spooled alerts, links, exceptions | each CASE line: how it ended (exit code or exception class), snapshot status, `rpc_doctor_failed`, spool count; `compare.py` fails on a broken `alert_event` link or a bad envelope; 33 head envelopes checked | L323-L374, L380 |
| 2. classification | 27 fixed, 15 unchanged, 7 other (changed, not the intended fix), 3 gap | L375-L379 |
| 3. >= 5 mutants | 9 mutants; 8 non-equivalent all killed; M3 equivalent (survives everything) | L402-L531 |
| 3. test gaps | M6, M8, M9 survive the PR tests and are killed only by this harness | L492, L516, L529-L530 |
| 3. envelope contract | runbook L8-L15 and L35-L39 vs `incident_policy` L227-L246 and the event at L183-L189: schema, SEV-1 5/10/30, SEV-2 15/30/120, runbook link | L533-L584 |
| 3. the doctor exit the PR relies on | `testnet-rpc-doctor` L794 writes the report, L797 `return 0 if report["doctor_ok"] else 1` | L586-L590 |
| 4. fresh clone | `logs/02-fresh-clone.log` (in the commit after the pinned one) | |

### Case classes

| class | n | cases |
|---|---:|---|
| fixed | 27 | f01-f12 (report written, exit 1/2/255/SIGKILL; down, chain, registry, lag, no endpoints, absent or `"true"` doctor_ok), f27, f28, f32, f33, f35-f37, r02-r09 (real doctor: closed port, both closed, lagging, other chain, other registry root, write-capable, `ok:false`, secret-named key) |
| unchanged | 15 | f15-f20, f25, f26, f29, f30, f34, r01, r13-r15 |
| other | 7 | f13, f14, f21-f24, f31 (see findings 2 and 3) |
| gap | 3 | r10-r12 (see finding 1) |

f27 is fixed in a second way: at base a doctor that exited 0 without writing a report let the monitor read
an earlier run's passing report as this run's; at head it raises `FileNotFoundError`.

### Mutants

| id | mutant | PR tests | harness |
|---|---|---|---|
| M1 | no `unlink` | killed | 6/52 |
| M2 | never re-raise | killed | 10/52 |
| M3 | `except Exception` | survives | survives (equivalent: only `RuntimeError` reaches it with a report present) |
| M4 | no try/except (base) | killed | 35/52 |
| M5 | `unlink` after the doctor | killed | 44/52 |
| M6 | `exists()` for `is_file()` | **survives** | 1/52 (f25: the doctor leaves a directory at the report path) |
| M7 | `return 1` instead of `raise` | killed | 10/52 |
| M8 | L570 `is False` for `is not True` | **survives** | 2/52 (f07 absent `doctor_ok`, f08 `"true"`) |
| M9 | `unlink` only regular files | **survives** | 1/52 (f31: a directory at the report path) |

## Findings for the PR

1. **Gap (head, real doctor): an endpoint that answers with something that is not a JSON object still
   gives no snapshot and no alert.** r10 (accepts and closes with 0 bytes), r11 (an HTTP 502 text) and r12
   (`[]`): the doctor handles it (method `ok: false`, writes its report, exits 1) and head now reads that
   report, but `endpoint_monitor` (L345) -> `method_result` (L321) -> `load_json` (L153) re-reads the saved
   response file and raises `JSONDecodeError` (r10, r11), or L322 calls `.get` on a list (`AttributeError`,
   r12). The closed-port case (r02, r03) works as the PR says. Suggested follow-up: in `method_result`, treat
   an unreadable or non-object response as `None`. Runbook L25 counts a missing sample as SEV-1, and the
   monitor cannot spool that alert itself.
2. **Other: a failed doctor run is not alerted when its report says ok.** f13 (report `doctor_ok: true`, exit
   1) and f14 (same, then SIGKILL): head reads the report and adds no `rpc_doctor_failed`. The pinned doctor
   only exits non-zero after writing a report when `doctor_ok` is false (L797), so this needs an outside kill
   or a future doctor change. A small guard would make it explicit.
3. **Other: changed failure modes, still no snapshot.** f21/f22 (truncated or empty report) now end in
   `JSONDecodeError` and f23/f24 (`[]`, `null`) in `AttributeError`, instead of the base `RuntimeError`. This
   matches the PR text ("if one ever were truncated, `load_json` raises"). f31: a directory at
   `<log-dir>/rpc-doctor.json` now fails in `unlink()` (L902, `IsADirectoryError`) before the doctor runs.
4. **Test gaps:** M6, M8 and M9 survive the two new tests. Pinning the L570 rule for an absent `doctor_ok`
   (f07) and a directory at the report path (f25, f31) would kill them.
