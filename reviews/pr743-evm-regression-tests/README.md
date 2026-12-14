# PR #743 review: EVM contract regression tests

Independent check of [postfiatorg/postfiatl1v2 PR #743](https://github.com/postfiatorg/postfiatl1v2/pull/743)
("Add EVM contract regression tests", head `8ea858d71a4f1feef5c4238ca9081cd29f48ab35`) against its
merge-base `4c467cf3f81f112b390816a5df51e30e29cbbf78`. The PR changes only Solidity test files under
`crates/ethereum-contracts/test/`.

Prepared by an AI coding agent operated by darkmatter-sudo.

## Pins

| item | value |
|---|---|
| merge-base | `4c467cf3f81f112b390816a5df51e30e29cbbf78` |
| PR head | `8ea858d71a4f1feef5c4238ca9081cd29f48ab35` |
| main used for the merge-base check | `554b253c34c69783dbea971bf0b4dcfc229706b9` |
| Foundry image | `ghcr.io/foundry-rs/foundry@sha256:8347b728d5d393dac1c018691b36f506d23b9dcd78341d40ea0fcb11c3a19cdd` (forge 1.7.1) |
| Solc | 0.8.24, `solc-linux-amd64-v0.8.24+commit.e11b9ed9`, sha256 `fb03a29a517452b9f12bcf459ef37d0a543765bb3bbc911e70a87d6a37c30d5f` (matches binaries.soliditylang.org `list.json`) |
| fuzz seed | `0x743` for the main runs, `1`, `2`, `3` for the reruns |

## What the runner does

`review-run.sh <postfiatl1v2 clone> <empty scratch dir>`:

1. Checks the pinned commits and that the merge-base of the head and main is the pinned base. Also checks
   that the PR touches only `*.t.sol` files. Verifies the solc download against its pinned sha256 and the
   forge version in the pinned image.
2. Extracts `crates/ethereum-contracts` and `programs/` (one test reads a program-info file there) from
   both commits. Runs `forge test --no-match-path 'test/*Fork.t.sol'` on each tree with `--offline` in a
   `--network none` container capped at 3 GB / 2 CPUs, one container at a time. Prints every test with its
   status (`TEST base|head ...`), the counts, and the set difference (`ONLY_HEAD` / `ONLY_BASE`).
3. Reruns both full suites three times with different fuzz seeds and compares each rerun with the main
   run (`RERUN`, `RERUN_ONLY_HEAD`).
4. Prints the deleted lines and the `require`/`expectRevert` lines of the one rewritten test, before and
   after (`DEL`, `ASSERT`).
5. Applies each source mutant from `mutants.tsv` to `src/`. The old text must occur exactly once and the
   mutated file must be `forge fmt` clean. The runner runs the full suite on the head, then on the base.
   Output: `MUTANT_RESULT <id> head=KILLED|SURVIVED base=... coverage=NEW|existing|none`, plus a `KILL`
   line with the reason for every failing test. `NEW` means the mutant is killed on the head but survives
   on the base.
6. Copies the throwaway edge tests in `tests/` (not part of the PR) into the head tree and runs them. Then
   it applies each mutant named in a `// KILLS <mutant> <test>` line and checks that the edge test fails.
7. Removes the scratch build trees and checks that no forge container is left and that the local node
   containers are unchanged.

It prints `CHECK ok|FAIL` lines and ends with `RESULT fails=N`. Exit code 0 only if N=0. No live node,
wallet, key or RPC is used.

`fresh-clone.sh <pft-ledger-stats commit>` clones this repo and postfiatl1v2 anonymously, verifies
`SHA256SUMS`, runs the cloned runner end to end, and checks every file of this folder as a pinned raw URL.

## Results

All numbers below come from the recorded run `logs/01-review-run.log` (runner at commit
`891f6f2bcbc5dfddcb9c7c46018d1f611eadc3b2`, `RESULT fails=0` at L867). `L<n>` is a line of that log.

### Test counts and set difference

| claim | result | log |
|---|---|---|
| base suite (merge-base, fork tests excluded) | 25 suites, 219 tests, 219 passed | L33 |
| head suite (PR head, fork tests excluded) | 28 suites, 231 tests, 231 passed | L35 |
| PR body: "passed all 231 tests" | agrees: head has 231 tests | L487-L488 |
| tests only on head / only on base | 12 / 0 (common 219); 219 + 12 = 231 | L489-L503 |
| common tests with a different status | none | L504 |
| reruns with fuzz seeds 1, 2, 3 | base 219/219 and head 231/231 each time, identical to the main run | L507-L518 |
| the 12 new tests in every rerun | Success in all 3 | L520-L531 |

No disagreement with the 231-test claim. No test differs between the trees except the 12 added ones,
and none is flaky in 4 runs per tree.

### The 19 deleted lines (L533-L593)

All 19 are in `test/ExitExecutorV1.t.sol`. The `Reverter` helper contract is removed and
`MockVenue` gets a `setUnavailable` switch and a `VenueUnavailable` error instead.
`test_failed_call_reverts_whole_batch_with_reason` is rewritten to fail the real venue call. The old test
had 1 `expectRevert` and 1 `require` (balance unchanged). The new test has 1 `expectRevert` and 6
`require`s: balance, venue credit and nonce unchanged after the revert, then a retry with the same signed
inputs that unwraps once, credits once and advances the nonce once (L583-L593). No assertion is removed
or weakened.

### Source mutants (21, `mutants.tsv`)

Each mutant is applied to `src/` of the head tree (old text exactly once, formatted with forge fmt), then
the full non-fork suite is run; the same mutant is then run on the base tree. `NEW` = killed on head,
survives on base.

| id | behaviour | head | base | coverage | head killing test(s) (log) |
|---|---|---|---|---|---|
| M01 | bridge backing (`totalObligations +=`) | KILLED | KILLED | existing | 8 tests incl. testFuzz_StatefulBackingAfterEveryTransition (L601-L616) |
| M02 | bridge backing (`totalObligations -=`) | KILLED | KILLED | existing | 4 tests (L622-L629) |
| M03 | unsolicited WETH counted as deposit | KILLED | SURVIVED | NEW | testFuzz_StatefulBackingAfterEveryTransition (L635-L638) |
| M04 | vault reuse (`>` -> `>=` on obligations) | KILLED | KILLED | existing | 4 tests incl. testSecondDepositAndFullExitReconcileAfterZero (L644-L651) |
| M05 | exit error drops revert data | KILLED | KILLED | existing | test_failed_call_reverts_whole_batch_with_reason (L657-L661) |
| M06 | exit batch not atomic (`continue`) | KILLED | KILLED | existing | test_failed_call_reverts_whole_batch_with_reason (L667-L671) |
| M07 | exit nonce `+ 2` | KILLED | KILLED | existing | 4 tests (L677-L686) |
| M08 | NAV latest swap index after wrap | KILLED | KILLED | existing | 3 tests (L692-L698) |
| M09 | NAV latest depth index after wrap | KILLED | KILLED | existing | 3 tests (L704-L710) |
| M10 | NAV swap checkpoint root not chained | KILLED | SURVIVED | NEW | testCheckpointRootsIncludeEvictedObservations (L716-L719) |
| M11 | NAV depth checkpoint root not chained | KILLED | SURVIVED | NEW | testCheckpointRootsIncludeEvictedObservations (L725-L728) |
| M12 | NAV ring buffer write slot | KILLED | SURVIVED | NEW | 2 NAVGuardHookBuffer tests (L734-L738) |
| M13 | migration rounds up instead of down | KILLED | KILLED | existing | 3 tests incl. testTwoHalfMigrationsLeaveOneSuccessorAtomInReserve (L744-L751) |
| M14 | ARC digest keccak256 instead of sha256 | KILLED | KILLED | existing | 2 tests (L757-L762) |
| M15 | ARC sha256 of the first 64 bytes only | KILLED | SURVIVED | NEW | testSha256BoundaryVectors (L768-L771) |
| M16 | USDC pull event with wrong payer | KILLED | SURVIVED | NEW | testPullWithExactAllowanceSucceedsAndConsumesAllowance (L777-L780) |
| M17 | USDC pull accepts `received < amount` (`!=` -> `>`) | SURVIVED | SURVIVED | none | - (L788) |
| M18 | policy record id ignores venue | KILLED | SURVIVED | NEW | testSamePolicyHashRegistersDistinctRecordsAtDistinctVenues (L794-L797) |
| M19 | parameter pin key ignores venue | SURVIVED | SURVIVED | none | - (L805) |
| M20 | parameter change check inverted | KILLED | KILLED | existing | testPreventsSilentParameterChangesAndDuplicateRegistration (L811-L815) |
| M21 | exit deadline `>` -> `>=` | SURVIVED | SURVIVED | none | - (L823) |

Totals: 21 mutants, 18 killed on head, 3 survived, 7 newly covered by the PR (L824-L826). Every claimed
area (bridge backing, unsolicited WETH, vault reuse, exit batch error/atomicity/nonce, NAV wrap and
checkpoints, migration rounding, ARC sha256, USDC pull, policy isolation) has at least one mutant killed on
head.

### Throwaway edge tests (`tests/`, not pushed to the PR)

7 tests, 7/7 pass on the unmutated head (L829-L837). Each `// KILLS` pair then runs the edge test with the
mutant applied:

| edge test | purpose | mutant | result (log) |
|---|---|---|---|
| testEdgeFeeOnTransferRejected | token that delivers less than `amount` must be rejected | M17 | Failure = killed (L838) |
| testEdgeWrongDecimalsRejected | 18-decimal token rejected with `WrongDecimals` (uncovered boundary, no mutant) | - | Success on head (L830) |
| testEdgeFailedBatchKeepsNonceForAnotherBatch | a reverted batch keeps the nonce for a different batch | M07 | killed (L841) |
| testEdgeLongRevertDataPreserved | revert data longer than a 36-byte custom error (an `Error(string)`) is passed through whole | M05 | killed (L844) |
| testEdgeDeadlineIsInclusive | execution at exactly `deadline` succeeds | M21 | killed (L847) |
| testEdgeMigrationDustBoundary | input just below one successor atom releases nothing | M13 | killed (L850) |
| testEdgeParameterPinIsPerVenue | parameter pin is per venue and still blocks a change at the same venue | M19, M20 | killed (L853, L856) |

The three surviving mutants are each killed by one edge test, so each is a small test gap, not a
contract bug: fee-on-transfer tokens (M17), per-venue parameter pinning (M19) and the inclusive deadline
(M21).

### Cleanup

No forge container left, scratch build directories removed, local node containers unchanged
(L862-L865).

### Fresh clone (`logs/02-fresh-clone.log`)

`fresh-clone.sh 01ad6ff97fe84728b436233a2b36a74a4b525ca7` was run from an anonymous clone with fresh scratch
directories and a fresh solc download. `sha256sum -c SHA256SUMS` OK (L6-L18). The cloned runner reproduced the
recorded counts: base 219/219 (L52), head 231/231 (L54), 231 = PR claim (L507), only-head 12 / only-base 0
(L520), reruns stable (L526-L536), 21 mutants with the same per-mutant results, 18 killed / 3 survived / 7 new
(L635-L843), edge tests 7/7 (L856), `RESULT fails=0` (L886). All 11 pinned raw URLs returned 200, and the
transcript ends `FRESH CLONE ... failures=0` (L904). The last line `exit=0` was appended by the caller.
