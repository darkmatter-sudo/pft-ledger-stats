# PR #780 review: fee-schedule-v1 check ordering and the four pricing rows

Independent Linux review of [postfiatorg/postfiatl1v2 PR #780](https://github.com/postfiatorg/postfiatl1v2/pull/780)
by DRavlic, "Align four fee checks with fee-schedule-v1". Prepared by an AI coding agent operated by darkmatter-sudo.
Scope: anti-DoS check ordering (NAV reserve submit) and the four fee-schedule-v1 rows (NAV reserve, issued payment
first balance record, FastLane deposit floor, order record charge). Lean comparisons, the author's replay, workspace
Clippy, node tests, full-chain replay and network resets are out of scope.

| pin | commit |
|---|---|
| PR head (card) | `1d95fbcddaf169d973242266845be6249e996bc7` |
| merge base | `96acde6c4c2948e9d198839a17206b79ab2cf70a` |
| main for the trial merge | `b3460da876bedc49d0729fa7ac78b60c4d6ec889` (merge-base with head = the merge base, L12) |
| later PR head | `5677cb5d21976e9ddf2210744c71c87a23e1755f` (one docs JSON line, 0 `.rs`/`.toml` files, `logs/03-pr-head-move.log`) |
| merge commit | `b76ac946703f69f317182eec0521bee81561cd97` (merged 2026-12-16T14:46:57Z; 0 `.rs`/`.toml` files differ from `5677cb5d`, `logs/04-pr-merged.log`) |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner: pins, red/green of the PR's 5 tests on red/head/trial-merge in both feature sets, full head lib + `root_profile_fastlane` binaries, `cargo fmt --all -- --check`, edge tests at head and red, mutants; every cargo call in a throwaway `rust:1.95.0-bookworm` container (`--memory 5500m --memory-swap 5500m`, `--network none --offline` after the fetch); ends `RESULT fails=N` |
| `red-shim.py` | red-tree shim: adds the two test-support items the PR's tests need (test-only `SP1_VERIFY_CALLS` counter, the pure quote `deposit_floor_v1`) copied verbatim from head; printed in the log |
| `tests/pr780_edge.rs` | 15 review-only cases n01-n07, p01-p03, o01-o05 (included into `crates/execution/src/tests.rs`) |
| `tests/pr780_edge_deposit.rs` | 4 review-only cases d01-d04 (included into `train_a_regression_tests.rs`) |
| `mutants.py` | 9 mutants, each an exact head text that must occur once |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, cloned runner end to end, every folder file as a pinned raw URL (HTTP 200, identical) |
| `logs/01-review-run.log` | recorded run 01, `RESULT fails=0` (L749), 84 `CHECK ok`, 0 `CHECK FAIL` |
| `logs/02-revert-check.log` | scratch tree after run 01 (edge files still inserted, L5-9), then reverted to the PR head: 0 status lines, 0 diff lines (L18-27) |
| `logs/03-pr-head-move.log`, `logs/04-pr-merged.log` | why results at the card head apply to the later head and the merge commit |
| `SHA256SUMS` | every other file of this folder |

Run: `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (run 01 took 13:19-16:17Z with a warm cargo cache).

## Clause → evidence (`logs/01-review-run.log` unless stated)

| card clause | evidence |
|---|---|
| pins, PR commits, files | L8-12, L13-22 (10 PR commits), L23-42 (19 files, +610/-218) |
| memory-capped Docker, toolchain | L43-44 (image present, never pulled), L46-53 (1.95.0 per `rust-toolchain.toml`); limits in `review-run.sh` L25, L65-68 |
| red (base + PR tests + shim): PR tests fail | L66-98 (shim printed verbatim), L99-106 (red tree = 7 modified files), L107-136 default rc 101: **0 passed / 4 failed**, L137-172 nda rc 101: **0 passed / 5 failed**, with panic values |
| head: PR tests pass | L173-182 default **4/0**, L183-191 nda **5/0** (`guarded_fastlane_…` is in `tests/root_profile_fastlane.rs`, `#![cfg(feature = "new-devnet-accounts")]`, so it only exists in the nda build) |
| trial merge onto main | L192-210: default **4/0**, nda **5/0** (merged tree `77f2fa14…`, local, not pushed); L211-220 graded |
| both requested head test binaries | L223-227 default: lib unittests **476 passed / 0 failed / 13 ignored**, `root_profile_fastlane` 0 tests; L228-232 nda: **503 + 1 = 504 passed / 0 failed / 15 ignored** |
| `cargo fmt --all -- --check` | L233-234: rc 0, 208 lines, all nightly-option warnings from `rustfmt.toml`, 0 other lines |
| ≥ 10 predeclared edge cases at head and base | expectations predeclared in `review-run.sh` L39 and the test asserts; inserted L237-246 / L272-281 / L307-375 / L401-469; head default **19/0** L249 (values L250-271), head nda **19/0** L284 (L285-306), red default **14/5** L378 (L379-400), red nda **14/5** L472 (L473-494); per-case table L495-571; red panic values L572-611 |
| revert of inserted test changes | between stages the runner resets with `git checkout -f` + `git clean -fdx -- crates/execution` (`review-run.sh` L109); after run 01 the final revert is recorded in `logs/02-revert-check.log` L18-27 |
| ≥ 6 line-numbered mutants, killers, edge-only | L614-622 (definitions with head file:line), L623-626 (unmutated baseline 23 / 24 pass), L627-736 (diff, run counts, every killing test), L737-739 (**9/9 killed, killed_only_by_edge_tests=0**) |
| live nodes untouched | L3-7, L741-747 |
| run ends `RESULT fails=0` | L749 |

## Edge cases (head and red; "red" = merge base + the PR's test files + `red-shim.py`)

Same result in both feature sets. Table rows: default L496 + 2·k, nda L534 + 2·k (k = row index from 0).

| id | test file:line | case | head | red | observed (head / red) |
|---|---|---|---|---|---|
| n01 | `pr780_edge.rs:90` | v1, NAV price above floor | ok | **FAILED** | `nav_reserve_nav_floor_mismatch`, charged 0, sp1 0 / `nav_reserve_undercollateralized`, minimum 35059 (L254, L383) |
| n02 | `:97` | v1, wrong proof profile | ok | **FAILED** | charged 0, minimum 0, sp1 0 / minimum 35059 (L255, L384) |
| n03 | `:104` | pre-v1, invalid proof | ok | ok | `tec_sp1_proof_invalid`, 40000 burned, sp1 1 on both (L256, L385) |
| n04 | `:114` | pre-v1, price mismatch | ok | ok | proof verified first, 40000 burned on both (L257, L386) |
| n05 | `:121` | v1, empty proof | ok | **FAILED** | `missing_sp1_proof`, minimum 0, sp1 0 / minimum 35057 (L258, L387) |
| n06 | `:131` | v1, short public values | ok | **FAILED** | `sp1_public_values_decode_failed`, charged 0, sp1 0 / `tec_invalid_proof`, 40000 burned, sp1 1 (L259, L388) |
| n07 | `:140` | v1, bad proof + good terms | ok | ok | `tec_invalid_proof`, declared 40000 burned once, sp1 1 on both (L260, L389) |
| p01 | `:219` | v1, existing zero-balance line | ok | ok | no record charge: 22 / 23 (V1 / V2) on both (L266-267, L395-396) |
| p02 | `:228` | v1, new line | ok | **FAILED** | quote = burn = 32 / 33 (+10) / 22 / 23 (L268-269, L397-398) |
| p03 | `:237` | pre-v1 (gate off), new line | ok | ok | no record charge on both; V2 quotes 22 vs byte base 23 on both trees (L270-271, L399-400) |
| o01 | `:282` | v1, fully crossed order | ok | ok | residual false, expansion 0 (L261, L390) |
| o02 | `:290` | v1, partly crossed | ok | ok | residual true, expansion 10 (L262, L391) |
| o03 | `:298` | v1, empty book | ok | ok | expansion 10 (L263, L392) |
| o04 | `:306` | v1 + asset gate | ok | ok | counts eligible makers (L264, L393) |
| o05 | `:312` | pre-v1 + asset gate | ok | ok | historical every-maker count (L265, L394) |
| d01 | `pr780_edge_deposit.rs:64` | v1 deposit one below its floor | ok | ok | `Err(InsufficientFee)`, ledger unchanged (L250, L379) |
| d02 | `:73` | v1 deposit at its floor | ok | ok | `Ok(())` (L251, L380) |
| d03 | `:82` | at floor, stale signature | ok | ok | `Err(InvalidSignature)` (L252, L381) |
| d04 | `:92` | Root algorithm, no everyday witness | ok | ok | floor 168 = `signed_fee_v1(approval=false)`, approval=true 169 (L253, L382) |

The five red failures (n01, n02, n05, n06, p02) are the predeclared set (`review-run.sh` L39). On red, d01-d04 use the
shim's copy of head's `deposit_floor_v1`, so they compare head's quote with base execution.

## Mutants (`mutants.py` L27-54; head line numbers; log L614-739)

| id | head file:line | change | killed by PR tests | killed by edge tests | log |
|---|---|---|---|---|---|
| M1 | `nft_escrow_asset_execution.rs:2918` | v1 proof deferral removed (`if false`) | cutoff_before_proof, terms_before_proof (both sets) | n06 | L627-640 |
| M2 | `entrypoints.rs:1693` | v1 preflight drops `check_reserve_nav_floor` | terms_before_proof | n01 | L641-652 |
| M3 | `entrypoints.rs:1878` | v1 NavReserveSubmit refusals keep the fee policy | cutoff_before_proof, terms_before_proof | n02, n05, n06 | L653-670 |
| M4 | `fastswap_bridge.rs:515` | deposit floor `<` → `<=` | `guarded_fastlane_…` (**nda only**) | d02, d03 (both sets) | L671-683 |
| M5 | `fastlane_primary.rs:120` | `deposit_floor_v1` never prices everyday approval | `guarded_fastlane_…` (**nda only**) | none | L684-692 |
| M6 | `fees_offer_planning.rs:326` | v1 alone no longer adds the +10 first-balance charge | `issued_payment_prices_only_the_first_balance_record` | p02 | L693-704 |
| M7 | `fees_offer_planning.rs:662` | order estimate ignores maker eligibility | `pillar8_m1_dex_anti_poisoning_…` | none | L705-714 |
| M8 | `fees_offer_planning.rs:668` | +10 even when fully crossed | `pillar8_m1_dex_anti_poisoning_…` | o01 | L715-726 |
| M9 | `nav_overlay.rs:861` | submission window one block longer | cutoff_before_proof | none | L727-736 |

9/9 killed; no mutant is killed only by the edge tests (L737). Per feature set: in the **default** build M4 is killed
only by edge tests d02/d03 (L682-683) and **M5 survives** (default rc 0, 23 passed, L689); both are killed in the nda build.

## Findings (bounded by the recorded results)

1. **Red/green is exact.** Base + the PR's tests: 0/4 (default) and 0/5 (nda) pass (L107-172); head and the trial merge
   pass 4/4 and 5/5 (L173-210). Full head lib binaries pass (476 default, 504 nda, 0 failed; L223-232); fmt clean (L233).
2. **Check ordering (NAV reserve).** With v1 active, a price above the floor, a wrong proof profile, an empty proof and
   short public values are refused with 0 charged, 0 Groth16 calls and an unchanged ledger (n01, n02, n05, n06); on base
   these report a 35057-35059 minimum or reach the proof and burn 40000 (n06). Pre-v1 heights keep the legacy order
   (n03, n04 identical on both trees); a bad proof with good terms still burns the declared fee once (n07).
3. **Issued payment row.** Under v1 a new line pays exactly +10 and the quote equals the burned fee (p02: 32/33);
   an existing zero-balance line and pre-v1 pay no record charge (p01, p03).
4. **Coverage gap (default build).** The deposit-floor tests live in `tests/root_profile_fastlane.rs`, which is
   `new-devnet-accounts`-only, so a default `cargo test -p postfiat-execution` does not exercise the everyday-approval
   pricing in `deposit_floor_v1` (M5 survives the default build, L689) and catches the floor boundary only via our
   d02/d03 (M4). A default-build unit test of `deposit_floor_v1` with and without an everyday witness would close it.
   d04 pins the no-witness (approval=false) path at the quote level; it does not pin the owned fixture's false/128
   case that citadelculture suggested in their review.
5. **Unchanged observation, outside the PR.** Pre-v1, `IssuedPaymentV2` quotes 22 while its byte base is 23, on both
   trees (p03, L271, L400).

## Deviations

- The card's `-p postat-execution` is read as `postfiat-execution` (the crate the PR touches).
- Run 01 was started with `CPUS=3 BUILD_JOBS=2` (cargo `-j2`), not `-j1`; the setting is not printed in the log. The fresh-clone rerun uses the runner defaults (`-j1`, 2 CPUs, 5500m).
- Red = merge base + the PR's test-file changes + `red-shim.py`, because the PR's tests use two items the PR adds to non-test source; the shim adds only those items, verbatim from head, and changes no base execution path.
- Edge-test red expectations were corrected after two unrecorded rehearsals and before the code freeze `59c10d7` (n07, p01, d01, d02 behave the same on base).
- The runner does not revert the scratch tree after its last stage; the final revert after run 01 is recorded separately (`logs/02-revert-check.log`).
- The PR head moved to `5677cb5d` (docs JSON only) during the run and the PR was merged (`b76ac946`) before this review was posted; the review is a post-merge COMMENT and the Rust results apply unchanged (logs 03, 04).
- In the published `logs/01-review-run.log` the UTC offsets of the 10 PR commit dates (L13-22) are replaced by `<redacted-offset>`; nothing else differs from the raw run output.
- Runs were on the second operator host, where the pinned rust image was already present; nothing was pulled by the runner.
