# PR #795 review: FastPay certificate outbox single-writer lock

Independent Linux review of [postfiatorg/postfiatl1v2 PR #795](https://github.com/postfiatorg/postfiatl1v2/pull/795)
by DRavlic, "Let only one process write a FastPay outbox file". Prepared by an AI coding agent operated by
darkmatter-sudo. Scope: does the new `<outbox>.lock` (pid, host, random token, 10 s heartbeat, 60 s foreign-host
staleness, lock check before every write) stop two processes from writing one outbox? The scope is the `wallet-proxy`
suite under Node 20, plus review-only edge tests and mutants of `wallet-proxy/fastpay-certificate-outbox.js`. Out of
scope: wallet-web browser e2e, live deploys and testnet writes.

| pin | commit |
|---|---|
| PR head (card) | `37a555078f1e5e664009e05a18520510f5caf7c1` (unchanged during every run, `logs/04-review-run.log` L9) |
| merge base | `dcbd7e583e02e30a4a2ac3398044efe25e03f71e` |
| main for the trial merge | `a19845d0dd6a717cf1179371b13ccce65f52eb0d` (main at request time; by run 04 it had moved to `ba4881b9…` with 0 `wallet-proxy` files changed, L10) |
| image | `node:20.20.2-bookworm` `node@sha256:8f693eaa7e0a8e71560c9a82b55fd54c2ae920a2ba5d2cde28bac7d1c01c9ba5`: node v20.20.2, npm 10.8.2 (L32-33) |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner. Steps: 1 pins/diff/versions; 2 trees (`git worktree`), one `npm ci --ignore-scripts` (the only networked step); 3 every `wallet-proxy/test_*.js` on its own at base, head and trial merge (a failure is retried once); 4 red/green; 5 one-line fix proof; 6 edge cases at head and base; 7 two-container case; 8 mutants; 9 revert. Tests run in `--network none --memory 1536m --memory-swap 1536m --cpus 2 --pids-limit 512` containers. It ends with `RESULT fails=N` |
| `tests/review_pr795_edge.js` | 20 review-only cases, e01-e20 (copied into `wallet-proxy/` for step 6 and removed in step 9) |
| `mutants.py` | 12 mutants (L12-46), each an exact head text that must occur once |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, then `sha256sum -c`, the cloned runner end to end, and every folder file as a pinned raw URL (HTTP 200, identical) |
| `logs/01-review-run.log` | run 01 (18 edge cases), `RESULT fails=0` (L612) |
| `logs/02-review-run.log` | run 02 (same edge cases and mutants, before the timing-flake retry list), `RESULT fails=0` (L617) |
| `logs/03-timing-flakes.log` | base vs headfix `run_tests.js` A/B (8+8), per-file stress of every test file, `flake-classify.sh` output (`Timing flakes` below) |
| `logs/04-review-run.log` | **recorded run 04** (final files), `RESULT fails=0` (L622), 55 `CHECK ok`, 0 `CHECK FAIL` |
| `flake-classify.sh` | reads per-file stress logs, prints base/headfix fail counts per file and the derived retry list |
| `SHA256SUMS` | every other file of this folder |

Run: `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (run 04 took 08:31-09:07Z).

## Card clause → evidence (`logs/04-review-run.log` unless stated)

| card clause | evidence |
|---|---|
| pinned SHAs, 13-file diff, head movement | L2-7 pins and merge-base check; L8-10 remote head unchanged, main moved (0 wallet-proxy files); L11-16 PR commits (UTC); L17-30 13 files +300/-18, CHECK L31 |
| Node/npm versions, image digest | L32-34 |
| full suite at base / head / trial merge, per file | base **73/73** L129-130; head **73/74** L207-208 (fail L138-140); trial merge **73/74** L285-286; trial merge commit L38 (local, never pushed); `run_tests.js` at head stops after 7 PASS lines on `held by another writer` L287-289; cause L290-303 |
| red/green single-writer test | red (base + `test_fastpay_outbox_single_writer.js` only) rc 1 `Missing expected exception: a second outbox in one process must refuse the file` L306-308; head rc 0 `PASS single_writer_lock…` L309-311; trial merge rc 0 L312-314 |
| ≥ 8 predeclared edge tests at head and base | head **20/20** L411-433; base **0/20** L434-456 (no lock on base) |
| revert of inserted files, separately recorded final step | step 9 L607-621: before (inserted edge file in head/base, fix in headfix, PR test in red), after 0 status / 0 diff lines per tree |
| ≥ 6 line-numbered mutants, killing/surviving tests | L468-606; table below |
| RESULT | L622 `RESULT fails=0` |

## Findings

1. **Head and trial merge fail one existing test (1-line fix).** `test_fastpay_certificate_outbox.js` fails at head
   and in the trial merge, on both tries: `full.json is held by another writer` (L138-140, L216-218). Its
   `testFinishedRecordsNeverFillTheFile` (head L149-161, printed L290-303) reopens `full.json` at L161 while `box`
   (L151) is still open. The test came from main #802 (`8458de33`, 2026-12-17 15:12Z) through the PR's last merge
   from main, `37a55507`. Adding `box.close();` before L161 (step 5, diff L317-324) makes the head pass **74/74**
   (L403) and `node run_tests.js` exit 0 (`pass_lines=74`, L407-408; try 1 stopped on the timing test
   `test_fastpay_hot_path.js`, L405-406, see Timing flakes).
2. **Red/green is exact** (L306-314).
3. **Edge cases 20/20 at head** (table below). The lock refuses live holders (empty/non-JSON fresh lock, live same-host
   pid, fresh foreign host), takes over dead or stale ones (dead pid in 18 ms in run 04, own pid, foreign host after 60 s), stays
   failed after a loss, guards the WAL checkpoint, releases on a load error, and gives exactly one writer when 8
   processes start at once.
4. **Mutants: 11/12 killed.** The PR's new test kills 8. M02 (checkpoint lock check) is killed only by e14, M11
   (`removeStaleLock` re-check) only by e19/e20, and M12 (non-JSON lock is live) only by e01/e02. M09 (EPERM pid
   treated as dead) survives: in a single-uid container every pid can be signalled, so the EPERM branch cannot be
   reached from these tests.
5. **Observation: takeover race (safe, but not clean).** In run 01 (`logs/01-review-run.log` L471), mutant M01
   (no `persist()` lock check) made e18 report two `OK` writers and one starter's raw
   `EEXIST: file already exists, link '….stale-…' -> '….lock'`. So that check is what keeps the race safe. e20 forces
   the interleaving: the put-back `linkSync` hits `EEXIST` because a third starter created a lock in between. The
   `finally` then deletes the moved lock of the starter that already holds it. The result: the refusing starter gets
   a raw `EEXIST`, not `held by another writer`, and the displaced writer fails closed on its next write. Suggested:
   map that `EEXIST` to the held error, and re-check `lockContent(lockPath) === content` at the end of `acquireLock()`.
   A related refusal message shows up without any mutant: in run 02 the unmutated head's e18 got one writer, six
   `held by another writer` and one `lock changed while it was being taken over` (`logs/02-review-run.log` L423; e18
   passes because it asserts at most one writer; in run 04 it got OK=1 HELD=7, L428). Refusals from the takeover path do not all use the held message.
6. **Observation: lock identity is host + pid** (x01/x02, L458-466). Two containers sharing the outbox volume with
   the **same hostname**, both running node as PID 1: the second takes over the first's live lock at once. The first
   then logs `stopped writing … lost its writer lock` on its next heartbeat (one writer remains). With different
   hostnames the second is refused. No compose file in the repo sets `hostname:` or `network_mode: host`.

## Edge cases (`tests/review_pr795_edge.js`; head = L410 + n, base = L433 + n for eNN)

| id | test line | case | head | base |
|---|---|---|---|---|
| e01 | 78 | empty lock, fresh → refused | PASS | FAIL |
| e02 | 84 | non-JSON lock, fresh → refused | PASS | FAIL |
| e03 | 90 | non-JSON lock, stale → taken over, no `.stale-`/`.tmp-` leftovers | PASS | FAIL |
| e04 | 101 | live same-host pid refused; after SIGKILL taken over at once, child record kept | PASS (18 ms, L414) | FAIL |
| e05 | 116 | dead pid but other schema → refused until stale | PASS | FAIL |
| e06 | 123 | pid as string → refused until stale | PASS | FAIL |
| e07 | 129 | own pid, other token (container restart) → taken over | PASS | FAIL |
| e08 | 138 | foreign host: refused at 55 s, taken over at 65 s | PASS | FAIL |
| e09 | 146 | `close()` twice keeps a lock created by another writer | PASS | FAIL |
| e10 | 157 | lost lock → `requires restart` even after the content is put back | PASS | FAIL |
| e11 | 168 | `refreshLock()` renews a 50 s old mtime | PASS | FAIL |
| e12 | 181 | `refreshLock()` after replacement → failed, other lock untouched | PASS | FAIL |
| e13 | 197 | lock mode 0600, keys host/pid/schema/token | PASS | FAIL |
| e14 | 208 | WAL `writeCheckpoint()` after loss → rejected, file unchanged | PASS | FAIL |
| e15 | 220 | load error releases the lock | PASS | FAIL |
| e16 | 231 | two paths, one process → both open | PASS | FAIL |
| e17 | 259 | 8 processes, fresh JSON file → OK=1 HELD=7 | PASS | FAIL (8 OK) |
| e18 | 265 | 8 processes, dead-pid WAL lock → at most 1 writes | PASS (run 04 L428: OK=1 HELD=7; run 02 `logs/02` L423: OK=1 HELD=6 OTHER=1 `lock changed while it was being taken over`) | FAIL (8 OK) |
| e19 | 277 | new lock appears before the move → put back, we refuse | PASS | FAIL |
| e20 | 292 | third lock during the put-back → we refuse, one lock remains | PASS | FAIL |

## Mutants (`mutants.py` L12-46; head line numbers of `wallet-proxy/fastpay-certificate-outbox.js`)

PR tests = `test_fastpay_outbox_single_writer.js`, `test_fastpay_wal.js`, `test_fastpay_durable.js`; all 20 edge cases.

| id | head line | change | killed by PR tests | killed by edge | log 04 |
|---|---|---|---|---|---|
| M01 | L650 | `persist()` drops `assertLockHeld()` | single_writer | e10 (run 01 also e18) | L469-480 |
| M02 | L788 | `writeCheckpoint()` drops `assertLockHeld()` | none | e14 | L482-491 |
| M03 | L60 | no own-pid takeover | single_writer | e07 | L493-501 |
| M04 | L55 | stale test `>` → `<` | single_writer | e01-e06, e08 | L503-517 |
| M05 | L54 | drop `heldLocks` guard | single_writer | none | L519-526 |
| M06 | L295 | `close()` removes the lock unconditionally | single_writer | e12 | L528-536 |
| M07 | L247 | `'wx'` → `'w'` | single_writer | e01, e02, e04-e06, e08, e19, e20 | L538-553 |
| M08 | L273 | lost lock does not set `failed` | single_writer | e10 | L555-564 |
| M09 | L36 | EPERM treated as dead | none | none (**survives**) | L566-573 |
| M10 | L58 | fast pid takeover ignores the host | single_writer | none | L575-582 |
| M11 | L87 | `removeStaleLock()` skips the content re-check | none | e19, e20 | L584-593 |
| M12 | L57 | non-JSON lock treated as stale | none | e01, e02 | L595-604 |

## Timing flakes (`logs/03-timing-flakes.log`)

The first fresh-clone rerun (at `d121f88e`) failed one check, `node run_tests.js at headfix rc=1`, with no test name in
the transcript. To find the cause, `wallet-proxy/run_tests.js` was run on its own at base and at headfix, alternating,
8 times each, in the same container limits on the same 4-CPU host (it also runs a live validator). Both trees fail often,
on timing assertions, and the base fails more (L32-34): **base 6/8, headfix 4/8**. Base: `test_fastpay_hot_path.js` ×5 (L137
`total <= 500` ms, e.g. `"total":951`, L22-31), `test_rpc_connection_lifecycle.js` ×1. Headfix:
`test_fastpay_committee_quorum.js` ×2, `test_fastpay_hot_path.js` ×1, `test_fastpay_instant_push.js` ×1.
Three files failed only at headfix in that sample, and the PR touches `test_fastpay_committee_quorum.js` and
`server.js`, so each one was then run on its own, alternating base and headfix (L49-80):

| file | base failed | headfix failed |
|---|---|---|
| `test_fastpay_committee_quorum.js` (80 ms `timeoutMs` per committee call) | 8/75 | 5/75 |
| `test_fastpay_certificate_finality.js` (outbox must drain within a fixed 300 ms sleep) | 1/75 | 1/75 |
| `test_fastpay_instant_push.js` | 5/30 | 2/30 |

Every file that failed at headfix also fails at base, at a similar or higher rate, with the same messages.
A later unpublished runner attempt stopped on a sixth file (`test_read_replica_routing.js`, `RPC timeout`), so a
hand-picked list was not enough. Every `wallet-proxy/test_*.js` was then run alone at base and at headfix, alternating,
6 rounds (876 runs, L86-98), and the two files that failed only at headfix there were run alone 30 more rounds each
(L99-109). `flake-classify.sh` reads all per-file stress logs and prints the table (L110-120):

| file | PR touches it | base failed | headfix failed |
|---|---|---|---|
| `test_fastpay_certificate_finality.js` | no | 1/81 | 1/81 |
| `test_fastpay_committee_quorum.js` | yes (1 line) | 8/81 | 7/81 |
| `test_fastpay_hot_path.js` | no | 3/6 | 1/6 |
| `test_fastpay_instant_push.js` | no | 6/36 | 4/36 |
| `test_navswap_adapter.js` | no | 1/36 | 1/36 |
| `test_read_replica_routing.js` | no | 1/46 | 0/46 |
| `test_wallet_upstream_concurrency.js` | no | 0/36 | 2/36 |

The other 66 files never failed. `test_wallet_upstream_concurrency.js` is the only file that failed at headfix but not at
base. Its failing check is a wall-clock budget, `burst < FINALITY_HOLD_MS * 7` = 4200 ms, and the burst times are the
same at both trees (L107-109): base 3136-4031 ms, headfix 3123-3607 ms plus one run at 4564 ms. It runs the real proxy
(`require('./server')`, whose only PR change is an exit-time `closeFastpayCertificateOutbox()`, server.js L941-944 at head)
against a fixture validator, and has no outbox reference of its own. These are wall-clock budgets on a loaded host, not
something the PR causes.

The runner handles them: `review-run.sh` `official()` prints rc, the failing file and its assertion line for every
`run_tests.js` attempt. It retries only when an attempt stops on a file in `TIMING_FLAKES` (up to `OFFICIAL_TRIES=6`):
the 6 files with a base failure in the stress table, `test_rpc_connection_lifecycle.js` (base failure in the A/B, L15) and
`test_wallet_upstream_concurrency.js` (reason above). In `suite()` those files are retried up to 3 times, and other files
once. Every retry is printed as `FLAKE`. The PR's lock test and `test_fastpay_certificate_outbox.js` are not in the list.
`fresh-clone.sh` keeps the `SUITE`/`OFFICIAL` lines and, on failure, the full rerun log.

## Deviations

- Image: `node:20.20.2-bookworm` (full), not the slim tag first tried in prep. The slim image lacks `openssl` and
  `python3`, which `test_fastpay_rpc_v2.js` and `test_gate8*.js` need; CI runs on an Ubuntu host that has both.
- e19 and e20 were added after run 01 (M01 × e18 in run 01 showed the race). Run 04 is the recorded run with all 20
  cases and the final runner; run 01 (18 cases) and run 02 (20 cases, same results) are kept for the e18 observations.
- Wall-clock flakes are retried (`TIMING_FLAKES`, every retry printed; see Timing flakes). History: an unpublished run 03
  stopped on `test_read_replica_routing.js` before it was in the list, and the first fresh clone (at `d121f88e`) failed
  `run_tests.js` at headfix on a timing test; both led to the whole-suite stress in `logs/03-timing-flakes.log`.
- The e18 outcome is timing dependent: under M01 it caught two writers in run 01 but not in runs 02 or 04. e20 is the
  deterministic version.
