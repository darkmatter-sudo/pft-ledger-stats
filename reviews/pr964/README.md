# PR #964 review: COB-20 K-scaled allowances, COB-11 PQ in-force rules, #957 trust-view decode

Independent, reproducible Linux review of
[postfiatorg/postfiatl1v2 PR #964](https://github.com/postfiatorg/postfiatl1v2/pull/964) (secondfmaster),
+3753 -147 in 16 files. The PR closes seven follow-ups from #955, #956 and #957.

Everything ran in throwaway Docker containers with memory, swap, CPU and time limits and `--network none`.
No live node, key, wallet or RPC was touched. The only write to postfiatl1v2 is one AI-disclosed COMMENT
review. The review-only tests in `edge/` are not part of the PR and were never pushed upstream.

| Pin | Commit |
| --- | --- |
| PR head reviewed (card pin) | `1e5eec933113491f38e8627f893045993298547b` |
| base = merge base (card pin) | `e066ca43528ac9e77a64a7e3576026af0212b0f9` |
| merge commit on main (2nd parent = card head) | `5c500a6ae16cd13f1f40fc0e876cafd46164c79d` |

**Drift:** none on the PR head (`logs/01-pins.log:8`). The PR was merged at 2026-12-31T15:11:09Z, after the card was
written and before this review was posted (`01-pins.log:68`). The merge commit's second parent is the card head and
every PR file is byte-identical at head and merge (`01-pins.log:58-66`), so the results below apply to main as merged.
The review is therefore a post-merge review.

## Limitations and deviations

- Host: 4 cores. Builds and suites run at `--cpus 3`, red-green test runs at `--cpus 2`; debug builds at
  `CARGO_BUILD_JOBS=1`. Total container time was about 5 h (dev and recorded runs), inside the card's ~6 h cap.
- **Fail-before is assertion-based for items 1, 3, 4 and 6 only.** For items 5 and 7 every PR test calls an API that
  is new at head (`mark_block_final_at`, `GenesisConfig.find_delay_ms`, `CobaltState::active_mut`), so base does not
  compile with the PR test files spliced in (`logs/04-redgreen.log:72`, `:76`). These rows are labelled COMPILE-RED,
  not ASSERT-RED. Item 5's blocks-level test `followup_956_2_sequential_4_to_8_to_16_applies_identically_in_one_or_two_blocks`
  passes at base (`04-redgreen.log:128`).
- Item 2 is test-only (no production change); its test passing at base is the expected result (`04-redgreen.log:107`).
- **Timing-only failures:** `followup_955_2_...` and `review_964_point2_...` use the transport helper `until()` with a
  5 s wall-clock deadline (`crates/network/src/cobalt_v2/tests.rs:92` at head). In debug builds on capped CPUs they hit
  that deadline: at 3 CPUs 2/10 and 8/10 runs passed, at 2 CPUs 3/10 and 1/10; with a review-only build whose deadline
  is 60 s, 10/10 and 10/10 passed (`logs/timing-summary.tsv`, `logs/07-timing.log:94-95`). In the recorded suite run
  `followup_955_2` failed once in the unfiltered network run and is labelled TIMING-ONLY (`05-tests.log:48-51`).
  Every non-pass was the deadline panic and nothing else.
- **Surviving mutants:** M4 (`cobalt_v2.rs:626`) and M5 (`cobalt_v2.rs:657`) survive the whole PR suite; only the
  review-only edge test E3 kills them (`logs/06-mutants.log:113-116`, `:130-133`). Details below.
- `logs/03-build.log` (build) and `logs/07-timing.log` ran before the scripts' freeze commit; their header hashes
  equal the committed `build.sh` and `timing.sh`, and `fresh-clone.sh` checks that.

## Card clauses

| Card step / requirement | Where |
| --- | --- |
| 1. Pin head and base, record drift | `pins.sh`, `logs/01-pins.log:8` (no drift), `:11` (merge base), `:37` (16 files +3753 -147), `:58-66` (merge) |
| 1. Map 7 follow-ups to file:line, test, target | `map_pr964.py`, `map.tsv` (33 rows), `logs/02-map.log`, table "Item map" in `results.md` |
| 2. Build in capped containers | `build.sh`, `logs/03-build.log:6`, `:33` (cgroup readback `memory.max=4718592000 memory.swap.max=0 cpu.max=300000 100000`) |
| 2. Every named regression test at head; base + PR test files; labels | `redgreen.sh`, `splice.py`, `logs/04-redgreen.log`, `logs/redgreen.tsv` (20 tests) |
| 3. Touched targets with counts, timing-only labelled | `tests.sh`, `logs/05-tests.log`, `logs/counts.tsv` (8 suites) |
| 4. Boundary, K-removal-to-1, restart checks + controls on mutated copies | `edge/k_edge.rs` (E1-E3), `mutate.py`, `mutants.sh`, `logs/06-mutants.log` |
| 5. COMMENT review, README tables, raw logs, SHA256SUMS, fresh clone | this README, `results.md`, `logs/`, `SHA256SUMS`, `fresh-clone.sh` |

## Results (full tables in `results.md`)

`results.md` is rebuilt by `tables_pr964.py` from `map.tsv`, `logs/redgreen.tsv`, `logs/counts.tsv` and
`logs/06-mutants.log` only; `fresh-clone.sh` rebuilds it on an anonymous clone and compares the sha256.

Red-green, 20 PR tests, each run alone (`04-redgreen.log:170`): ASSERT-RED 6, COMPILE-RED 11, GREEN-AT-BASE 3; all 20
PASS at head.

| Item | Follow-up | Fail-before at base |
| --- | --- | --- |
| 1 | #955 #1 K-scaled allowance only for members | ASSERT-RED `followup_955_1_only_members_get_k_scaled_allowance` (`04-redgreen.log:103`) |
| 2 | #955 #2 multi-subset holder + 5-round catch-up | test-only, GREEN-AT-BASE (`:107`) |
| 3 | #955 #3 downward K removal rescales scores | ASSERT-RED (`:111`) |
| 4 | #956 #1 may_vote U_cap >= 255*P coupling | ASSERT-RED `followup_956_1_...` (`:124`) and `review_964_point3_...` (`:131`) |
| 5 | #956 #2 PQ proof step vs value in force | COMPILE-RED only (`:72`); blocks-level test GREEN-AT-BASE (`:128`) |
| 6 | #956 #3 invalid ratified setting -> rules_known = false | ASSERT-RED `followup_956_3_...` (`:141`) and `review_964_r2_point3_...` (`:154`) |
| 7 | #957 #1 apply_post_c_block skips empty trust-view decode | COMPILE-RED only (`:76`) |

Test counts at head (`logs/counts.tsv`), all pass except the one TIMING-ONLY row:

| Suite | Listed | Passed | PR claim (at 169512b2) |
| --- | --- | --- | --- |
| postfiat-network --lib `cobalt_v2::` | 57 | 57 | 54 (+4 added, -1 old name removed) |
| postfiat-network --lib (all) | 80 | 79 + 1 TIMING-ONLY | - |
| postfiat-consensus-cobalt --lib `v2::` | 303 | 303 | 290 (+14, -1) |
| postfiat-consensus-cobalt --lib (all) | 413 | 413 | - |
| postfiat-node --lib `cobalt_v2_runtime` | 54 | 54 | 49 (+5) |
| postfiat-node `cobalt_v2_blocks` | 18 | 18 | 17 (+1) |
| postfiat-node `cobalt_v2_catchup` | 1 | 1 | 1 |
| postfiat-node `cobalt_v2_six_process` | 7 | 7 | 7 |

Review-only edge tests (`edge/k_edge.rs`, appended to `crates/network/src/cobalt_v2/tests.rs` in a scratch copy):

| Edge | Checks | At head | Control: fails under |
| --- | --- | --- | --- |
| E1 | budget boundary across K 300 -> 1: a score of exactly 2904 points rescales to 512 and is kept; 2904.001 rescales (ceil) to 512.001 and drops | PASS | M1 M2 M3 |
| E2 | K 300 -> 0 clamps to K = 1 (threshold 512); ceil rescale 601000 * 512 / 2904 -> 105962; two-step 300 -> 150 -> 1 within 0.001 point of one-step | PASS | M1 M2 M6 |
| E3 | restart parity: same allowances whichever of `set_coin_participants` / `set_active_coin_keys` runs first | PASS | M4 M5 |

Seven mutants of `crates/network/src/cobalt_v2.rs` (`06-mutants.log`), each applied exactly once, built, run and
reverted byte-identically: M1, M2, M3, M6, M7 are killed by PR tests; **M4 and M5 survive the PR suite** and are killed
only by E3.

## Review notes (posted as the COMMENT review)

Posted 2026-12-31T21:44:00Z as review `6579037477`, state COMMENTED, `commit_id` = card head `1e5eec93`:
<https://github.com/postfiatorg/postfiatl1v2/pull/964#pullrequestreview-6579037477>
(API: <https://api.github.com/repos/postfiatorg/postfiatl1v2/pulls/964/reviews/6579037477>).

1. Non-view coin participants are covered only in one setter order. Dropping the `coin_participants` arm in
   `set_coin_participants` (M4, `cobalt_v2.rs:626`) or in the rescale loop of `set_active_coin_keys` (M5,
   `cobalt_v2.rs:657`) passes all 57 PR `cobalt_v2::` tests. E3 shows both orders must give the same allowance.
2. The `until()` 5 s deadline (`cobalt_v2/tests.rs:92`) makes `followup_955_2` and `review_964_point2` flaky in debug
   builds on 2-3 CPUs; a 60 s deadline passed 40/40.
3. Items 5 and 7 have no assertion-level fail-before; item 5's blocks-level test passes at base.
4. The PR body still names two tests by their old names (`02-map.log:35`, `:87`) and cites `tick_batch`, which has no
   changed lines at head (`02-map.log:77`).

## Files

| File | What it does |
| --- | --- |
| `pins.sh` | Card pins, live PR head, merge base, diffstat, main drift, merge commit and PR state. |
| `map_pr964.py`, `map.tsv` | The seven follow-ups -> production fn file:line with diff-line counts, tests and targets. |
| `build.sh` | Toolchain, cgroup readback, `cargo fmt --check`, clippy on 4 crates, head test binaries. |
| `redgreen.sh`, `splice.py` | PR test functions spliced into base; COMPILE-RED / ASSERT-RED / GREEN-AT-BASE per test, each run alone at base and head. |
| `tests.sh` | 8 suites at head with counts, reconciliation with the PR's claimed counts, timing-only re-runs. |
| `timing.sh` | The two deadline tests x10 at 3 and 2 CPUs, and x10 with a 60 s deadline build. |
| `edge/k_edge.rs`, `mutate.py`, `mutants.sh` | Edge tests E1-E3 and seven mutants M1-M7 with kill/survive accounting. |
| `tables_pr964.py`, `tests/` | Builds `results.md` from the stage outputs; unit tests with controls. |
| `fresh-clone.sh` | Anonymous clone at a pinned commit: SHA256SUMS, log results, script hashes, result-table hash, pins, raw URLs, review. |
| `logs/` | Recorded runs 01-07 (each ends `RESULT fails=0`) and the stage outputs `redgreen.tsv`, `counts.tsv`, `timing-summary.tsv`. |
| `SHA256SUMS` | Checksums of every other file in this folder. |

## Reproduce

```
bash reviews/pr964/fresh-clone.sh <pft-ledger-stats commit> [<review id>]
```

The full builds and suites take hours at `CARGO_BUILD_JOBS=1`; each script's usage line is in its header.
