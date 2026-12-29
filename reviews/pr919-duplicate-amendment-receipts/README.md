# PR #919 review: rejected duplicate_amendment receipts + BFT quorum negative tests

Independent Linux review of [postfiatorg/postfiatl1v2 PR #919](https://github.com/postfiatorg/postfiatl1v2/pull/919)
("storage/governance: preserve rejected duplicate_amendment receipts and add BFT quorum negative tests",
secondfmaster). It complements the maintainer's approval: red/green on Linux, each storage guard reverted alone,
exactness edges the PR's tests do not cover, and the maintainer's two non-blocking points reproduced.

| pin | SHA |
|---|---|
| PR head reviewed (source + two merges of main) | `6103f191b233f5a6c81e15bd9bdac1e30ed38638` |
| PR source commit (the only non-merge commit, approved by the maintainer) | `11f6692d237b515f9ab33e982fa82eb89a00d2a1` |
| base = main when the review was requested = merge base | `92479fca1eb020d0905900b002ed02da64ea7578` |
| squash merge of the PR into main (2026-12-29T01:49:53Z) | `a86c34832ed6346f43a1bee5f519dfedf20d4145` |
| bundle code (PIN) | `0568de14cecc811cdaf3e1af61c1f88c87cabf64` |

The PR was merged at head `6103f191` while this review was in progress. The recorded run checks that the merge
commit's parent is the base and that the four PR files are byte-identical at head and merge (log lines 30-34), so
every result below applies to the merged code. None of the four files changed on main between the merge and
`2f40e8c5d` (main at the time of the run).

Nothing here touches a live node, validator key, wallet or RPC: every build and test runs in a throwaway
`rust:1.95.0-bookworm` container with `--network none`, `--offline` and `--locked`, and the tests create throwaway
chains with generated keys under the container's `/tmp`.

## Files

| file | what |
|---|---|
| `review-run.sh` | the evidence script (CHECK lines, `RESULT fails=N`) |
| `guards_pr919.py` | reverts one storage guard (G1/G2/G3) in a head workspace, production code only; `restore` checks sha256 |
| `review/review_pr919_storage.rs` | review-only exactness edges S01-S20 (file store), wired in as a test module |
| `review/review_pr919_txn.rs` | review-only transactional-store edges T01-T18 |
| `review/review_pr919_node.rs` | N1 (maintainer point 1) and N2 (maintainer point 2) node-level scenarios |
| `fresh-clone.sh` | anonymous clone of this repo at PIN, sha256 of the bundle, then one `review-run.sh` run |
| `logs/01-fresh-clone-review.log` | the single recorded run (fresh clone at PIN, 26 CHECK ok, 0 FAIL) |
| `logs/out/` | every cargo test transcript (`*.txt`), per-test results (`*.tests`), `guards.md`, `n1-error.txt` |
| `SHA256SUMS` | sha256 of every file above |

Reproduce (needs Docker with the local image `rust:1.95.0-bookworm`, git, curl, python3, ~8 GiB RAM):

```
git clone https://github.com/postfiatorg/postfiatl1v2 l1v2
curl -sO https://raw.githubusercontent.com/darkmatter-sudo/pft-ledger-stats/0568de14cecc811cdaf3e1af61c1f88c87cabf64/reviews/pr919-duplicate-amendment-receipts/fresh-clone.sh
bash fresh-clone.sh 0568de14cecc811cdaf3e1af61c1f88c87cabf64 l1v2 work
```

## Claims (log = `logs/01-fresh-clone-review.log`)

| # | PR claim / card item | result | log lines |
|---|---|---|---|
| 1 | head, source and base pinned; head unchanged on `refs/pull/919/head`; PR merged as `a86c3483` with parent = base and the four PR files identical to head | confirmed | 25-35 |
| 2 | the PR changes exactly 4 files (+315 -3); the two merges of main add nothing to them | confirmed: numstat 25/1, 180/0, 39/0, 71/2; base..head patch-id = source commit patch-id | 36-42 |
| 3 | Cargo.lock / rust-toolchain.toml unchanged; `cargo fetch --locked` works | confirmed | 43-45 |
| 4 | head: `cargo test -p postfiat-storage receipt` passes, both new storage tests included | confirmed: rc 0, 8 passed, 0 failed | 48-51 |
| 5 | head: `governance_bft_quorum` 28 passed | confirmed: rc 0, 28 passed, 0 failed, all 4 new tests among them | 52-56 |
| 6 | head with `--features new-devnet-accounts`: 31 passed | confirmed: rc 0, 31 passed, 0 failed | 57-60 |
| 7 | required base failure: on main the replay + fresh duplicate test fails with the file-store read error | confirmed: rc 101, 27 passed, exactly `governance_bft_replay_and_fresh_duplicate_have_distinct_outcomes` failed (panic at governance_bft_quorum.rs:647); error text "appended receipt `39c4…a642` conflicts with materialized receipt" in `logs/out/base-gov.txt` line 43 | 62-71 |
| 8 | base storage receipt tests (main's own) pass | confirmed: rc 0, 6 passed | 72-75 |
| 9 | G1 (file store `merge_appended_receipt` duplicate-after-acceptance branch) is needed | killed: storage receipt rc 101 and governance rc 101; killing tests listed | 78-91 |
| 10 | G2 (transactional `validate_receipt_history` / `validate_receipt_transition` replay allowance + `seen_accepted`) is needed | killed by `receipt_history_keeps_the_rejection_after_a_committed_amendment` (storage rc 101); the governance suite alone does not kill it (rc 0, 28 passed) because it runs on the file store | 92-108 |
| 11 | G3 (crash recovery `existing_commit_suffix` duplicate-occurrence match) is needed | killed by the governance replay test (rc 101); the storage suite alone does not kill it (rc 0) | 109-121 |
| 12 | the replay allowance is exact: any difference in fee_burned, fee_charged, minimum_fee, message, code (incl. trailing space), tx_id or accepted flag is refused | confirmed: S01-S13, 0 unexpected | 127-139 |
| 13 | file-store merge semantics around the allowance | S14 [acc,dup]+dup -> 3 rows; S15 [acc,dup]+acc -> idempotent no-op (2 rows, first-match dedupe); S16 [rej]+acc replaced in place; S17-S20 as expected | 140-148 |
| 14 | transactional history/transition rules | T01-T18 as expected: [acc,dup(,dup)] valid with or without a prior precondition rejection (T01-T04, T11-T12); acceptance after the duplicate refused (T05-T06, T13-T14); precondition rejection after acceptance refused (T08-T10, T17); modified duplicate refused (T07, T16); non-increasing heights refused (T18) | 149-168 |
| 15 | maintainer point 1: file-store crash recovery of refused -> accepted -> repeated | reproduced (raw error on line 175, also `logs/out/n1-error.txt`): `Err: conflicting journal receipt <tx_id>`; control accepted -> repeated recovers `Ok` | 172-175, 183-184 |
| 16 | maintainer point 2: replay + fresh duplicate on a transactional store | confirmed: receipts read `["accepted", "duplicate_amendment"]`; the raw old batch itself is refused earlier by `storage_duplicate_record` | 176-182, 185-186 |
| 17 | whole run | `RESULT fails=0`, exit 0 | 189-190 |

Mechanism of point 1 (from the code, consistent with N1 line 174): the file-store merge replaces the rejected row
with the accepted one in place, so the materialized receipts hold 1 row for the tx while 2 earlier blocks carry it;
`existing_commit_suffix` then compares a count of 1 against 2 prior blocks and reports the accepted receipt as
conflicting with the final duplicate. This is open on main after the merge.

## Deviations

- The PR merged during the review (at the reviewed head, without the maintainer's two follow-up cleanups). The
  script's step 1 expects the merged state; the review therefore covers the merged code, and N1 is reported as an
  open follow-up on main rather than a merge blocker.
- Builds set `CARGO_PROFILE_{DEV,TEST}_DEBUG=0`: with debuginfo the postfiat-node lib test crate is OOM-killed under
  the 4.5 GiB container cap this 8 GiB host allows. No code, feature or test changes.
- The recorded run reused a cargo registry/toolchain cache and target dir from earlier unrecorded dev runs (printed
  on line 23 as `caches: cargo reused target reused`); before every cargo command the script touches the PR files and
  review modules so cargo rebuilds them (git-archive mtimes would otherwise let one workspace reuse another's build).
- G2 and G3 are each killed by one of the two PR suites only (claims 10 and 11): each suite exercises one store.
