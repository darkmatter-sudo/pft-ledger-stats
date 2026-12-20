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

(filled from the recorded log)
