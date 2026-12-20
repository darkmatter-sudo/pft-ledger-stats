# PR #821 review: measure monitor clock skew against each request

Independent Linux review of [postfiatorg/postfiatl1v2 PR #821](https://github.com/postfiatorg/postfiatl1v2/pull/821)
by bradsbots, "Measure monitor clock skew against each request, not the read order" (fixes #805). Prepared by an AI
coding agent operated by darkmatter-sudo. Scope: `scripts/testnet-rpc-doctor` now records `requested_unix_ms` before
each call, and `scripts/testnet-monitor-snapshot` computes a per-endpoint `clock_offset_ms =
round(observed - (requested + latency / 2))` and takes `validator_clock_skew_ms` as the spread of those offsets,
falling back to the spread of the clocks as read when any endpoint has no usable offset. Question: does this remove
the false alerts caused by reading six validators one after another, without hiding real skew? No Rust build, node
or devnet is used.

| pin | commit |
|---|---|
| PR head (card) | `8b52107960c17a6c8a68f13436e113d117f3c3db` (unchanged during the run, `logs/02-review-run.log` L11-12) |
| merge base | `3fe5f55011e4af5ad185bbe72455d6824f6982ce` (L18-19) |
| main for the trial merge | `9636b309e1fab4521185a3aabf412557e8fbe246` (unchanged during the run, L10, L13) |
| test image | `python:3.12-slim` + Debian git, python 3.12.15, pytest 9.0.3 (L155); harness on host Python 3.10.12 (L7) |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner. Steps: 1 pins, PR state, diff, drift of the 3 touched files; 2 trial merge of head onto main (scratch clone, not pushed); 3 trees: base, head, merged, red (base scripts + the head test file), legacy (head snapshot + base doctor); 4 the repo's CI command `PYTHONPATH=python python -m pytest python/tests` at base and head in a `--network none` container; 5 the PR's four tests on head, merged and red; 6 the harness on base/head/merged/legacy, graded by `compare.py`; 7 cleanup. Ends with `RESULT fails=N` (N = failed `CHECK` lines, not failing tests) |
| `harness.py` | six fake JSON-RPC endpoints on 127.0.0.1 and 42 cases (18 live, 24 replay); each case runs the tree's real `testnet-monitor-snapshot` as a child process, which runs the doctor |
| `stub_sdk.py` | stand-in for `target/debug/postfiat-rpc-sdk` (request envelope + response validation), so the real doctor runs without a Rust build |
| `replay_doctor.py` | replay cases only: a doctor stand-in that writes a report with exact field values (thresholds, malformed fields, reports without request times) |
| `compare.py` | grades every base/head/merged/legacy result against the written want of each case |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, the cloned runner end to end, every folder file as a pinned raw URL (HTTP 200, identical) and the review URLs |
| `logs/02-review-run.log` | **recorded run 02**, from a `git archive` of `2b0d4b5a1d5ab7b18cb6d165e58b72d84b5597d3` (L1), 2026-12-20 02:56-03:40Z, `RESULT fails=0` (L624), runner exit 0 (L625) |
| `SHA256SUMS` | every other file of this folder |

Run: `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (about 45 minutes; two full suites take ~11 min each).

## Card clause → evidence (`logs/02-review-run.log`)

| card clause | evidence |
|---|---|
| 1. pin the SHAs | L3-5 pins; L10-13 `ls-remote` head and main = pins; L17 PR open, not merged, head = pin; L18-19 merge base = pinned base; L21 PR commit (UTC) |
| 1. head-onto-main trial merge | L101-109 `git merge --no-ff` exit 0 (3 files, +149 -1); L110 merged tree; L111-114 merged vs main = only the PR's 3 files; L115-117 each touched file identical in the merged tree and at head |
| 1. drift in the three touched files | L22-25 numstat (+123 test, +24 -1 snapshot, +2 doctor, nothing else); L26-95 full diff; L96-97 `base..main` changed none of the 3 files; L98-99 last change of each |
| 2. existing `python/tests` suite at base and head, repo runner | base L156-164: `7 failed, 1719 passed`; head L165-173: `7 failed, 1723 passed`; L174-178: same 7 failures on both sides (none in the PR's files), head = base + the 4 new tests |
| 2. the four new tests, red/green, failing test names and assertion lines | head 4 passed (L181-187, L205); merged 4 passed (L188-194, L206); red on the base scripts 3 failed / 1 passed (L195-204, L207-208); assertion lines L209-218: `AssertionError: 0 != 6000` (test L102), `'validator_clock_skew_warn' unexpectedly found` (test L110 and L94); the guard test passes on base by design |
| 3. six-endpoint harness through the real doctor and snapshot | L222-231: 42 cases on base, head and merged, 18 live cases on legacy, each exit 0 with empty stderr; head per-endpoint rows (observed / requested / latency / offset) L232-522; base values L523-565; graded table L566-607; `COMPARE cases=42 fails=0` L614-615 |
| 3. delayed shared-clock walks | l01 (L566), l02 (3 s slow metrics reply on one node, L567) |
| 3. true +6 s skew | l03 read in the middle, l04 read first, l05 −6 s read last (L568-570) |
| 3. asymmetric latency | l08 late reply, l09 slow clock sample, l10 a 1.5 s skew hidden by a 3 s one-sided delay (L573-575) |
| 3. missing metrics | l11-l14 one node's metrics call fails (`ok:false`, closed port, bad id, key-material check): the doctor exits 1 and no snapshot is written on any tree (L576-579); r21 / l17 `observed_unix_ms` absent (L582, L604); r22 one clock only (L605) |
| 3. legacy-report fallback | r06 / r07 reports without request times (L589-590); the `legacy` tree (head snapshot + base doctor) on all 18 live cases: `legacy=` column of L566-583 |
| 3. malformed fields | r09-r11 bad `requested_unix_ms`, r12-r17 bad / int `latency_ms`, r18-r20 bool / string / float `observed_unix_ms`, r24 negative latency (L592-604, L607); l15-l18 live (L580-583) |
| 3. exact alert thresholds | r01 1000 ms = no alert, r02 1001 = warn, r03 5000 = warn, r04 5001 = critical, r05 −500/+500 (L584-588) |
| 4. AI-disclosed COMMENT review with pins, results table, reproductions | the review on PR #821 (URL in the Task Node submission); body L1 = author credit + AI disclosure |
| 5. fresh public clone reaches fails=0 | `fresh-clone.sh` transcript, committed after this folder's pin (see the submission) |
| deviations | see "Deviations" below (one line each); none changes a graded result |

## Results (head; base is the read-order rule)

| tag | cases | meaning |
|---|---|---|
| FIXED | 13 | base raised a false critical, head reports the right value (L608) |
| KEPT | 6 | real skew still alerted at head (L611) |
| LIMIT | 3 | inherent error bound of the midpoint estimate (L612) |
| GAP | 3 | head falls back to the read-order rule or keeps a base defect (L609) |
| GUARD | 12 | the PR's own type guard / fallback works as written (L610) |
| SAME | 5 | no snapshot or no change expected (L613) |

Comparative claims, both sides (base row / head row):

| case | true skew | base | head | lines |
|---|---|---|---|---|
| l01 six nodes, one clock, read in turn | 0 | critical, 12062 ms | none, 11 ms | base L524, head L233-239, graded L566 |
| l03 node +6 s, read in the middle | 6000 | critical, 13099 | critical, 6002 | base L526, head L247, graded L568 |
| l06 node +1.5 s | 1500 | critical, 13120 | warn, 1501 | base L529, head L268, graded L571 |
| l07 +2 s and −2 s | 4000 | critical, 13242 | warn, 3997 | base L530, head L275, graded L572 |
| l09 clock sampled 2.4 s after the request | 0 | critical, 13453 | **warn, 1217** | base L532, head L289-295, graded L574 |
| l10 +1.5 s skew, 3 s one-sided delay | 1500 | critical, 15112 | **none, 12** | base L533, head L296-302, graded L575 |
| r04 offset 5001 ms | 5001 | critical, 12501 | critical, 5001 | base L545, head L380, graded L587 |
| r08 one endpoint without `requested_unix_ms` | 0 | critical, 7500 | **critical, 7500** | base L549, head L408-414, graded L591 |
| r18 `observed_unix_ms: true` | n/a | critical, 8504 | **critical, 8504** | base L559, head L478, graded L601 |

## Findings

1. **The PR does what it says.** Six validators on one clock read in turn no longer alert (l01/l02: base critical
   12062 / 16904 ms, head 11 / 8 ms), and every real skew above a threshold still alerts with the right size
   (l03-l05 ≈ 6000 ms critical, l06 1501 warn, l07 3997 warn, r04 5001 critical, r23 6000 critical). Thresholds are
   strict `>` (r01 1000 none, r02 1001 warn, r03 5000 warn). Red/green is exact (L195-218) and the full suite has no
   regression (L174-178).
2. **F1 (low): one endpoint without a usable offset sends all six back to the read-order rule** (r08, L591; also
   r09-r16). Head `testnet-monitor-snapshot` L584 (`all(type(offset) is int for offset in clock_offsets)`) switches
   the whole report to the observed clocks if any endpoint with an int `observed_unix_ms` has `clock_offset_ms: null`.
   r08 gives five endpoints a perfect offset 0 and one endpoint no `requested_unix_ms`; head reports critical 7500 ms,
   exactly the read-order false alarm (head L408-414). A doctor of one version writes the field on every call, so
   this needs a mixed or hand-edited report; impact is low. Suggestion: compute the spread over the endpoints that
   have an offset (when at least two do) and name the skipped ones, or document that one bad field disables the fix.
3. **F2 (low, pre-existing): `observed_unix_ms: true` counts as clock value 1.** L576/L581 select monitors with
   `isinstance(monitor.get("observed_unix_ms"), int)`, which is true for a bool, while L354 uses `type(observed) is
   int`. So the bool endpoint gets offset `null`, the report falls back (F1) and `True` = 1 enters the spread:
   r18 critical 8504 ms on base and head (L559, L478), l18 live the same (L583). Suggestion: `type(...) is int` in
   both list comprehensions, as on L354.
4. **LIMIT (inherent, worth a note in the docs):** the midpoint estimate is wrong by up to half the request latency
   when the delay is one-sided. l08 (reply sent 1.8 s after the clock sample) reads 907 ms; l09 (clock sampled 2.4 s
   after the request) reads 1217 ms = **warn with no real skew**; l10 (real +1.5 s skew plus a 3 s delay after the
   sample) reads 12 ms = **warn missed** (L573-575, head L282-302). Suggestion: keep `latency_ms` next to the offset
   in the report and treat offsets as ± latency/2, e.g. do not warn or clear on an endpoint whose latency is larger
   than twice the warn threshold.

## Deviations

- The real doctor runs against `stub_sdk.py` instead of `target/debug/postfiat-rpc-sdk` (the card excludes a Rust
  build); it writes the same request envelope and does the same id / version / `ok` check (`stub_sdk.py` L1-13).
- Replay cases (r01-r24) use `replay_doctor.py` in place of the doctor, because the real doctor cannot be made to write
  exact offsets or malformed fields; the live cases (l01-l18) use the real doctor.
- Live cases grade with a ±150 ms tolerance (`harness.py` L42) because they run on real timers and loopback sockets.
- The snapshot exits 1 in every case on base and head alike; the exit code is recorded but not graded. The grade uses
  `validator_clock_skew_ms` and the `validator_clock_skew_*` class only (`harness.py` L600).

History: recorded run 01 (code `2b4551f`) ended `fails=1`: only l10 at head, 73 ms, was outside the first ±60 ms
tolerance; the tolerance was widened to 150 ms in `2b0d4b5` and run 02 (this log) passed with every case inside it.
