## Summary

Fixes the measured `O(finished_slots)` per-block CPU scaling blocker discovered during Issue #925 Item #2 load testing (`#925#issuecomment-8239183965`), where populated stores (50–100 pruned slots) and confirmed `3.67 MiB` `CHECK` floods stalled Cobalt v2 amendment ratification (`0/2` ratified, `148–242 s` Cobalt CPU per validator over 125 s).

### Root Cause & Baseline Time Split (`main` `7ab5b1a8`, `--release`, `pfrp2`)

On every L1 block (~5 blocks/s), `CobaltV2BlockNode::commit_block()` calls `mark_block_final()` and `prune_finalized()`:
1. `SlotsEngine::prune_finalized()` (`sync.rs:730`) only returned early when `pruned_slots.is_empty() && pruned_checks_through.is_none()`. Once any slot or `CHECK` had ever been pruned, every L1 block cloned `StoredState`, scanned every retained frame, and called `rebuild_from_snapshot()` -> `Self::recover()`, re-verifying every retained ML-DSA-87 proof frame (`~18 × finished_slots`) and `SignedTrustView` from genesis even when zero slots or `CHECK`s changed.
2. `CobaltV2Node::mark_block_final()` and `CobaltV2Node::prune_finalized()` (`cobalt_v2_runtime.rs:868-888`) each cloned `self.engine.stored_state()` twice and performed full byte-wise `==` comparisons on every L1 block (5 full `StoredState` clones/block combined).

Baseline per-call time split on unmodified `7ab5b1a8` (`--release`):
| Case | Frames | Bytes | `stored_state()` clone 1× | `parse_run` all | `ML-DSA-87 verify` all | `mark_block_final + prune_finalized` no-op | Real 15s `CHECK` prune |
|---|---|---|---|---|---|---|---|
| `50` pruned slots | `750` | `3.59 MiB` | `0.502 ms` | `0.076 ms` | **`279.053 ms` (94.5%)** | **`295.468 ms`** | **`282.494 ms`** |
| `100` pruned slots | `1,500` | `7.18 MiB` | `0.953 ms` | `0.182 ms` | **`550.658 ms` (97.6%)** | **`564.382 ms`** | **`560.743 ms`** |
| `4 × 3.67 MiB` confirmed `CHECK` | `4` | `14.70 MiB` | `3.442 ms` | `3.008 ms` | **`51.129 ms`** (+ `~290 ms` `recover` re-indexing 262,140 pairs) | **`345.124 ms`** | — |

### Changes (4 files, zero wire/disk format or `Cargo.toml`/`Cargo.lock` changes)

- **[`crates/consensus_cobalt/src/v2/sync.rs`](https://github.com/secondfmaster/postfiatl1v2/blob/163138462d652d44fac59dfb20dd2d243d5b3563/crates/consensus_cobalt/src/v2/sync.rs):**
  - Added `PruneOutcome { Unchanged, MetadataOnly, Compacted }` and `SlotsEngine::prune_finalized_outcome()` (`prune_finalized()` preserved as wrapper).
  - Exact `O(1)` no-op return (`PruneOutcome::Unchanged`) when `pruned_checks_through` does not advance, `self.checks.first_key_value()` has no `time <= next_pruned_checks_through`, no listed slots are newly prunable, and `!self.prune_amendments_dirty`.
  - Exact `PruneOutcome::MetadataOnly` fast path when only `pruned_checks_through` advances with zero frames dropped or slots pruned.
  - Updated `restore_sync` to accept private `TrustStored` while keeping all structural invariants active on every path.
- **[`crates/consensus_cobalt/src/v2/slots.rs`](https://github.com/secondfmaster/postfiatl1v2/blob/163138462d652d44fac59dfb20dd2d243d5b3563/crates/consensus_cobalt/src/v2/slots.rs):**
  - Added `SlotsEngine::mark_block_final_changed()` (`mark_block_final()` preserved as wrapper) returning whether durable state (`final_block_z`, `used_through`, or `listed_amendments`) actually changed.
  - Added private `pub(super) enum TrustStored { VerifyAll, AlreadyVerified }`:
    - Public `from_stored_state` and `from_stored_state_at` **always** enter with `TrustStored::VerifyAll` (zero weakening of cold/disk recovery).
    - Private `rebuild_from_snapshot` (called only from `stage()`, `install_view()`, and `prune_finalized_outcome()` on snapshots derived strictly from the live already-authenticated engine) and the 2nd+ budget-eviction loop pass of `from_stored_state_with_trust` use `TrustStored::AlreadyVerified` to skip redundant ML-DSA-87 signature re-verification while retaining all chain, timestamp, key-existence, and structural checks.
  - Tracked `fetched_amendments` and `prune_amendments_dirty` (atomically saved/restored in `StageUndo`; dirtied on live `Amendment(a)` arrival, recovered `Amendment(a)`, and pending-pair removal when fetched amendments exist; cleared after compaction/scan).
- **[`crates/node/src/cobalt_v2_runtime.rs`](https://github.com/secondfmaster/postfiatl1v2/blob/163138462d652d44fac59dfb20dd2d243d5b3563/crates/node/src/cobalt_v2_runtime.rs):**
  - `CobaltV2Node::mark_block_final` and `CobaltV2Node::prune_finalized` consume `mark_block_final_changed` / `prune_finalized_outcome`, eliminating 4 redundant per-block `stored_state()` clones/comparisons and skipping `self.stored` re-hashing on `MetadataOnly`.
- **Regression tests** in [`sync_tests.rs`](https://github.com/secondfmaster/postfiatl1v2/blob/163138462d652d44fac59dfb20dd2d243d5b3563/crates/consensus_cobalt/src/v2/sync_tests.rs) and [`cobalt_v2_runtime.rs`](https://github.com/secondfmaster/postfiatl1v2/blob/163138462d652d44fac59dfb20dd2d243d5b3563/crates/node/src/cobalt_v2_runtime.rs):
  - `noop_mark_block_final_and_prune_do_zero_rebuilds_and_zero_verifies`
  - `real_prune_skips_redundant_sig_verifies_and_matches_cold_recovery` (asserts 0 verifies during in-memory prune, byte-identical `full_memory_snapshot()` against `VerifyAll` cold recovery, and end-to-end `from_stored_state` rejection of tampered frame signatures, tampered `SignedTrustView`, and mismatched `known_keys`)
  - `prune_finalized_advancing_only_checks_through_skips_rebuild_and_matches_cold_recovery`
  - `prune_finalized_compacts_unreferenced_fetched_amendment_after_recovery_and_then_is_noop`
  - `noop_mark_block_final_and_prune_skip_disk_commit`

### Before-vs-After Proof (Identical 6-Process Release Load Benchmarks)

- **Machine & Network:** `pfrp2` (16-core AMD EPYC-Rome, 30 GiB RAM, Linux 7.0.0-44-generic, `/tmp` tmpfs, same-host loopback `127.0.0.1` `~0.02 ms` RTT), 125 s runs at `20 tx/s` (`2,500` ordinary payments offered), identical fixed `StartContent` (`start_block_id = 0x51..51`).
- **Pre-run predictions** (recorded before coding): `full_pruned_50_amend_20tps` Cobalt CPU `151.1 s -> 4–18 s` (`2/2` ratified), `full_pruned_100_amend_20tps` `241.8 s -> 5–25 s` (`2/2` ratified), `fault_max_flood_confirmed_20tps` `101–225 s -> 5–25 s` (`2/2` ratified), ordinary payment finality `< +20%` vs `off_20tps` (`p50 = 537.9 ms`, `p95 = 2,664.6 ms`).
- **Baseline commit:** `82ada8a9` (`main` pre-fix); **After commit:** `16313846` (on `main` `7ab5b1a8`).

| Scenario (125s, `20 tx/s`) | Metric | BEFORE (`82ada8a9`) | AFTER (`16313846`) | Speedup / Delta |
|---|---|---|---|---|
| `full_pruned_50_quiet_20tps` | Offered / Acc / Ref / Final | `2500 / 2500 / 0 / 2500` (`19.65 tx/s`) | `2500 / 2500 / 0 / 2500` (`19.83 tx/s`) | 0 refused |
| | Cobalt CPU median (range) | `148.69 s` (`148.01–148.93 s`) | **`2.76 s`** (`2.58–2.89 s`) | **`53.8×` faster** |
| | Cobalt blocks / L1 blocks | `415 / 554` (lagging) | **`543 / 543`** (all 6) | 0 lag |
| | Loadavg (start -> end 1m) | `2.95 -> 14.41` | `4.36 -> 7.54` | -48% end load |
| | Payment finality p50 / p95 (vs OFF) | `548.3 / 2499.6 ms` | `548.1 (+1.9%) / 2672.6 ms (+0.3%)` | **PASS `< +20%`** |
| `full_pruned_50_amend_20tps` | Offered / Acc / Ref / Final | `2500 / 2500 / 0 / 2500` (`19.81 tx/s`) | `2500 / 2500 / 0 / 2500` (`19.86 tx/s`) | 0 refused |
| | Cobalt CPU median (range) | `151.21 s` (`150.60–151.90 s`) | **`4.11 s`** (`3.99–4.67 s`) | **`36.8×` faster** |
| | Cobalt blocks / L1 blocks | `421 / 540` (lagging) | **`532 / 532`** (all 6) | 0 lag |
| | New amendments ratified / listed | `0 / 2` (**STALLED**) | **`2 / 2` ratified & `2 / 2` listed** (all 6) | **Unstalled** |
| | Loadavg (start -> end 1m) | `3.78 -> 14.46` | `2.86 -> 8.42` | -42% end load |
| | Payment finality p50 / p95 (vs OFF) | `581.1 / 2742.9 ms` | `562.9 (+4.6%) / 2694.2 ms (+1.1%)` | **PASS `< +20%`** |
| `full_pruned_100_amend_20tps` | Offered / Acc / Ref / Final | `2500 / 2500 / 0 / 2500` (`19.80 tx/s`) | `2500 / 2500 / 0 / 2500` (`19.86 tx/s`) | 0 refused |
| | Cobalt CPU median (range) | `241.96 s` (`241.15–242.27 s`) | **`5.82 s`** (`5.76–6.58 s`) | **`41.6×` faster** |
| | Cobalt blocks / L1 blocks | `341 / 538` (severe lag) | **`541 / 541`** (all 6) | 0 lag |
| | New amendments ratified / listed | `0 / 2` (**STALLED**) | **`2 / 2` ratified & `2 / 2` listed** (all 6) | **Unstalled** |
| | Loadavg (start -> end 1m) | `3.95 -> 17.99` | `3.29 -> 6.42` | -64% end load |
| | Payment finality p50 / p95 (vs OFF) | `583.3 / 2649.7 ms` | `546.9 (+1.7%) / 2358.1 ms (-11.5%)` | **PASS `< +20%`** |
| `fault_max_flood_confirmed_20tps` | Offered / Acc / Ref / Final | `2500 / 2500 / 0 / 2500` (`19.87 tx/s`) | `2500 / 2500 / 0 / 2500` (`19.87 tx/s`) | 0 refused |
| | Honest Cobalt CPU median (range) | `223.05 s` (`101.01–225.12 s`) | **`15.63 s`** (`15.30–16.40 s`) | **`14.3×` faster** |
| | Honest Cobalt blocks / L1 blocks | `499–542 / 542` | **`518 / 518`** (all 5 honest) | 0 lag |
| | Honest end snapshot bytes | `7.4–14.8 MiB` (stuck unpruned) | **`627 KiB`** (all 5 honest) | **`23.6×` smaller** |
| | New amendments ratified | `0 / 2` (**STALLED**) | **`2 / 2` ratified** (all 5 honest; `1/2` listed before 125s cutoff) | **Unstalled** |
| | Loadavg (start -> end 1m) | `5.92 -> 14.38` | `6.26 -> 8.79` | -39% end load |
| | Payment finality p50 / p95 (vs OFF) | `602.0 / 2762.1 ms` | `555.6 (+3.3%) / 2431.5 ms (-8.7%)` | **PASS `< +20%`** |

### Verification & Pre-Push Adversarial Audit

- `cargo fmt --check`: **PASS**
- `cargo clippy --release --offline --locked -p postfiat-consensus-cobalt -p postfiat-node --lib --tests -- -D warnings`: **0 warnings**
- `cargo test --release --offline --locked -p postfiat-consensus-cobalt --lib v2::`: **289/289 PASS**
- `cargo test --release --offline --locked -p postfiat-node --lib cobalt_v2_runtime`: **50/50 PASS**
- `cargo test --release --offline --locked -p postfiat-node --lib cobalt_v2_blocks`: **17/17 PASS**
- `cargo test --release --offline --locked -p postfiat-node --test cobalt_v2_six_process`: **7/7 PASS**
- **Triple adversarial review:** Hostile Neon (`GO`), Kimi (`GO`, 0 remaining P0/P1/P2/nit after closing live-arrival `prune_amendments_dirty` P1), GLM-5.4 (`GO`, both static grep checks confirmed: only `StageUndo::rollback` at `slots.rs:712` removes from `self.checks`, and `install_view()` at `slots.rs:4027-4053` runs `check_view` + local `view.sign(self.signer)` before `rebuild_from_snapshot`).
