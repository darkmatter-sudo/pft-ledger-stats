# PR #756 review: fee-sizing benchmark suite

Independent Linux reproduction of [postfiatorg/postfiatl1v2 PR #756](https://github.com/postfiatorg/postfiatl1v2/pull/756)
(head `f45e96af2739ea0bb63988d339c5afb59231a77a`, base `13a1affac19915333bf46854d352a5d45d9dff2f`).
The PR was merged at this head on 2026-12-15T03:21Z, before this review started, so the GitHub review is a
post-merge COMMENT.

Prepared by an AI coding agent operated by darkmatter-sudo.

## Pins

| item | value |
|---|---|
| base | `13a1affac19915333bf46854d352a5d45d9dff2f` |
| PR head | `f45e96af2739ea0bb63988d339c5afb59231a77a` |
| Rust image | `rust:1.95.0-bookworm` = `rust@sha256:6258907abe69656e41cd992e0b705cdcfabcbbe3db374f92ed2d47121282d4a1` (`logs/01-review-run.log` L17) |
| host | 4 vCPU (AMD EPYC), 7.8 GiB RAM, Ubuntu 22.04, kernel 5.15 (benchmarks capped at 3 CPUs, 5500 MB) (`logs/01-review-run.log` L15-16) |

## What the runner does

`review-run.sh <postfiatl1v2 clone> <empty scratch dir> <empty out dir>` prints `CHECK ok/FAIL` lines and ends
with `RESULT fails=N` (exit 0 only if N=0). Reproduction discrepancies are printed as `FINDING` /
`DISCREPANCY` lines and are not counted as failures.

1. Guard, pins and environment (commits present, base is the merge-base, tool preflight).
2. Non-test diff of the PR: any change to consensus, replay or fee code/constants.
3. Report and PR-description figures recomputed from the committed baseline (`claims.py`).
4. Offline unit tests of `compare.py` / `claims.py`, the 13/15-row guard test (`tests/guard_test.sh`) and
   the probe crate for the PR's `run/measure.rs` (percentile formula, state-drift assertion).
5. Release build of the pinned head (`--locked`; network for crates.io only).
6. The PR's stated checks: `cargo fmt --check`, `cargo clippy -D warnings`, measurement test count.
7. Three runs of `benchmarks/fee-sizing/run` as committed (`--cpus 3`, `--network none`), stdout JSONL and
   stderr kept separately.
8. Comparison with the committed baseline (`compare.py`, stated tolerance x2): deterministic fields exactly,
   latency ratios, rank-order agreement, run-to-run spread, absolute timings -> `comparison.csv`.
9. Eight Rayon workers (the script's setting) vs the 3-CPU cap.
10. Live node untouched (`docker inspect` before/after).

`replay-fee-run.sh <postfiatl1v2 clone> <empty scratch dir>` is a supplement for the PR description's
"18/18 replay/fee tests": it runs the non-ignored tests selected by the name filters `replay` and `fee` and by
the pre-existing test modules the PR touched, using the release test binaries that `review-run.sh` step 5 built
(file names as in `logs/01-review-run.log` L197-200), executed directly. It does not call cargo because
`crates/node/build.rs` declares `rerun-if-changed=../../.git/HEAD`, a path that does not exist in a git worktree
(`.git` is a file there), so every cargo call in a worktree rebuilds `postfiat-node` (~1 h on this host).

Cargo runs only in throwaway containers (`--rm`, CPU/memory capped, `nice 15`). The release build of
`postfiat-node` tests needs more than 4 GB per rustc process at opt-level 3, so the build and the runs were
done on a host with 5500 MB available to the container.

## Results

Recorded run `logs/01-review-run.log` (2026-12-15T12:30:57Z - 19:57:44Z): 30 `CHECK ok`, 0 `CHECK FAIL`,
`RESULT fails=0` (L348), `EXIT=0` (L349). Supplement `logs/02-replay-fee-run.log`: 28 `CHECK ok`, 0 `CHECK FAIL`,
`RESULT fails=0` (L72), `EXIT=0` (L73). A first supplement run (kept in the local run log, not published)
failed only `pq_payment_local_chain_tests::six_validators_finalize_and_replay_the_published_hop`, with
`cannot run the Go cross-check verifier: set GO_BIN to a Go 1.25.1 binary` (the test runs `go run` on
`tools/pft-binius-shielded-pq/go-verifier`, which needs Go and a module download). The recorded run skips that
one test by exact name and prints the reason (02 L11-12). It is not part of the PR diff.

| step | result | log:line |
|---|---|---|
| 1. pins, base is merge-base, worktree mtimes, environment | 4 CHECK ok | 01 L9-14, L15-21 |
| 2. non-test diff: consensus, replay, fee | only test modules and the benchmark helper changed; 5 fee-rule files named by the report unchanged; 0 added fee/consensus/replay lines outside tests | 01 L23-57 |
| 3. report + PR figures from the baseline | 99 claims, 0 discrepancies; 4 literal floors (Findings) | 01 L59-165 |
| 4. script tests, 13/15-row guard, measure.rs probe | compare/claims unit tests ok; guard: 14 rows exit 0, 13/15/0 rows and a cargo failure exit non-zero, caller RAYON=3 overridden to 8; probe: drift in warm-up or timed sample panics, p50/p95 = samples 20/38 | 01 L167-190 |
| 5. release build of the head (`--locked`) | ok | 01 L192-200 |
| 6. stated checks | `cargo fmt --check` exit 0, 0 diff lines; clippy `-D warnings` exit 0, 0 warnings, 0 errors; 9/9 measurement tests listed | 01 L202-217 |
| 6b. PR's "18/18 replay/fee tests" | the PR does not name the 18 tests; non-ignored tests run per selection, all passed: name filter `replay` 25 (execution) + 86 (node lib) + 9 (node bin, 1 skipped: Go); `fee` 19 + 39 + 5; modules the PR touched: `governance_amendment_replay_tests::` 6, `recovery_v2::` 18, `navcoin_vault_safety::` 15, `fastswap_service::tests::` 27. 249 passed, 0 failed (selections overlap) | 02 L15-66 |
| 7. three runs of `benchmarks/fee-sizing/run` as committed | 3/3 exit 0, 14 rows each, 9/9 tests passed each | 01 L219-261 |
| 8. comparison with the baseline (x2 tolerance) | 0 deterministic discrepancies in 42 run rows; 30 of 42 p50 values outside x2 (hardware, see below); Spearman 0.9736 / 0.9121 / 0.9912 | 01 L263-328 |
| 9. eight Rayon workers vs the 3-CPU cap | both passes produced the 3 proof rows | 01 L330-338 |
| 10. live node untouched | same containers, state, start time, restart count; no rust container left | 01 L340-346 |

### Three runs vs the baseline (`logs/comparison.csv`)

Absolute latency depends on hardware: this host is a 4-vCPU KVM guest capped at 3 CPUs, the baseline was
captured on a 32-thread EPYC host (report L48). Latency outside the x2 tolerance is reported, not failed.
Payload bytes, state delta, floor, warm-up count and sample count matched the baseline in all 42 run rows
(`logs/01-review-run.log` L326-328).

| family | baseline p50 ms | run p50 ms (1 / 2 / 3) | p50 ratio min - max | outside x2 | p50 spread | deterministic fields |
|---|---:|---|---|---:|---:|---|
| asset_orchard_egress | 77.478 | 245.677 / 301.493 / 239.480 | x3.09 - x3.89 | 3/3 | 25.24% | match x3 |
| asset_orchard_swap | 77.690 | 298.624 / 328.249 / 264.804 | x3.41 - x4.23 | 3/3 | 21.25% | match x3 |
| everyday | 0.294 | 0.686 / 0.777 / 0.663 | x2.26 - x2.65 | 3/3 | 16.70% | match x3 |
| fastpay_certificate | 1.486 | 2.979 / 2.790 / 2.859 | x1.88 - x2.00 | 1/3 | 6.62% | match x3 |
| fastpay_unwrap | 1.333 | 2.723 / 2.851 / 2.460 | x1.85 - x2.14 | 2/3 | 14.34% | match x3 |
| fastswap | 19.541 | 49.070 / 99.623 / 38.304 | x1.96 - x5.10 | 2/3 | 124.96% | match x3 |
| governance | 1.478 | 3.029 / 8.362 / 2.558 | x1.73 - x5.66 | 2/3 | 191.58% | match x3 |
| nav_mint | 0.654 | 0.633 / 0.524 / 0.638 | x0.80 - x0.98 | 0/3 | 18.07% | match x3 |
| nav_reserve | 325.363 | 729.195 / 907.240 / 804.598 | x2.24 - x2.79 | 3/3 | 22.13% | match x3 |
| nft_mint | 0.243 | 0.487 / 1.235 / 0.626 | x2.00 - x5.08 | 3/3 | 119.52% | match x3 |
| nft_offer | 0.264 | 0.482 / 0.548 / 0.587 | x1.82 - x2.22 | 2/3 | 19.30% | match x3 |
| orchard | 19.866 | 67.389 / 117.678 / 41.202 | x2.07 - x5.92 | 3/3 | 113.48% | match x3 |
| root_payment | 1.734 | 3.040 / 3.183 / 3.138 | x1.75 - x1.84 | 0/3 | 4.54% | match x3 |
| transparent | 0.217 | 0.558 / 0.575 / 0.505 | x2.33 - x2.65 | 3/3 | 12.60% | match x3 |

- 30 of 42 p50 values are more than x2 slower than the baseline; only `nav_mint` is faster (x0.80-x0.98).
- Rank order of the 14 families by p50 vs the baseline: Spearman 0.9736 / 0.9121 / 0.9912; 6 / 8 / 4 positions
  differ, families listed at `logs/01-review-run.log` L323-325.
- Run-to-run p50 spread is above 100% of the median for `governance` (191.58%), `fastswap` (124.96%), `nft_mint`
  (119.52%) and `orchard` (113.48%) on this shared 3-CPU host, so single-run ratios for those rows are noisy.
- Step 9: with the 3-CPU cap, one extra pass each gave p50 236.0 / 217.2 / 37.4 ms at `RAYON_NUM_THREADS=8`
  and 352.4 / 318.4 / 50.6 ms at 3 (asset_orchard_swap / asset_orchard_egress / orchard, L331-337). One pass
  each and within the run-to-run spread above, so this does not show that 8 workers on 3 CPUs is faster; it
  shows that the script's fixed 8 (the caller's value is overridden, L178) also completes under a 3-CPU cap.

### Findings

- Four benchmark floors are passed to `measure()` as literals rather than read from the fee code
  (line numbers at head `f45e96af2739ea0bb63988d339c5afb59231a77a`):
  - `crates/node/src/empirical_fastswap_tests.rs:55` `2` (fastswap); guarded by
    `assert_eq!(prepared.effects.fee_burns[0].amount_atoms, 2)` at line 49.
  - `crates/node/src/tests/empirical_fee.rs:111` `0` (asset_orchard_swap); guarded by
    `assert_eq!(swap.fee, 0)` at line 107.
  - `crates/node/src/tests/empirical_fee.rs:157` `0` (asset_orchard_egress); no guarding assert.
  - `crates/node/src/tests/governance_amendment_replay_tests.rs:1063` `0` (governance); no guarding assert.
  The two unguarded floors would keep reporting `0` if the fee rule for those actions changed. The orchard
  family instead uses `orchard_minimum_fee_for_action(..)` (`empirical_fee.rs:19`).
- The PR description's "18/18 replay/fee tests" does not say which tests. `recovery_v2::` is the only
  selection here with exactly 18 non-ignored tests (`logs/02-replay-fee-run.log` L50-52); the name filters
  `replay` and `fee` select 120 and 63 (L15-42). Naming the command in the PR text would make the count checkable.
- Measured latency on this host is x1.7-x5.9 the baseline p50 for 13 of 14 families (see the table above);
  payload, state delta and floors are hardware-independent and matched exactly.
- Reproduction note, not part of the PR: `crates/node/build.rs` declares
  `cargo:rerun-if-changed=../../.git/HEAD`. In a git worktree `.git` is a file, so the path never exists and
  every cargo call rebuilds `postfiat-node`. Each `benchmarks/fee-sizing/run` here took 4614-4663 s
  (`logs/01-review-run.log` L220, L234, L248); each recompiled `postfiat-node` for about 65 min
  (`logs/run1.stderr` L17-18, same lines in `run2.stderr` and `run3.stderr`), and the tests took about 720 s
  (`logs/01-review-run.log` L226-232).

### Claim-to-evidence table

`claims.py` recomputes every figure in the report and the PR description from the committed
`baseline-20261215.jsonl` (step 3, `logs/01-review-run.log` L59-159): 99 claims, 0 discrepancies (L159).

| claim | source | baseline rows | log:line | result |
|---|---|---|---|---|
| results table, 14 families x payload, state delta, p50, p95, floor, relative cost (84 cells) | report L11-24 | L1-L14 | L60-143 | all ok |
| NAV reserve p50 325.36 ms, 1,499x transparent, floor 37 vs 22 | report L5 | L6, L9 | L144-146 | ok |
| FastPay certificate has the largest state delta, 49,436 B | report L5 | L1-L14 | L147 | ok |
| every measured Orchard path accepted zero fees | report L5 | L10-L12 | L148 | floors 0/0/0; governance is also 0 (see Findings) |
| 14 cases, 3 warm-ups + 40 timed successes, 560 observations | report L50 | L1-L14 | L149-151 | ok |
| nearest-rank p50/p95 = samples 20 and 38 | report L50 | L1-L14 | L152 | ok (all 14 rows) |
| eight Rayon workers | report L48 | run script L5 | L153 | ok (see step 9) |
| PR description: NAV reserve, asset Orchard, FastSwap, FastPay, 14 families / 560 observations | PR #756 body | L1-L14 | L154-158 | ok |

### Log hashes

`SHA256SUMS` lists every file of this folder (`sha256sum -c SHA256SUMS` from `reviews/pr756`). Logs:

| file | sha256 |
|---|---|
| `logs/01-review-run.log` | `eb1fe16f71cb9f96f5aee2548b32c12a4609299dab410e89d7b13a70a8607723` |
| `logs/02-replay-fee-run.log` | `5bf72c52c552fcf2254572c0040de1154a05ac76b6edd32629bfb284147b33e5` |
| `logs/claims.txt` | `cdfd410f52903dcaabef2da0af2709558678a6502d4950d2b28ecded57c1e620` |
| `logs/compare.txt` | `b98dca363733e6bf1e01f4338253ed413537c89a90cdb2a800a791ba33e48f9b` |
| `logs/comparison.csv` | `7ab9fcded3b86149f793ef58e6713dcd54635e7d68f961095385eaf2baca6f8f` |
| `logs/run1.jsonl` | `3468c4efadf1ad8b49fb299ea6d8031ec62729363fc815aa215b7d6377015176` |
| `logs/run1.stderr` | `245f89dcb73ba2238c4de9104dbbf8517197bb1d230d84e9d7d25dd49ff89a33` |
| `logs/run2.jsonl` | `4ff2991963076bf010c1628c8dde138ae37ef4e6eb36b970a37ef7ef7ad945ff` |
| `logs/run2.stderr` | `eda02e0e1543284108df5d992dab8fef083496f5577320382d39b6f9c8e11a4a` |
| `logs/run3.jsonl` | `b2efdb8632e590b7a560a34a006d225d0332b604c3054560ef8a37e94dca5bb0` |
| `logs/run3.stderr` | `fb25f2857a2b81ccc43a4043dcf01653374458ba2ea556fb52e6df712e8c8591` |
| `logs/rayon8.jsonl` | `0217710406337e0014b12d752b45961bfa42df4cd17180e7e9e12148dc18a790` |
| `logs/rayon3.jsonl` | `8a7f7ceb025889a629971d478e864681eb65ffeec7216487807c758ba8ee7016` |

### Fresh clone

`fresh-clone.sh <commit>` clones this repo anonymously at a pinned commit, checks `SHA256SUMS`, downloads the
PR's baseline, report and run script as raw files pinned to the PR head (sha256-checked), reruns the unit tests,
the row-guard test, `claims.py` and `compare.py` from the clone, requires `claims.txt`, `compare.txt` and
`comparison.csv` to be reproduced byte for byte, and checks that every file of the folder returns HTTP 200 as a
raw URL pinned to the commit. Its transcript for the commit that adds this folder is `logs/03-fresh-clone.log`,
added by the next commit (which changes nothing else).
