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

Filled from the recorded run log in `logs/`, with every number taken from the log lines quoted next to it.
