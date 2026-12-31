# PR #962 review: AlreadyVerified trust boundary, no-op finalization/pruning

Independent, reproducible Linux review of
[postfiatorg/postfiatl1v2 PR #962](https://github.com/postfiatorg/postfiatl1v2/pull/962)
("cobalt v2: eliminate per-block prune rebuilds and redundant ML-DSA-87 re-verification", secondfmaster),
+541 -41 in 4 files. The main question was whether any disk or peer input can reach
`TrustStored::AlreadyVerified` and so skip ML-DSA-87 signature verification.

Everything ran in throwaway Docker containers with memory, swap, CPU and time limits and `--network none`.
No live node, key, wallet or RPC was touched. The only write to postfiatl1v2 is one AI-disclosed COMMENT
review. The review-only tests in `edge/` are not part of the PR and were never pushed upstream.

| Pin | Commit |
| --- | --- |
| PR head reviewed (card pin) | `163138462d652d44fac59dfb20dd2d243d5b3563` |
| base = merge base (card pin) | `7ab5b1a8b00f258e249d877b927b1880b7f7113f` |

## Limitations

- Host: 4 cores. Every build and test container is capped at 3 CPUs, so the numbers here cannot be compared
  with the PR's 16-core figures.
- The PR's six-process release load benchmark was **not** re-run (claim U01). Timing here shows direction only
  (head faster or slower than base). It does not reproduce the PR's milliseconds.
- Only targeted suites ran: `postfiat-consensus-cobalt --lib v2::`, `postfiat-node --lib cobalt_v2_runtime::` and the
  `cobalt_v2_blocks` integration target. There was no full-workspace run.
- Time: about 6.2 h of container wall time in total, counting dev runs and debug builds at `CARGO_BUILD_JOBS=1`.
  That is close to the card's ~6 h cap. Test execution alone (suites, timing runs, mutant suites) took a fraction of that.
- The author kept pushing after the card pins: `06d0b76c` (03:40Z, +1 test in `sync_tests.rs`), `699f1077` (07:17Z,
  8 files) and `0e0c8913` (09:36Z). **None of them is covered by this review.** `logs/01-pins.log` lists them as
  drift, and `fresh-clone.sh` checks that each is a direct child of the previous one.

## Files

| File | What it does |
| --- | --- |
| `pins.sh` | Card pins, live PR head (later heads recorded as drift), merge base, diffstat, main drift, PR state. |
| `callsites.sh` | Every `TrustStored` / `AlreadyVerified` use and every rebuild/restore caller at base and head, with file:line. |
| `build.sh` | Toolchain, cgroup readback, `cargo fmt --check`, clippy, head and base test binaries (`CARGO_BUILD_JOBS=1`). |
| `tests.sh` | v2 / runtime / blocks suites at head and base; the PR's 5 new tests listed and passing at head, absent at base. |
| `edge/trust_edge.rs` | Review-only tests E1-E3. |
| `edge/e4_m8.rs` | Review-only test E4 (kills mutant M8). |
| `mutate.py`, `mutants.sh` | Eight safety mutants (M1-M8) applied to a copy of head, run, reverted and compared byte for byte. |
| `m8-kill.sh` | E1-E4 at head and under M8; E4 must fail under M8 on its own assertion. |
| `timing.sh`, `edge/timing_harness.rs` | Release build, 50-pruned-slot store, 3 CPUs, 5 alternating runs per pin, direction only. |
| `claims.tsv`, `claims.sh`, `claims-controls.tsv` | PR-description claims mapped to head file:line; 3 wrong rows that must FAIL. |
| `fresh-clone.sh` | Anonymous clone at a pinned commit: `sha256sum -c SHA256SUMS`, log results and script hashes, pins, claims, raw URLs, review. |
| `logs/` | Recorded runs. Each header names the script hashes it ran (`<file>=<first 16 hex of sha256>`). |
| `SHA256SUMS` | Checksums of every other file in this folder. |

Logs `03-build`, `04-tests` and `05-timing` are the last runs of those stages. They ran before the scripts were first
committed, as `build-dev02`, `tests-dev03` and `timing-dev01`. Their header hashes equal the committed `build.sh`,
`tests.sh`, `timing.sh` and `timing_harness.rs`, and `fresh-clone.sh` checks this for every log.

## Resource caps

| Cap | Script lines | Recorded readback |
| --- | --- | --- |
| memory 4500m | build.sh:29, :53; tests.sh:27, :57, :87; mutants.sh:21, :51, :60; timing.sh:20, :46, :105; m8-kill.sh:17, :44, :52 | `memory.max=4718592000`: 03-build.log:43-44, 04-tests.log:18-19, 05-timing.log:19-20 |
| swap 0 | same lines, `--memory-swap "$MEM"` | `memory.swap.max=0`: 03-build.log:43, 04-tests.log:18, 05-timing.log:19 |
| CPU 3 | build.sh:30, :54; tests.sh:28, :57; mutants.sh:51, :60; timing.sh:21, :46; m8-kill.sh:44, :52 | `cpu.max=300000 100000`: 03-build.log:46, 04-tests.log:21, 05-timing.log:22 |
| cargo jobs 1 | build.sh:56; mutants.sh:53; timing.sh:48; m8-kill.sh:46 | 03-build.log:6, 05-timing.log:5 (`CARGO_BUILD_JOBS=1`) |
| network none | build.sh:53 (bridge only for the one `cargo fetch --locked` step); tests.sh:57, :87; mutants.sh:51, :60; timing.sh:46, :105; m8-kill.sh:44, :52 | `network=lo` only: 04-tests.log:18, :22 |
| timeout | tests.sh:29 `TIMEOUT=1800`, :87; mutants.sh:60 `timeout 1800`; timing.sh:105 `timeout 900`; m8-kill.sh:52 | per-run `rc`/`wall` lines in each log |

## Trust-boundary map (`logs/02-callsites.log`)

- At head, `AlreadyVerified` is passed in exactly 2 call expressions (02-callsites.log:21-22). Both are private:
  `rebuild_from_snapshot` (slots.rs:4069, in fn at :4056) and the second, budget-eviction pass of
  `from_stored_state_with_trust` (slots.rs:4158, in fn at :4115) (log :27-28). Both run over frames this engine
  already holds in memory.
- The public cold-load entries `from_stored_state` and `from_stored_state_at` enter with `VerifyAll` (log :103,
  :105). `rebuild_from_snapshot`, `from_stored_state_with_trust`, `recover` and `verify_frame` are private (:106), and
  `TrustStored` is `pub(super)` (:24).
- `rebuild_from_snapshot` has 3 callers at head: `stage` slots.rs:1515, `install_view` slots.rs:4050 and
  `prune_finalized_outcome` sync.rs:851 (log :120-123). At base, the same 3 callers went through the public
  `from_stored_state_at` and re-verified every frame (log :113-115, :138).
- `AlreadyVerified` skips only `parsed.verify` (slots.rs:3784-3789). Chain, time and key-existence checks still run
  (log :167-168). In `restore_sync` it skips only the key-id binding (sync.rs:283) and the SignedTrustView signature
  (sync.rs:293-295). Owner/chain and pruned-metadata checks still run (log :205-206).
- Live peer intake verifies before anything is stored (log :316). A peer `Key` derives its id from the key itself
  (:249). A peer `View` is stored only after the owner's signature verifies (:266).

**Result:** no disk or peer path reaching `AlreadyVerified` was found. E1/E2 below, and mutants M1-M5, test this
directly.

## Results: suites (`logs/04-tests.log`, `logs/03-build.log`)

| Suite | base | head | PR claim | log |
| --- | --- | --- | --- | --- |
| consensus-cobalt lib `v2::` | 285 (284 + 1 alone) | 289 (288 + 1 alone) | 289 | 04:34, :43 |
| node lib `cobalt_v2_runtime::` | 49 | 50 | 50 | 04:54, :59 |
| `--lib cobalt_v2_blocks` (the PR's literal command) | 0 | 0 | 17 | 04:67 |
| `--test cobalt_v2_blocks` (where the 17 tests live) | 17 | 17 | 17 | 04:79, :84 |

- The PR's 5 new tests are absent at base and pass at head: 4 in `sync_tests.rs` and 1 in `cobalt_v2_runtime.rs`
  (04-tests.log:88-97).
- `cargo fmt --all -- --check` passes at head (03-build.log:70). `cargo clippy -p postfiat-consensus-cobalt -p
  postfiat-node --lib --tests -- -D warnings` exits 0 (:74). Toolchain: rustc/cargo 1.95.0 (:32, :39).
- **Finding:** the PR text's `cargo test -p postfiat-node --lib cobalt_v2_blocks` selects 0 tests. The 17 tests are
  in the integration target `crates/node/tests/cobalt_v2_blocks.rs` (`--test cobalt_v2_blocks`), which is
  identical at base and head.
- **Wall-clock note:** `v2::value_tests::cob_20_nested_cont_chains_scale_in_arrival_and_scrambled_order`
  (value_tests.rs:264, `elapsed < 1 s`, a file the PR does not touch) failed in the parallel debug run at both base
  and head, and passed when re-run alone (04-tests.log:27-30, :37-40). It is load-dependent and not a PR regression.

## Edge tests (review-only)

| Test | What it checks | head | log |
| --- | --- | --- | --- |
| E1 `review_edge_e1_tampered_signatures_rejected_after_already_verified_rebuild` | after an AlreadyVerified rebuild, a vote with one flipped signature bit is rejected live; flipped bits in stored frames are rejected by both cold-load entries | PASS | 06:16, 09:14 |
| E2 `review_edge_e2_tampered_peer_signed_view_rejected_on_restore` | a tampered peer SignedTrustView (3 variants) is rejected on restore and on live intake | PASS | 06:17, 09:15 |
| E3 `review_edge_e3_noop_prune_is_byte_identical_on_50_pruned_slots` | a no-op prune leaves the store byte-identical on 50 pruned slots, also after a cold restart | PASS | 06:18, 09:16 |
| E4 `review_edge_e4_restored_expired_check_is_compacted_not_unchanged` | a restored log still holding a signed CHECK at or below `pruned_checks_through` is compacted (CHECK dropped), not reported `Unchanged` | PASS | 09:17-18 |

## Mutants (`logs/06-mutants.log`, `logs/09-m8-kill.log`)

Each mutant changes one safety check in a copy of head with E1-E3 appended (`mutate.py`, exactly one occurrence),
then the whole `v2::` suite runs (the PR's 289 tests plus the edge tests) and the mutant is reverted and compared byte
for byte. Baseline: all 289 PR tests and E1-E3 pass (06-mutants.log:14-18). A test counts as a killer only if it
passed at the baseline and fails under the mutant. The untruncated panic message of every killer is in the log.
`cob_20` (wall-clock, see above) is labelled TIMING-ONLY and never counted as a kill.

| Mutant | Change (head file:line) | PR tests killing | Edge tests killing | log |
| --- | --- | --- | --- | --- |
| M1 | `from_stored_state_at` enters with AlreadyVerified (slots.rs:4110) | 4 | 2 (E1, E2) | 06:22-43 |
| M2 | live peer intake `verify_frame(.., AlreadyVerified)` (slots.rs:3763) | 6 | 1 (E1) | 06:47-71 |
| M3 | `from_stored_state_with_trust` ignores its trust argument (slots.rs:4125) | 4 | 2 (E1, E2) | 06:75-97 |
| M4 | `restore_sync` skips the key-id/public-key binding (sync.rs:283) | 2 | 0 | 06:101-115 |
| M5 | `restore_sync` skips SignedTrustView signature checks (sync.rs:293) | 1 | 1 (E2) | 06:119-132 |
| M6 | recovered fetched Amendment no longer marks `prune_amendments_dirty` (slots.rs:4254) | 1 | 0 | 06:136-147 |
| M7 | Unchanged fast path ignores `prune_amendments_dirty` (sync.rs:782) | 1 | 0 | 06:151-162 |
| M8 | Unchanged fast path ignores already-expired CHECKs, `!has_prunable_checks` removed (sync.rs:780-781) | 0 | 0 in the 8-mutant run; **E4** in 09 | 06:166-176; 09:27-34 |

**M8 survived the PR suite** and E1-E3 (06-mutants.log:174-176). It is not equivalent. Live intake drops a CHECK at or
below `pruned_checks_through` (slots.rs:3856-3860, the only place slots.rs compares a CHECK time with it), but cold
recovery keeps and indexes such a frame. So the guard matters for a restored log that holds one. E4
(`edge/e4_m8.rs`) builds exactly that log from a validly signed peer CHECK. At head the next prune returns
`Compacted` and drops the CHECK (09-m8-kill.log:13-18). Under M8 it returns `Unchanged` and E4 fails on that assertion,
not in setup, while E1-E3 still pass (09:27-37). A test like E4 in the PR would pin the guard.

## Timing direction (`logs/05-timing.log`)

Release build, 50 pruned slots (750 frames), `--cpus 3`, 5 alternating base/head runs per pin, medians with min/max
across runs (log :87-90). Direction only: the host was loaded (load 6-9, log :6 and per-run lines).

| Metric | base median (min-max) | head median (min-max) | direction |
| --- | --- | --- | --- |
| first_prune_ms | 624.835 (532.828-2167.176) | 12.852 (11.121-22.031) | head faster, ranges disjoint |
| noop_iter_ms (median of 20 per run) | 698.398 (667.478-1135.314) | 0.006 (0.006-0.006) | head faster, ranges disjoint |
| check_prune_ms | 1121.856 (518.150-1418.034) | 7.676 (6.408-11.602) | head faster, ranges disjoint |

## Claims (`logs/07-claims.log`, `logs/08-claims-controls.log`)

There are 26 source claims (C01-C26), each checked at head with a pinned pattern and line (`absent at base` where the
PR adds it; C26 = no Cargo.toml/Cargo.lock change): `claims ok=26 unsupported=4`, `RESULT fails=0`.
4 claims are **unsupported**:

- U01: the six-process benchmark (not re-run on a 4-core host)
- U02: the per-call time-split table (no committed raw data; only the direction is checked)
- U03: the adversarial model reviews (no public artifact)
- U04: the pre-run predictions (no public artifact)

Controls: 3 deliberately wrong rows (exists at base, absent pattern, changed file) all FAIL and `claims.sh` exits 1
(`CONTROL RESULT ok`).

## Clause-to-evidence table

| Card clause | Evidence |
| --- | --- |
| S1 pinned SHAs, diffstat | 01-pins.log (card pins, merge base, `4 files +541 -41`, later heads as drift) |
| S1 toolchain, cgroup limits | 03-build.log:32, :39, :43-46; cap table above |
| S1 fmt, clippy | 03-build.log:70, :74 |
| S1 targeted base/head tests; 5 new tests head-only and passing | 04-tests.log:34-97 |
| S2 every AlreadyVerified call site + rebuild/restore callers, file:line | 02-callsites.log; trust-boundary map |
| S2 >= 3 edge tests: tampered sigs, tampered SignedTrustView, byte-identical no-op prune | E1, E2, E3 (+ E4) |
| S3 >= 5 mutants applied and reverted, killed/survived with killing test; survivors handled | mutant table; 06-mutants.log, 09-m8-kill.log |
| S4 release timing, 50 pruned slots, 3 CPUs, >= 5 runs, direction | timing table; 05-timing.log |
| S4 every PR claim -> source + log, or unsupported | claims section; 07, 08 |
| S5 AI-disclosed COMMENT review | COMMENT review by darkmatter-sudo on PR #962, posted after this commit. Its id, state and first body lines, fetched anonymously, are in `logs/10-fresh-clone.log` section E |
| S5 scripts, edge tests, redacted logs, README, SHA256SUMS, fresh-clone transcript | this folder; `logs/10-fresh-clone.log` (added in a log-only child commit of the commit it checks) |
| Disclose 4-core limit and omitted 6-process benchmark | Limitations |

## Reproduce

```sh
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
bash pins.sh l1v2 && bash callsites.sh l1v2 && bash claims.sh l1v2
bash build.sh l1v2 scr out-build          # hours at CARGO_BUILD_JOBS=1; needs the local image rust:1.95.0-bookworm
bash tests.sh scr out-build out-tests
bash timing.sh l1v2 scr out-timing
bash mutants.sh l1v2 scr out-mut && bash m8-kill.sh l1v2 scr out-m8
bash fresh-clone.sh <pft-ledger-stats commit> [<review id>]
```

Prepared by an AI coding agent operated by darkmatter-sudo.
