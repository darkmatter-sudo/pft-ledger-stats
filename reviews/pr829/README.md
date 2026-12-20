# PR #829 review: FastSwap fee test prices the payload it checks

Independent Linux review of [postfiatorg/postfiatl1v2 PR #829](https://github.com/postfiatorg/postfiatl1v2/pull/829)
by @bradsbots, "Price the payload the FastSwap fee test checks, and pin the 512-byte step" (fixes #828).
Prepared by an AI coding agent operated by darkmatter-sudo.

| pin | SHA |
|---|---|
| PR head | `a02fad831245a302007d7bce3e73068ce2550f9b` |
| PR base = merge base with main | `276b64cbdb77b1e8acfc6445669561dc461f0d20` |
| postfiatl1v2 main (ls-remote 2026-12-20T06:10Z) | `9636b309e1fab4521185a3aabf412557e8fbe246` |

Scope: crate `postfiat-execution` only, file `crates/execution/src/fastswap.rs` (the PR's only file, test code
inside `mod tests`). `postfiat-node` is not built, no live network is used, and the scratch probe and mutants
are never pushed upstream.

## Files

| file | what |
|---|---|
| `review-run.sh` | the recorded runner (steps 1-8 below); every build/test in a throwaway `rust:1.95.0-bookworm` container, `--network none --offline` after the dependency fetch |
| `mutants.py` | the named test-code mutants, the red-tree builders (`red-base`, `red-revert`) and an exactly-once match check |
| `probe.rs` | scratch-only probe test inserted at the end of `mod tests` in a private tree |
| `fresh-clone.sh` | anonymous clone of this repo at a pinned commit + `sha256sum -c` + re-run of steps 1, 4, 5 with empty caches |
| `SHA256SUMS` | sha256 of every other file in this folder |
| `logs/` | published logs (see the claim table) |

## Runner steps

1. pins, merge base, PR file list and hashes, mutant match check, `cargo fetch --locked`
2. builds: lib test binary for base and head, `rel` = `--release --features new-devnet-accounts --lib` (the flags of
   `scripts/test-appointed-account-kinds`, CI job `release-node`) and `dbg` = default features, debug profile
3. the existing test `fee_schedule_v1_fastswap_height_and_party_split`: 10,000 fresh processes of the release binary per tree
4. red/green of the new test `fee_schedule_v1_fastswap_settlement_fee_at_a_512_byte_step`, 200 fresh runs each:
   red-a (base + the new test and its two helpers, with the base test's one-shot pricing), green (head),
   red-c (head with only `price_settlement_half` reverted to one-shot); `git diff` of each tree printed
5. scratch probe: 2,000 settlements with fresh hedged ML-DSA signatures, priced by the PR helper
6. test-code mutants, each built on head and run against both PR tests; kill assertion printed per kill.
   The mutant set is M1-M3 and M5-M7; all must be killed. M4 and M8 are equivalence checks, applied the same way but
   reported as `EQUIV_RESULT` and outside the mutant set. M4 (leave `authorization_1` randomized) must survive: the pad is computed
   from the length measured after that line and only `authorization_0` is padded, so no assertion can change. The
   rehearsal showed it surviving; the `fill(0)` keeps the payload length the same from run to run, it is not load-bearing.
   M8 (drop the odd-step-count correction) is graded the same way: with zeroed signatures and seeded keys the payload
   length is fixed, and its step count is already odd at both remainders, so the branch is never taken for this fixture;
   the test's own `assert_eq!(pinned.div_ceil(512) % 2, 1)` still passing under M8 proves it. The branch only guards
   future fixture changes (noted in the review).
7. full `--lib` suites base vs head under `rel` and `dbg`, failure sets compared; head `cargo fmt --all -- --check`
   and `cargo clippy -p postfiat-execution --all-targets -- -D warnings`
8. live node containers unchanged (read-only `docker inspect`)

## Claim table

All line numbers are in [`logs/01-review-run.log`](logs/01-review-run.log) (recorded run 01, code at the freeze commit
`c14e0767a92b68d8d99b8ab270151de0dd64e774`, `RESULT fails=0` at L381). "rel" = `--release --features new-devnet-accounts --lib`
(CI job `release-node`), "dbg" = default features, debug profile.

| card clause | result | log:line |
|---|---|---|
| base 276b64cb, head a02fad83, main 9636b309; merge base = base | all present, merge base = pinned base | L9-15 |
| PR scope | exactly one file, `crates/execution/src/fastswap.rs` (+76 -11) | L17-18 |
| capped `rust:1.95.0-bookworm` builds, both trees, rel and dbg | 4 lib test binaries built (`--memory 4500m`), sha256 per binary | L5, L25-26, L37-48 |
| existing fee test, 10,000 fresh release-binary runs per tree | base 11/10000 fail, head 0/10000 | L51, L62, L65-66 |
| base panic lines | all 11 at `fastswap.rs:1092:9`, `check_fastswap_fee(...).is_ok()` | L54-55, L67 |
| red on base + new test (red-a), tree diff | 200/200 fail at L1128 `is_ok()`; diff +81 -0 | L72-169, L203 |
| green on head, 200 runs | 200/200 pass | L70, L205 |
| red with only `price_settlement_half` reverted (red-c), tree diff | 200/200 fail at L1106 `is_ok()`; diff +5 -11 | L170-202, L204 |
| scratch probe, >= 2,000 hedged-signature settlements | 2000 settlements, payload 529655-529971 bytes | L207-215 |
| payload lengths | 64-byte histogram | L216-222 |
| 512-byte-step parity | 4 settlements crossed a step when the fees were set (q 1035 -> 1036); the probe asserts `half != oneshot` exactly when the step count before is odd (probe.rs L54) | L224-227 |
| bounded fixpoint iterations | iters2=1996, iters3=4, iters4=0 (bound 4) | L214, L236 |
| probe assertions | 14000 passed (7 per settlement); the base one-shot price was rejected by `check_fastswap_fee` in the same 4 rows | L214, L229-235 |
| >= 5 named head-test mutants, all killed | M1-M3, M5-M7: 6/6 KILLED, each with its killing assertion (`KILL_ASSERT`) | L239-246, L247-335, L348-349 |
| mutant-killing assertions | M1 L1070 + L1106; M2, M3, M7 L1106; M5 L1101 `pinned % 512 == rem`; M6 L1111 `is_err()` | L257, L260, L273, L286, L308, L321, L334 |
| equivalence checks (outside the mutant set) | M4, M8 survived as predicted, reasons in their definitions | L242, L246, L295, L345, L347, L350 |
| full `--lib` suites, base vs head, both feature configurations | rel 504 vs 505 passed, dbg 477 vs 478 passed, 0 failing in all four; failure sets identical; +1 = the new test | L353-366 |
| head `cargo fmt --all -- --check` | rc 0, 0 `Diff in` lines (208 nightly-option warnings from the repo's rustfmt.toml) | L367-368 |
| head `cargo clippy -p postfiat-execution --all-targets -- -D warnings` | rc 0, 0 warning/error lines | L373-374 |
| no live network, `postfiat-node` not built, live nodes untouched | builds `--network none --offline` after the fetch; containers unchanged | L2-3, L376-379 |
| deviations | M4 and M8 are run and reported as equivalence checks, not as mutants (no assertion can see them with this fixture; reasons at L242/L246); every other clause is met as written | L242, L246, L347 |

The fresh public-clone transcript (`logs/02-fresh-clone.log`, hashes + red/green + probe re-run with empty caches, review read-back)
is committed after this commit, with only that log file added.
