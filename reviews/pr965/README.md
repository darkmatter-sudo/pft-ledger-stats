# PR #965 review: ledger-state-by-key spec section 6 against the code

Source-level spec-vs-code review of
[postfiatorg/postfiatl1v2 PR #965](https://github.com/postfiatorg/postfiatl1v2/pull/965)
("Ledger storage spec, section 6: payments wait instead of being refused, restart after a vote", goodalexander),
1 file, +14 -5, `docs/specs/ledger-state-by-key-v1.md`.

**Scope, stated up front.** Source-level only: `git grep`, `git show` and `git diff` at the two pins. No Rust build,
no test run, no node, key, wallet or RPC. Every class below comes from source presence or absence, never from
running code. The only write to postfiatl1v2 is one AI-disclosed COMMENT review. `pins.sh` reads the PR state
with the host's `gh pr view` (read-only public data); everything else is plain `git` on an anonymous clone.

| Pin | Commit |
| --- | --- |
| PR head (reviewed, card pin) | `116f0920264b59ce5db7ef191c4123d9179fff80` |
| base (card pin, = main, = merge base) | `8287d3884db6763f35c2c62394a06934049b47aa` |
| spec sha256 at base / head | `6f2e28f0…1da93` / `7c4bae6a…4a521` (`logs/01-review-run.log`:34-35) |
| checker code (frozen before the recorded run) | `28b84f9dd0cdfada7c43bb5bf002144574401205` |
| recorded run committed | `ccb9f1a6e819511b816bb0567e4834b3b973e5da` |
| COMMENT review | [6572052653](https://github.com/postfiatorg/postfiatl1v2/pull/965#pullrequestreview-6572052653), state COMMENTED, commit_id `116f0920`, 2026-12-31T08:27:20Z (`data/review-6572052653.meta`) |

Pin drift: none. The live PR head equals the card head (`logs/01-review-run.log`:21). Main has 0 commits since
the base, so none touch the spec file (`:33`). The PR is open and unmerged (`:19`).

Merge note (added after the submission): PR #965 merged at 2026-12-31T08:40:55Z, after the recorded fresh clone
(`logs/02-fresh-clone.log`), as squash commit `118ce33dd0051efae45965aa07097620af468a2e` (one parent = the card
base `8287d388`). `merge-check.sh` records it in `logs/03-merge-check.log` (11 CHECK ok, RESULT fails=0):
the final PR head was the card head (:7, :10), `git diff 116f0920… 118ce33d… -- docs/specs/ledger-state-by-key-v1.md`
is empty (:17-19), the whole tree at the merge equals the card head tree `9c0abe6a` (:20-24), the spec sha256 is
`7c4bae6a…4a521` at both (:25-27), and the control diff base -> merge on the spec is the reviewed +14 -5 (:28-30).
The reviewed text is exactly what landed on main; the review and its results are unchanged.

## Results

`logs/01-review-run.log`:197-198 (claims, rules), :229-230 (test names), :343 (controls):

| Item | Count |
| --- | --- |
| current-behaviour claims | 10: SUPPORTED 10, CONTRADICTED 0, NOT-FOUND 0 |
| normative rules | 8: ahead-of-code 7, implemented 1, partial 0 |
| test-table names | 18 (18 unique), 5 in rows the PR changed (3 names new in this PR): found at base 0 / head 0, missing 18 / 18 |
| presence control for the test lookup | `witnessed_corrupt_final_requires_bound_external_reconciliation` found once at base and head (`crates/state_engine/tests/durability.rs:804`, :208-209) |
| deliberately wrong controls | 7, all FAIL for their stated reason |
| recorded run | 47 `CHECK ok`, 0 `CHECK FAIL`, `RESULT fails=0` (:349) |

All 18 table names are "planned". The section itself says "None exists yet" (spec L336), and C10 checks that.

### Claims (current behaviour) and rules: `claims.tsv`, evidence at base

| id | spec L (head) | class | evidence (base file:line) | log |
| --- | ---: | --- | --- | ---: |
| C01 engine supports a witness | 30 | SUPPORTED | `state_engine/src/api.rs` `pub trait Witness`; `store.rs:1199` `event("witness advance")` | 49 |
| C02 the node configures none | 30 | SUPPORTED | production `keyed_ledger/runtime.rs:423` (create) and `:453` (open_wait) pass `None`. The other 4 calls in the crate are in `#[cfg(test)]` modules (`keyed_ledger/fixture_audit.rs:52-53`, `keyed_ledger_replay.rs:158`, `:491`) and pass `None` too. No `impl Witness for` | 61 |
| C03 replaced-by-older-copy not noticed | 30 | SUPPORTED | `state_engine/README.md` "For rollback detection, provision..."; `store.rs:462` consults only a configured witness; follows from C02 | 69 |
| C04 always stops at a damaged complete record | 30 | SUPPORTED | `store.rs:754` `let Some(w) = &self.witness else { return Err(error) }`; truncation only after `confirm_damaged_append` at `:771` | 77 |
| C05 root in every block (`due = true`) | 30 | SUPPORTED | `keyed_ledger/certified.rs:445`. The only `due: false` is `keyed_ledger_replay.rs:318`, a test-only probe (`lib.rs:760` `#[cfg(all(test, feature = "keyed-ledger"))]`) | 86 |
| C06 the pending mark exists today | 281 | SUPPORTED | `storage/src/transactional.rs:92` `engine-publication-pending-v1`, read `:1169`, removed with the tip at `:1235` | 96 |
| C07 step 3 is empty in the node | 288 | SUPPORTED | as C02 | 107 |
| C08 the validator's vote is on disk | 308 | SUPPORTED | `vote_locks.rs:633` writes the block-proposal vote lock; `:767` `sync_all` | 115 |
| C09 a resent payment cannot execute twice | 310 | SUPPORTED | `mempool_pending_view.rs` "expected sequence"; `account_block_budget.rs` `FastPayVersionFenceV1` | 131 |
| C10 "None exists yet" | 336 | SUPPORTED | no `fn` for any table name at base or head (full list in the tests step) | 138 |
| R01 step-0 list of payers, key/settings changes, spent coins | 304 | ahead-of-code | `conflicting_payment_while_saving` absent at base and head | 144 |
| R02 receive-only accounts not entered | 304 | ahead-of-code | `shared_recipient_does_not_wait` absent | 149 |
| R03 wait until step 5, then examine against N | 306 | ahead-of-code | test absent. Today concurrent finality submits are refused: `rpc_cli.rs:2848` (+5 sites) "another finality submit is already in progress" | 161 |
| R04 deadline, then "try again", nothing stored | 306 | ahead-of-code | no "try again" answer outside tests. A busy store reaches clients as `storage_writer_busy` (`rpc_cli.rs:2451`) | 169 |
| R05 no waiting request holds a lock steps 1-5 need | 306 | ahead-of-code | `waiting_requests_hold_nothing` absent | 174 |
| R06 no payment/promise until the voted height's certified block | 308 | ahead-of-code | `no_promise_until_the_voted_height_is_known` absent; the input (vote lock, `vote_locks.rs:84`) exists | 182 |
| R07 every tool, also a reading one, exits on a second owner | 357 | ahead-of-code | `second_owner_refused` absent | 187 |
| R08 witness step exists only in the engine | 288 | implemented | `store.rs:1199` witness advance; `tests/durability.rs` `witnessed_corrupt_final_requires_bound_external_reconciliation` | 195 |

Scope of the claim list: every current-behaviour sentence the PR adds or moves (L30, L281, L288, L308-310), the
section's own "None exists yet" (L336), and the 7 normative rules of the rewritten "No second payment" part
(L304-308) plus the OWN-5 test row (L357). Unchanged parts of the spec were not classified.

### Controls (`controls.tsv`, `logs/01-review-run.log`:239-344)

| id | deliberately wrong row | FAIL reason (log line) |
| --- | --- | --- |
| K1 | the pending mark is absent at base | `absent /const ENGINE_PENDING/ ... 1 hit(s)` (247) |
| K2 | the planned test `owner_opens_store_once` exists at head | `testfn-present ... 0 hit(s)` (253) |
| K3 | the node passes `Some(witness)` to `open_wait` | `present /Engine::open_wait\(&dir, config, verify, Some/ ... 0 hit(s)` (259) |
| K4 | the base wording the PR removed ("gets \"try again\". It is never judged by the old view.") is still at head | `anchor not in` (264) |
| K5 | an ahead-of-code rule backed only by a present check | `class ahead-of-code needs a absent check` (271) |
| K6 | "`due = true`" checked over all of `crates/node/src`, including the test-only probe | `absent /due: false/ ... 1 hit(s)` (278) |
| K7 | the engine's own tests read as if they were node code (`lastarg=None` parser) | `lastarg=None ... 57 call(s), 13 not None` (341) |

## Review suggestions (posted, `data/review-6572052653.md`)

1. L30 `due = true`: name the certified path, so a later grep check does not trip on the test-only replay probe (minor).
2. L304/L306: the key/settings-change branch and the "list still being made" branch have no test-table row.
3. L353 `waiting_requests_hold_nothing` "as fast as without them" is not a deterministic pass/fail. Use a structural (lock) criterion or a stated tolerance.
4. L306: say whether today's refusals (`storage_writer_busy`, "another finality submit is already in progress") stay or are replaced by the wait.
5. L308: name the record that holds the stored votes (today the block-proposal vote lock in `vote_locks.rs`).

## Card clause map

| Card clause | Where |
| --- | --- |
| Step 1: pin PR refs, merge base, diffstat, main drift on the spec file, new head/merge | `pins.sh`; `logs/01-review-run.log`:11-37 (head == card :21, merge base :24, diffstat :26-30, drift 0 :31-33). Moved-head and merge branches at `pins.sh` (`NOTE live PR head MOVED`, `NOTE PR merged`) |
| Step 2: claims SUPPORTED/CONTRADICTED/NOT-FOUND with base file:line; rules implemented/partial/ahead-of-code | `specclaims.py claims`, `claims.tsv`; log :40-199 |
| Step 3: every changed test-table name at base and head, found/missing counts, planned label | `specclaims.py tests`; log :206-232 (5 changed-row names :229, counts :230, `MISSING (planned ...)` per row :210-227) |
| Step 3: at least 3 deliberately wrong controls that FAIL | `controls.tsv` (7); log :239-344 |
| Step 4: AI-disclosed COMMENT review with wording suggestions | review 6572052653; body snapshot `data/review-6572052653.md` (last line is the AI disclosure) |
| Step 4: checker, claims TSV, controls, redacted logs, README, counts, SHA256SUMS | this folder; `SHA256SUMS` |
| Step 5: fresh anonymous clone re-runs the checker; SHA-pinned raw URLs 200 | `fresh-clone.sh`; transcript `logs/02-fresh-clone.log` |
| Disclose source-only/no-Rust-build scope and pin drift | "Scope" and "Pin drift" above |

## Reproduce

```
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
bash reviews/pr965/review-run.sh l1v2 "$(mktemp -d -p ~/.cache)"   # ends RESULT fails=0
bash reviews/pr965/fresh-clone.sh <pft-ledger-stats commit> 6572052653
```

Needs `git`, `gh`, `python3` (stdlib only), `sha256sum`. `review-run.sh` checks for them first and exits 2 if
any is missing.
