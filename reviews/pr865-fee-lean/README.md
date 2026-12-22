# PR #865 review: Rust fee functions equal the Lean fee model (Charon/Aeneas)

Independent Linux review of [postfiatorg/postfiatl1v2 PR #865](https://github.com/postfiatorg/postfiatl1v2/pull/865)
by kwandoletcher, "formal: prove the L1 fee functions equal the Lean fee model on every input". Prepared by an AI coding
agent operated by darkmatter-sudo. Offline review: no keys, wallet, RPC node or live RPC write. Everything that builds
or runs code does so in throwaway containers of the local image `rust:1.95.0-bookworm` (never pulled by the runner), as
an unprivileged user, on scratch clones. The two differential binaries run with `--network none`.

| pin | commit |
|---|---|
| PR head | `a6ecc0cef1b24715005764a8b80cd0b6e34d5a07` |
| PR base (`main` when the review was requested, = merge base) | `85c307b1784b60bd532f203ed9c4a4119484ce99` |
| tools (from the PR) | Aeneas `nightly-2026.12.21-6aaefc2` + bundled Charon (Rust `nightly-2026-11-25`), Lean 4.36.0, Mathlib cache |
| tools (this review) | Rust 1.95.0 (repo `rust-toolchain.toml`) for the differential example, Lean 4.20.0 (the model package's own toolchain) for the model evaluator, elan v4.5.0 installer pinned by commit + SHA-256 |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner. Step 1 pins, PR state, diff scope, `source.sha256` against base and head, `sorry`/`axiom` scan. Steps 2-3 (`inner.sh lean`): the PR's `regenerate.sh`, `lake exe cache get`, `lake build --wfail` (exit code, wall time, peak RSS), the three `#print axioms` lines, `altered_copies.py` (all 22 rows). Step 4: the differential. Ends with `RESULT fails=N` (N = failed `CHECK` lines) |
| `inner.sh` | the container side of steps 2-4 (`lean`, `rust`, `model` phases) |
| `peakmem_run.py` | runs a command and prints exit code, wall time and the peak RSS of its largest descendant (`getrusage(RUSAGE_CHILDREN)`) |
| `gen_inputs.py` | writes the shared JSONL inputs: 17 families x 4 signature schemes, each with the default row, every boundary/overflow value of every metric (twice: flags off and on), and 40 seeded random rows (seed 865) |
| `fee_diff.rs` | Rust side: copied into `crates/execution/examples/` of the scratch head clone (never pushed); prints `minimum_fee_v1`, `tx_proof_units_v1`, `canonical_state_bytes` per row (`null` = `None`) |
| `leanmodel/` | Lean side: a 4.20.0 package that compiles the specification's `FeeScheduleV1.Types`/`Schedule` in place (unedited) and prints `minimumFee v1Params`, `txProofUnits v1Params`, `canonicalStateBytes` as unbounded `Nat` |
| `compare.py` | expected Rust value = the model's number if it fits `u64`, else `None`; for `minimum_fee_v1` also `None` when the state bytes pass `u64::MAX` (the statement of `minimum_fee_v1_exact`). Writes `mismatches.jsonl` and `none_edges.jsonl` |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, anonymous full postfiatl1v2 clone, the cloned runner end to end, every file of this folder as a pinned raw URL (HTTP 200, byte-identical), the review URL |
| `SHA256SUMS` | every other file of this folder at the commit that adds it |
| `logs/01-fresh-clone.log`, `logs/diff/*.jsonl` | the recorded transcript and the JSONL inputs/outputs of that same run (added in the commit after the pinned one) |

Run: `bash fresh-clone.sh <commit>` or `bash review-run.sh <full postfiatl1v2 clone> <new empty dir> <new empty dir>`
(about 1.5 h on 3 CPUs; ~25 GB scratch).

## Results

The numbers below are deterministic outputs of `review-run.sh` at this commit (seeded inputs, pinned trees); wall
times and peak memory vary per run and are taken from the recorded transcript `logs/01-fresh-clone.log`.

| # | card step | result |
|---|---|---|
| 1 | diff scope, `source.sha256` | 19 files, all under `formal/lean-extraction/fee-schedule-v1/`, 0 outside. `source.sha256` (3 files) matches the base tree and the head tree; `crates/execution/src/fee_schedule_v1.rs` and `crates/types/src/core_chain.rs` are identical at base and head. No `sorry`/`admit`/`native_decide`/`axiom` in the package; the template is not imported |
| 2 | translation, build, axioms | `regenerate.sh` exit 0; `Types.lean`, `Funs.lean`, `FunsExternal_Template.lean` identical to a fresh pinned Charon/Aeneas translation, no diff hunks. `lake exe cache get` and `lake build --wfail` exit 0 (wall time and peak RSS: `PEAKMEM` line of the transcript). `#print axioms` of `canonical_state_bytes_exact`, `tx_proof_units_exact`, `minimum_fee_v1_exact`: `[propext, Classical.choice, Quot.sound]` each, no `sorryAx` |
| 3 | altered copies | `altered_copies.py` exit 0, **22/22 PASS**: copy 0 (unedited) passes all proofs, each of the 21 altered copies is rejected by the build (table below) |
| 4 | differential | **15,436** shared JSONL inputs (17 families x 4 schemes x (1 default + 2 x 93 edge rows + 40 seeded random)): 68 default, 12,648 boundary/overflow edge, 2,720 random (seed 865). **46,308 comparisons, 0 mismatches** (`mismatches.jsonl` empty). 2,060 `None`-edge rows, all agreeing with the theorem statements; two kinds where the model has a number that fits `u64` but Rust returns `None` (finding F1) |

| copy | change (from `altered_copies.py`) | build rejects it at |
|---|---|---|
| 0 | nothing (unedited file) | - (all proofs pass) |
| 1 | transfer loses its floor | `minimum_fee_v1_spec` for TransparentTransfer |
| 2 | FastPay ignores its input count | `minimum_fee_v1_spec` for FastPayCert, FastPayUnwrap |
| 3 | FastPay deposit is not charged the reserve | `minimum_fee_v1_spec` for FastPayDeposit |
| 4 | FastLane certificate is not charged for votes | `minimum_fee_v1_spec` for FastLaneCertificate |
| 5 | FastSwap takes the smaller of floor and cost | `minimum_fee_v1_spec` for FastSwapSettlement |
| 6 | SP1 asset is priced without its proof count | `minimum_fee_v1_spec` for Sp1Groth16Asset |
| 7 | NAVCoin mint is not charged for its signature | `minimum_fee_v1_spec` for NavCoinMint |
| 8 | Orchard adds its minimum instead of applying it | `minimum_fee_v1_spec` for OrchardNative |
| 9 | private primary is priced for one proof | `minimum_fee_v1_spec` for AssetOrchardPrivatePrimary |
| 10 | PQ multiplier rounds down | `minimum_fee_v1_spec` for PqBiniusShielded |
| 11 | NFT mint is not charged for its signature | `minimum_fee_v1_spec` for NftMint |
| 12 | NFT offer accept is charged the reserve | `minimum_fee_v1_spec` for NftOfferAccept |
| 13 | quorum batch is charged by the byte | `minimum_fee_v1_spec` for GovernanceQuorumBatch |
| 14 | relayed batch is not charged for its work | `minimum_fee_v1_spec` for GovernanceRelayedBatch |
| 15 | asset Orchard fee is one atom low per proof | `minimum_fee_v1_spec` for AssetOrchardPrivateEgress, AssetOrchardPrivatePrimary, AssetOrchardSwap |
| 16 | byte counts round down | `ceil_div_exact` |
| 17 | amendment state bytes wrap instead of refusing | `canonical_state_bytes_exact` |
| 18 | an unwrap stores 256 bytes less | `canonical_state_bytes_exact` |
| 19 | a fee above u64 is cut to 64 bits instead of refused | `minimum_fee_v1_spec` |
| 20 | private primary uses one proof of units | `tx_proof_units_exact` |
| 21 | root signature constant is one atom low | `sig_fee_spec` |

`None`-edge rows (`none_edges.jsonl`, one row per function and input where Rust returns `None`):
`why='model>u64'` = the model's number does not fit `u64` (expected by all three theorems);
`why='state_bytes>u64, model fee fits u64'` = `minimum_fee_v1` is `None` because `canonical_state_bytes` overflows
although the model fee fits (allowed by `minimum_fee_v1_exact`, which says "state bytes or fee").

| function | family | why | rows |
|---|---|---|---|
| `minimum_fee_v1` | GovernanceQuorumBatch | state_bytes>u64, model fee fits u64 (model fee 0, documented) | 47 |
| `minimum_fee_v1` | GovernanceRelayedBatch | state_bytes>u64, model fee fits u64 (**F1**) | 10 |
| all three | 16 families | model>u64 | 2,003 |

## Findings (none blocks the PR)

- **F1, README note names one of two families (doc only).** README L26-28 ("One place where the model is silent")
  names only `GovernanceQuorumBatch`. `GovernanceRelayedBatch` reaches the same `None` path: its state bytes are also
  `23,296 * amendment_count`, so above ~7.9 * 10^14 amendments `minimum_fee_v1` returns `None` while the model fee
  still fits `u64`. Minimal repro (input `id` 14689 of `inputs.jsonl`): `GovernanceRelayedBatch`, `MlDsa65`,
  `amendment_count = 791841692724483`, every other metric 0 -> Rust `minimum_fee_v1 = None`,
  `canonical_state_bytes = None`; model `minimumFee = 72057594037927953` (fits `u64`),
  `canonicalStateBytes = 18446744073709555968` (> `u64::MAX`). This is exactly what `minimum_fee_v1_exact`
  (`MinimumFee.lean` L201, "state bytes or the fee") states, so the proof is right; only the prose under-reports it.
  The block cap of 4 amendments keeps both families far from it. Suggest naming both families in that paragraph.
- **Note, toolchains.** The model evaluator here builds the specification's model package with its own Lean 4.20.0
  toolchain (the PR's proofs use Lean 4.36.0 via the PR's `lean-toolchain`); the differential is an extra,
  independent check and does not replace the proofs.
