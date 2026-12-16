# PR #775 fee-calibration re-derivation (offline)

Independent audit of [postfiatorg/postfiatl1v2 PR #775](https://github.com/postfiatorg/postfiatl1v2/pull/775)
(`fee-schedule-v1`, by goodalexander). It checks the calibration against the committed benchmark JSONL. Pins:

| | SHA |
|---|---|
| head | `0da995383ee433f0febca36ebd7e449fee782b1f` |
| base (merge base) | `2449b304bb087eac56c1e31291bc5eea5d4d7a68` |
| main at review time | `2449b304bb087eac56c1e31291bc5eea5d4d7a68` (= base, so head merged onto main is a fast-forward to head: [log L32-L37](logs/01-review-run.log)) |

**Scope and limits (read first).** All checks are offline and use only the Python standard library, on committed files.
`postfiat-node` was **not** rebuilt and **no benchmark was re-timed**: this host cannot build the release test
crate (OOM in an earlier review). So this bundle shows the PR's numbers are internally consistent and follow
from its own JSONL, constants and formulas. It does **not** independently re-measure CPU cost. The 15 December
"original proposal" constants (10 atoms per vote, no Orchard bundle minimum, 38,000 atoms per AssetOrchard proof)
are not in code. They are taken from the report text (L58, L75-76, L96-97), and every original-proposal cell
matches under them.

## Result

[`logs/01-review-run.log`](logs/01-review-run.log) (recorded run) ends `RESULT fails=0` (L702):

- 52/52 recomputed p50/p95 values MATCH (L155-L206). The rule is nearest rank, index `ceil(p*40/100)-1` = 19 / 37 as cited from
  `benchmarks/fee-sizing/measure.rs:91`. Floats are compared exactly (`ns / 1e6 == reported`).
- 13/13 calibrated v1 floors and 13/13 original-proposal floors in the report table MATCH (Section D, L208-L299).
  The 9 spec follow-up shapes match term by term, and so do 4 spec 4.3 canonical rows (Section E).
- 34/34 `FEE_V1_` constants match across spec 3.2/3.3, Rust `core_chain.rs` and Lean `v1Params`. 12/12 canonical
  state-byte rows match across spec 3.4, Rust and Lean. 10 prose lines restating the constants in the report also match (Section G).
- 130 CLAIM lines MATCH, 15 NOT-DERIVABLE, 0 MISMATCH (Section H). `check.py` on head: `RESULT checks=474 match=459 mismatch=0
  not_derivable=15 struct_fail=0` (L548). The output on the merged tree is identical (L564-L566). On base, `check.py` exits 2 because
  the calibration inputs are new in the PR (L62-L63).
- 12/12 hand-made mutants are KILLED (L568-L700, verdict L699-L700).

## Findings (no blocking issue)

1. **Two plain anchors in one table.** Spec 2.1 (L110-L123) and the matching 4.3 columns divide CPU p50 by the raw #767
   plain p50 (0.223034 ms). The "p95 / plain p95" column divides by the printed **0.234** ms, not the raw 0.234282 ms.
   With the raw anchor, the p95 ratios are about 0.1-0.15% lower. Examples: FastPay cert 13.21x, not 13.23x (log L476); NAVCoin reserve
   1,504.67x, not 1,506.49x (L497). No coverage conclusion changes, because lower ratios only add headroom. Suggest stating the anchor in the column header.
2. **Payload vs state delta wording.** Report L50 frames the 12-vote cost as Δ growth (111,662 B, the same for
   payload and state). L51 "Against the legacy control the increases are 130,058 and 128,802 B" are **payload**
   differences. The state-delta reading gives 130,058 / **127,331** B for unwrap (log L409). Suggest saying "payload".
3. **Two roundings of the redeem anchor price.** Report L94-L95 uses `ceil(p95 / 0.234 * 22)` = 82,383 (log L430).
   Spec L261 uses `ceil(p95 / 0.234) * 22` = 82,390 (log L441). Both are below the 84,000 pair charge, so this is cosmetic.
4. **Not derivable from committed data:** the compact tag-9 reveal sizes (report L60-L61, log L416), and the
   "CPU ratio 1w" column of spec 2.1 (no single-thread samples are committed; 14 lines). The 131,072 B Task Node
   limit is external, but both 17-vote certificate payloads exceed it (H16, log L417).

## Files

| File | Purpose |
|---|---|
| [`check.py`](check.py) | stdlib checker: STRUCT / DEF / PCT / FLOOR / CLAIM / CONST / STATEB lines, `RESULT`; exit 0 only if no MISMATCH/FAIL |
| [`mutants.py`](mutants.py) | 12 one-string corruptions of the inputs. Each must make `check.py` exit 1 on the intended check |
| [`review-run.sh`](review-run.sh) | pins, PR state, merge onto main, input SHA-256, `check.py` on base/head/merged, mutants |
| [`fresh-clone.sh`](fresh-clone.sh) | anonymous clone of this repo at a pinned commit + `SHA256SUMS` + cloned `review-run.sh` + raw-URL 200 checks |
| [`logs/01-review-run.log`](logs/01-review-run.log) | recorded run (code frozen at `b7997b716e36d65fd883f1b4ffb79bb4c9722cce`) |
| `logs/02-fresh-clone.log` | fresh anonymous clone transcript of the pinned bundle (added in the next commit) |
| [`SHA256SUMS`](SHA256SUMS) | checksums of every other file in this folder |

Input SHA-256 at head (log L43-L59): JSONL `843a934a…8f91`, spec `03c16fd0…ab6c`, report `b98ebf2e…55d9`.

## Reproduce

```bash
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
bash reviews/pr775-fee-calibration/review-run.sh l1v2 "$(mktemp -d)"     # ends RESULT fails=0
bash reviews/pr775-fee-calibration/fresh-clone.sh <pinned commit of this repo>
```

## Per-fixture percentiles (JSONL line, reported value, verdict; log lines)

| Fixture (JSONL line) | wall p50 ms | wall p95 ms | CPU p50 ms | CPU p95 ms | log lines |
|---|---:|---:|---:|---:|---|
| `transparent` (L7) | 0.22586 MATCH | 0.23906 MATCH | 0.230736 MATCH | 0.244006 MATCH | L155-L158 |
| `fastpay_certificate` (L1) | 1.469311 MATCH | 1.492616 MATCH | 1.474923 MATCH | 1.497787 MATCH | L159-L162 |
| `fastpay_unwrap` (L2) | 1.329091 MATCH | 1.396963 MATCH | 1.334212 MATCH | 1.403936 MATCH | L163-L166 |
| `fastpay_certificate_compact_5` (L3) | 2.399181 MATCH | 2.516107 MATCH | 2.404498 MATCH | 2.521864 MATCH | L167-L170 |
| `fastpay_unwrap_compact_5` (L4) | 2.163095 MATCH | 2.217808 MATCH | 2.168604 MATCH | 2.223166 MATCH | L171-L174 |
| `fastpay_certificate_compact_17` (L5) | 6.674737 MATCH | 6.715158 MATCH | 6.680604 MATCH | 6.720884 MATCH | L175-L178 |
| `fastpay_unwrap_compact_17` (L6) | 6.280303 MATCH | 6.306101 MATCH | 6.286252 MATCH | 6.3117 MATCH | L179-L182 |
| `orchard_1` (L9) | 26.295179 MATCH | 29.959035 MATCH | 100.72109 MATCH | 114.322839 MATCH | L183-L186 |
| `orchard` (L8) | 32.027247 MATCH | 39.440535 MATCH | 108.822574 MATCH | 144.310237 MATCH | L187-L190 |
| `orchard_8` (L10) | 61.821404 MATCH | 66.790945 MATCH | 226.117622 MATCH | 257.006787 MATCH | L191-L194 |
| `pq_binius_payment` (L11) | 22.371813 MATCH | 22.950004 MATCH | 22.377836 MATCH | 22.956465 MATCH | L195-L198 |
| `asset_orchard_primary_issue` (L12) | 149.613094 MATCH | 187.628175 MATCH | 749.187248 MATCH | 857.816479 MATCH | L199-L202 |
| `asset_orchard_primary_redeem` (L13) | 161.860456 MATCH | 195.428207 MATCH | 774.542416 MATCH | 876.249625 MATCH | L203-L206 |

## Calibrated floors (report table, spec 4.2 formulas applied to JSONL payloads)

Metrics: pruning on, no new accounts, minimum PQ multiplier, and vote/action/proof counts as in `Safety.lean`
`v1_calibrated_fixtures` (L377-L393). Payloads come from the JSONL.

| Fixture | Calibrated v1 (report) | Derived = terms | Original proposal | log line |
|---|---:|---|---:|---|
| `transparent` | 22 (fee-schedule-v1-provisional-measurements-20261215.md:27) | 22 = 22 + 0 MATCH | 22 = 22 | L215, L214 |
| `fastpay_certificate` | 221 (fee-schedule-v1-provisional-measurements-20261215.md:28) | 221 = 25 + 95 + 80 + 1 + 20 MATCH | 191 = 191 | L222, L221 |
| `fastpay_unwrap` | 214 (fee-schedule-v1-provisional-measurements-20261215.md:29) | 214 = 25 + 88 + 80 + 1 + 20 MATCH | 184 = 184 | L229, L228 |
| `fastpay_certificate_compact_5` | 257 (fee-schedule-v1-provisional-measurements-20261215.md:30) | 257 = 25 + 131 + 80 + 1 + 20 MATCH | 227 = 227 | L236, L235 |
| `fastpay_unwrap_compact_5` | 247 (fee-schedule-v1-provisional-measurements-20261215.md:31) | 247 = 25 + 121 + 80 + 1 + 20 MATCH | 217 = 217 | L243, L242 |
| `fastpay_certificate_compact_17` | 667 (fee-schedule-v1-provisional-measurements-20261215.md:32) | 667 = 25 + 349 + 272 + 1 + 20 MATCH | 565 = 565 | L250, L249 |
| `fastpay_unwrap_compact_17` | 657 (fee-schedule-v1-provisional-measurements-20261215.md:33) | 657 = 25 + 339 + 272 + 1 + 20 MATCH | 555 = 555 | L257, L256 |
| `orchard_1` | 14,033 (fee-schedule-v1-provisional-measurements-20261215.md:34) | 14033 = 25 + 14000 + 8 MATCH | 6,033 = 6033 | L264, L263 |
| `orchard` | 14,053 (fee-schedule-v1-provisional-measurements-20261215.md:35) | 14053 = 37 + 14000 + 16 MATCH | 12,053 = 12053 | L271, L270 |
| `orchard_8` | 48,177 (fee-schedule-v1-provisional-measurements-20261215.md:36) | 48177 = 113 + 48000 + 64 MATCH | 48,177 = 48177 | L278, L277 |
| `pq_binius_payment` | 4,898 (fee-schedule-v1-provisional-measurements-20261215.md:37) | 4898 = 390 + 4500 + 8 MATCH | 4,898 = 4898 | L285, L284 |
| `asset_orchard_primary_issue` | 84,085 (fee-schedule-v1-provisional-measurements-20261215.md:38) | 84085 = 69 + 84000 + 16 MATCH | 76,085 = 76085 | L292, L291 |
| `asset_orchard_primary_redeem` | 84,085 (fee-schedule-v1-provisional-measurements-20261215.md:39) | 84085 = 69 + 84000 + 16 MATCH | 76,085 = 76085 | L299, L298 |

## Derived claims (report / spec / Lean text vs re-derivation)

| Claim | Source | Stated | Derived | Verdict | log |
|---|---|---|---|---|---|
| H01 | report:56 | [0.223] | [0.223] | MATCH | L403 |
| H02 | report:77 | [0.234] | [0.234] | MATCH | L404 |
| H03 | report:10 | [13, 520] | [13, 520] | MATCH | L405 |
| H04 | spec:252 | [13, 520] | [13, 520] | MATCH | L406 |
| H05 | report:48 | [49408, 41472] | [49408, 41472] | MATCH | L407 |
| H06 | report:50 | [111662, 109.04] | [111662, 109.0449] | MATCH | L408 |
| H07 | report:51 | [130058, 128802] | [130058, 128802] | MATCH | L409 |
| H08 | report:53 | [565, 555, 421, 521, 414, 514] | [565, 555, 421, 521, 414, 514] | MATCH | L410 |
| H09 | report:54 | [738, 697, 840, 799] | [738, 697, 840, 799] | MATCH | L411 |
| H10 | report:55 | [25.68, 25.23, 22] | [25.6818, 25.2273, 22] | MATCH | L412 |
| H11 | report:55 | [28.95, 27.24] | [28.9535, 27.2443] | MATCH | L413 |
| H12 | report:56 | [15, 13, 16, 14] | [15, 13, 16, 14] | MATCH | L414 |
| H14 | report:58 | [10, 667, 657] | [10, 667, 657] | MATCH | L415 |
| H15 | report:60 | [33273, 30748] | - | NOT-DERIVABLE | L416 |
| H16 | report:62 | [131072] | [131072] | MATCH | L417 |
| H17 | report:65 | [100.721, 54.411, 28.265] | [100.72109, 54.41129, 28.2647] | MATCH | L418 |
| H18 | report:66 | [114.323, 72.155, 32.126] | [114.32284, 72.15512, 32.12585] | MATCH | L419 |
| H19 | report:67 | [43.594, 63.558] | [43.59408, 63.55801] | MATCH | L420 |
| H20 | report:68 | [8.089, 5.749, 3.913] | [8.08875, 5.74899, 3.91268] | MATCH | L421 |
| H22 | report:77 | [13568] | [13568] | MATCH | L422 |
| H23 | report:78 | [108.823, 43.594, 312.0] | [108.823, 43.594, 312.034] | MATCH | L423 |
| H24 | report:79 | [2600] | [2600] | MATCH | L424 |
| H25 | report:85 | [22.956, 45] | [22.95647, 45] | MATCH | L425 |
| H26 | report:86 | [99, 5598] | [99, 5598] | MATCH | L426 |
| H27 | report:88 | [5888] | [5888] | MATCH | L427 |
| H28 | report:93 | [749.187] | [749.18725] | MATCH | L428 |
| H29 | report:93 | [774.542, 765.13, 1.23, 4096] | [774.5424, 765.1298, 1.2302, 4096] | MATCH | L429 |
| H31 | report:94 | [79005, 82383, 76085] | [79005, 82383, 76085] | MATCH | L430 |
| H33 | report:97 | [76000, 2000] | [76000, 2000] | MATCH | L431 |
| H34 | report:98 | [2025] | [2025] | MATCH | L432 |
| H35 | spec:256 | [6.681, 6.721, 6.286, 6.312] | [6.6806, 6.72088, 6.28625, 6.3117] | MATCH | L433 |
| H36 | spec:257 | [100.721, 114.323, 108.823, 144.31, 226.118, 257.007] | [100.72109, 114.32284, 108.82257, 144.31024, 226.11762, 257.00679] | MATCH | L434 |
| H37 | spec:257 | [48000, 1000] | [48000, 1000] | MATCH | L435 |
| H38 | spec:258 | [749.187, 857.816, 774.542, 876.25] | [749.18725, 857.81648, 774.54242, 876.24963] | MATCH | L436 |
| H39 | spec:259 | [22.378, 22.956] | [22.37784, 22.95647] | MATCH | L437 |
| H40 | spec:261 | [0.230736] | [0.230736] | MATCH | L438 |
| H41 | spec:261 | [496, 10912, 626, 13772] | [496, 10912, 626, 13772] | MATCH | L439 |
| H42 | spec:261 | [14000] | [14000] | MATCH | L440 |
| H43 | spec:261 | [0.234, 3745, 82390] | [0.234, 3745, 82390] | MATCH | L441 |
| H44 | spec:261 | [84000] | [84000] | MATCH | L442 |
| H45 | Safety.lean:105 | [626] | [626] | MATCH | L443 |
| H46 | Safety.lean:108 | [3745] | [3745] | MATCH | L444 |
| H47 | Safety.lean:109 | [202] | [202] | MATCH | L445 |
| H48 | spec:219 | [202, 4444] | [202, 4444] | MATCH | L446 |
| H49 | spec:413 | [111662, 192] | [111662, 192] | MATCH | L447 |
| H50 | spec:413 | [840, 799] | [840, 799] | MATCH | L448 |
| H51 | spec:413 | [84001, 2100] | [84001, 2100] | MATCH | L449 |

## Constants (file:line at head)

Spec = `docs/specs/fee-schedule-v1.md`. Rust = `crates/types/src/core_chain.rs`. Lean = `formal/lean/fee-schedule-v1/FeeScheduleV1/Types.lean`.

| Constant | Value | Spec | Rust `core_chain.rs` | Lean `Types.lean` | log |
|---|---:|---|---|---|---|
| `BASE_TX_FEE_ATOMS` | 1 | L200 | L317 | `baseTxFee` L85 | L345 MATCH |
| `PAYLOAD_BYTE_QUANTUM` | 512 | L201 | L318 | `payloadByteQuantum` L86 | L346 MATCH |
| `STATE_BYTE_QUANTUM` | 256 | L202 | L319 | `stateByteQuantum` L87 | L347 MATCH |
| `ML_DSA_65_VERIFY_FEE_ATOMS` | 0 | L203 | L320 | `mlDsa65VerifyFee` L88 | L348 MATCH |
| `ML_DSA_87_VERIFY_FEE_ATOMS` | 10 | L204 | L321 | `mlDsa87VerifyFee` L89 | L349 MATCH |
| `SLH_DSA_VERIFY_FEE_ATOMS` | 128 | L205 | L322 | `slhDsaVerifyFee` L90 | L350 MATCH |
| `EVERYDAY_APPROVAL_FEE_ATOMS` | 1 | L206 | L323 | `everydayApprovalFee` L91 | L351 MATCH |
| `FASTPAY_BASE_FEE_ATOMS` | 25 | L207 | L324 | `fastPayBaseFee` L92 | L352 MATCH |
| `FASTPAY_VOTE_VERIFY_FEE_ATOMS` | 16 | L208 | L325 | `fastPayVoteVerifyFee` L93 | L353 MATCH |
| `FASTPAY_INPUT_FEE_ATOMS` | 1 | L209 | L326 | `fastPayInputFee` L94 | L354 MATCH |
| `FASTPAY_NEW_OBJECT_FEE_ATOMS` | 1000 | L210 | L327 | `fastPayNewObjectFee` L95 | L355 MATCH |
| `FASTPAY_PRUNABLE_STATE_FEE_ATOMS` | 20 | L211 | L328 | `fastPayPrunableStateFee` L96 | L356 MATCH |
| `FASTPAY_DEPOSIT_MIN_FEE_ATOMS` | 22 | L212 | L329 | `fastPayDepositMinFee` L97 | L357 MATCH |
| `FASTSWAP_EXEC_SURCHARGE_ATOMS` | 500 | L213 | L330 | `fastSwapExecSurcharge` L98 | L358 MATCH |
| `FASTSWAP_SETTLEMENT_MIN_FEE_ATOMS` | 1000 | L214 | L331 | `fastSwapSettlementMinFee` L99 | L359 MATCH |
| `SP1_GROTH16_VERIFY_FEE_ATOMS` | 35000 | L215 | L332 | `sp1Groth16VerifyFee` L100 | L360 MATCH |
| `ORCHARD_ACTION_PROOF_FEE_ATOMS` | 6000 | L216 | L333 | `orchardActionProofFee` L101 | L361 MATCH |
| `ORCHARD_BUNDLE_PROOF_MIN_FEE_ATOMS` | 14000 | L217 | L334 | `orchardBundleProofMinFee` L102 | L362 MATCH |
| `ASSET_ORCHARD_PROOF_FEE_ATOMS` | 42000 | L218 | L335 | `assetOrchardProofFee` L103 | L363 MATCH |
| `PQ_BINIUS_PROOF_FEE_ATOMS` | 4500 | L219 | L336 | `pqBiniusProofFee` L104 | L364 MATCH |
| `NAV_MINT_WORK_FEE_ATOMS` | 40 | L220 | L337 | `navMintWorkFee` L105 | L365 MATCH |
| `NFT_MINT_WORK_FEE_ATOMS` | 40 | L221 | L338 | `nftMintWorkFee` L106 | L366 MATCH |
| `NFT_OFFER_ACCEPT_WORK_FEE_ATOMS` | 20 | L222 | L339 | `nftOfferAcceptWorkFee` L107 | L367 MATCH |
| `BLOCK_PROOF_COMPUTE_UNITS_MAX` | 4000 | L228 | L340 | `blockProofComputeUnitsMax` L108 | L368 MATCH |
| `BLOCK_DISCRETIONARY_PROOF_UNITS_MAX` | 3000 | L229 | L341 | `blockDiscretionaryProofUnitsMax` L109 | L369 MATCH |
| `SP1_GROTH16_PROOF_UNITS` | 1000 | L230 | L342 | `sp1Groth16ProofUnits` L110 | L370 MATCH |
| `ASSET_ORCHARD_PROOF_UNITS` | 1050 | L231 | L343 | `assetOrchardProofUnits` L111 | L371 MATCH |
| `ORCHARD_ACTION_PROOF_UNITS` | 125 | L232 | L344 | `orchardActionProofUnits` L112 | L372 MATCH |
| `ORCHARD_BUNDLE_PROOF_MIN_UNITS` | 325 | L233 | L345 | `orchardBundleProofMinUnits` L113 | L373 MATCH |
| `PQ_BINIUS_PROOF_UNITS` | 250 | L234 | L346 | `pqBiniusProofUnits` L114 | L374 MATCH |
| `PQ_MAX_PROOFS_PER_BLOCK` | 4 | L235 | L347 | `pqMaxProofsPerBlock` L115 | L375 MATCH |
| `MAX_ORCHARD_ACTIONS_PER_BLOCK` | 16 | L236 | L348 | `maxOrchardActionsPerBlock` L116 | L376 MATCH |
| `MAX_GOV_AMENDMENTS_PER_BLOCK` | 4 | L237 | L349 | `maxGovAmendmentsPerBlock` L117 | L377 MATCH |
| `MAX_GOV_BATCH_BYTES_PER_BLOCK` | 262144 | L238 | L350 | `maxGovBatchBytesPerBlock` L118 | L378 MATCH |

| Family | Canonical bytes | Spec 3.4 | Rust `fee_schedule_v1.rs` | Lean `Schedule.lean` | log |
|---|---:|---|---|---|---|
| `transparentTransfer` | 256 | L279 | L113 | L24 | L380 MATCH |
| `fastPayCert` | 49408 | L280 | L120 | L25 | L381 MATCH |
| `fastPayUnwrap` | 41472 | L281 | L121 | L26 | L382 MATCH |
| `fastPayDeposit` | 256 | L282 | L122 | L27 | L383 MATCH |
| `fastSwapSettlement` | 9472 | L283 | L123 | L28 | L384 MATCH |
| `navCoinMint` | 4096 | L285 | L125 | L30 | L385 MATCH |
| `assetOrchardSwap` | 4096 | L287 | L125 | L32 | L386 MATCH |
| `assetOrchardPrivateEgress` | 256 | L288 | L122 | L33 | L387 MATCH |
| `assetOrchardPrivatePrimary` | 4096 | L289 | L125 | L34 | L388 MATCH |
| `pqBiniusShielded` | 2048 | L290 | L127 | L35 | L389 MATCH |
| `nftMint` | 1024 | L291 | L128 | L36 | L390 MATCH |
| `nftOfferAccept` | 0 | L292 | L129 | L37 | L391 MATCH |

## Mutants

| Mutant | Corruption | Verdict | Flipped checks | First flipped check (log line) |
|---|---|---|---:|---|
| M1 | swap the two smallest wall-clock samples of fastpay_certificate (unsorted series, p50/p95 unchanged) | KILLED (exit 1) | 1 | L573: `STRUCT fastpay_certificate provisional-shapes-20261215.jsonl:1 sorted_ns non-decreasing (f` |
| M2 | orchard_8 reported CPU p50 off by 1 ns | KILLED (exit 1) | 2 | L577: `PCT    orchard_8 cpu_p50_ms cpu_sorted_ns[19]=226117622 -> 226.117622 reported=226.117623 ` |
| M3 | drop one CPU sample (rank 38 value) from orchard_8 | KILLED (exit 1) | 2 | L582: `STRUCT orchard_8 provisional-shapes-20261215.jsonl:10 cpu_sorted_ns: 39 positive integers ` |
| M4 | percentile index without ceil/-1 (rank 21/39 instead of 20/38) | KILLED (exit 1) | 53 | L587: `DEF    nearest-rank index ceil(percent*SAMPLES/100)-1, value ns/1e6 (benchmarks/fee-sizing` |
| M5 | Rust per-vote fee 16 -> 15 (spec and Lean unchanged) | KILLED (exit 1) | 1 | L643: `CONST  FASTPAY_VOTE_VERIFY_FEE_ATOMS spec=16@docs/specs/fee-schedule-v1.md:208 rust=15@cra` |
| M6 | Lean canonical unwrap state bytes 41,472 -> 41,216 | KILLED (exit 1) | 6 | L647: `FLOOR  spec 4.3 fastpay_unwrap v1 floor stated=[356, 214] derived=[355, 214] (payload 4469` |
| M7 | report table: Active cert 17/25 calibrated floor 667 -> 666 | KILLED (exit 1) | 1 | L656: `FLOOR  fastpay_certificate_compact_17 calibrated v1 stated=666 derived=667 = 25 + 349 + 27` |
| M8 | JSONL payload of the 17-vote certificate 178,635 -> 178,700 B (byte fee 349 -> 350) | KILLED (exit 1) | 12 | L660: `FLOOR  fastpay_certificate_compact_17 payload stated=178,635 jsonl=178700 (docs/status/fee` |
| M9 | spec 2-action native target 626 x 22 = 13,772 -> 625 x 22 = 13,750 | KILLED (exit 1) | 1 | L675: `CLAIM  H41 docs/specs/fee-schedule-v1.md:261 stated=[496, 10912, 625, 13750] derived=[496,` |
| M10 | report: 12-vote growth 111,662 -> 111,626 B | KILLED (exit 1) | 1 | L679: `CLAIM  H06 docs/status/fee-schedule-v1-provisional-measurements-20261215.md:50 stated=[111` |
| M11 | Lean bundle minimum 14,000 -> 13,000 (also moves the 1/2-action floors) | KILLED (exit 1) | 10 | L683: `FLOOR  orchard_1 calibrated v1 stated=14,033 derived=13033 = 25 + 13000 + 8 (docs/status/f` |
| M12 | redeem reported CPU p95 off by 1 ns (feeds the 79,005 / 82,383 / 82,390 claims) | KILLED (exit 1) | 2 | L696: `PCT    asset_orchard_primary_redeem cpu_p95_ms cpu_sorted_ns[37]=876249625 -> 876.249625 r` |

AI disclosure: this bundle was prepared by an AI coding agent operated by darkmatter-sudo.
