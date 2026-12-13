# PR #441 post-merge check: FastPay committee quorum vs issue #381

Independent, offline verification of [postfiatorg/postfiatl1v2 PR #441](https://github.com/postfiatorg/postfiatl1v2/pull/441)
("Take FastPay quorum and membership from the active committee in wallet-proxy and rpc_sdk"; squash merge
`371d4594902bcf50e714cbf63a5f8f350506a6fe`, only parent `a97859759b6d6e52e05bf98f6d9548c5223a7376`) against
[issue #381](https://github.com/postfiatorg/postfiatl1v2/issues/381), which is still open. Current `main` at review time:
`545b5e74c77f081a1f8c32dfad4250fdb29813d1` (2026-12-13). Prepared by an AI coding agent operated by darkmatter-sudo.

All tests ran in throwaway containers with `--network none`: `node:22-bookworm-slim` for the wallet proxy and
`rust:1.95.0-bookworm` (`l1v2-cargo.sh`, 4 GB, 2 jobs) for `postfiat-rpc-sdk`. Every validator is a local TCP stub;
no live node, wallet, key or RPC endpoint was used. The node containers on the test host were only read with
`docker inspect` before and after (log 01 L4-6, L377-379).

**Result: 51/51 checks pass (`RESULT fails=0`, log 01 L381). All six #381 sites are committee-based on the merge commit
and on current main. One documented, intentional list-based path remains in `rpc_sdk` (site 5 below).**

## Files

| file | what |
|---|---|
| `review-run.sh` | the recorded runner, steps 1-8 below; prints `CHECK ok/FAIL` lines and `RESULT fails=N` |
| `sitetable.sh` | builds the six-site table on parent / merge / main from fixed regexes (fleet form, committee form, residual) |
| `tests/adversarial_committee_quorum.js` | 11 out-of-tree adversarial cases against `wallet-proxy/server.js` of any tree |
| `mutate.py` | puts one fleet-based line back into a scratch copy of `rpc-routing.js` (M1, M2), exactly once, prints the diff |
| `l1v2-cargo.sh` | cargo in a throwaway rust container, `--network none` except for `cargo fetch` |
| `fresh-clone.sh` | anonymous re-check: clone this repo at a pinned commit, `sha256sum -c`, re-run `review-run.sh`, raw URLs |
| `logs/01-review-run.log` | recorded run 03 (2026-12-13T11:01:03Z - 11:06:30Z), runner at `9070d045e6ea2740ec152f8b19f164937095ec50` |
| `SHA256SUMS` | sha256 of every other file in this folder |

The fresh-clone transcript (`logs/02-fresh-clone.log`) is added in a later, log-only commit, so it is not listed in
`SHA256SUMS` of the commit it checks.

## 1. Six-site table (log 01 L26-59)

Line numbers per tree; issue #381 cites lines on `cade001b2`, which is an ancestor of the parent.

| site | issue #381 item | parent `a97859759b6d` | merge `371d4594902b` | main `545b5e74c77f` |
|---|---|---|---|---|
| 1 | `waitForFastpayConvergedGroup` quorum | rpc-routing.js:904 `bftQuorumThreshold(fleet.length)` - still-fleet | :1233 `committee.quorum` - fixed | :1868 - fixed |
| 2 | certificate vote quorum + membership | :1553 "distinct fleet votes" - still-fleet | :2163 "distinct committee votes" - fixed | :3247 - fixed |
| 3a | route warmup quorum | :1860 `majority/RPC_FLEET.length` - still-fleet | :2249 "converged committee validators (need q)" - fixed | :3349 - fixed |
| 3b | broadcast required-count default | :1936 `\|\| bftQuorumThreshold(RPC_FLEET.length)` - still-fleet | :2350 `committee.validator_count` - fixed | :3450 - fixed |
| 4 | "exact-six replication" messages | :1799, :1836 - still-fleet | :2176, :2216 "fleet replication" - fixed | :3260, :3316 - fixed |
| 5 | rpc_sdk validators-file key count | main.rs:1661 `!= validator_count` - still-fleet | :1618 committee pinned to capabilities - **changed** (list path :1692) | :1934 - **changed** (list path :2008) |
| 6 | rpc_sdk response `fleet_count` check | main.rs:1767 - still-fleet | :1875 `committee_validator_count` - fixed | :2245 - fixed |

Sweep of main (log 01 L54-59): no `bftQuorumThreshold(fleet.length)` or `bftQuorumThreshold(RPC_FLEET.length)` is left. The
remaining calls check a committee's own quorum (L1191, L1220) or build the legacy `fleet_fallback` committee (L1241),
which #441 uses only when a strict majority of endpoints report both governed methods unsupported and no epoch is pinned.

Site 5 detail: with `--committee-file`, or a committee report / `FastPayRecoveryCommitteeV1` JSON passed as
`--validators-file`, the SDK checks the committee against the governed capabilities (domain, epoch, quorum, validator
count) and accepts votes only from its members. A plain `--validators-file` key list is still accepted when it has at
least `quorum` keys, and then that list defines the accepted signers. #441 documents this as the legacy path; operators
who want committee pinning should pass the committee file.

## 2. Upstream tests (log 01 L69-194)

| suite | parent | merge | main |
|---|---|---|---|
| wallet-proxy: `test_fastpay_committee_quorum.js` (added by #441), `test_fastpay_quorum.js`, `test_fastpay_route_warmup.js`, `test_fastpay_certificate_finality.js`, `test_fastpay_v3_certificate_finality.js`, `test_fastpay_v3_held_effect_delivery.js` | 5/5 files pass, 1 absent (6 PASS + 2 "passed" lines) | 6/6 files pass (15 PASS + 3 "passed" lines) | 6/6 files pass (15 PASS + 3 "passed" lines) |
| `cargo test -p postfiat-rpc-sdk --locked` | - | 273 passed, 0 failed (matches #441's "273 passed") | 322 passed, 0 failed |
| touched tests `fastpay_v3_cli_allows_fleet_size_different_from_committee_size`, `..._committee_file_pins_votes_and_acks_to_committee`, `..._signs_lock_bound_order_and_verifies_distinct_ack_quorum` | - | 3/3 ok | 3/3 ok |

## 3. Adversarial tests, red on the parent, green on merge and main (log 01 L196-277)

Each case starts a fresh proxy against a stub fleet and submits one `owned_apply` certificate through
`broadcastFastpayMutation`, or drives `resolveFastpayCommittee` (A6).

| case | setup | expect | parent | merge | main |
|---|---|---|---|---|---|
| A1 | fleet 6, committee 4 (q 3), 3 member votes | accepted | FAIL (needs 5 fleet votes) | PASS | PASS |
| A2 | fleet 3, committee 6 (q 5), 3 member votes | rejected | FAIL (accepted at q 3) | PASS | PASS |
| A3 | fleet v0,v1,x4,x5; committee v0-v3; votes v0,x4,x5 | rejected | FAIL (accepted) | PASS | PASS |
| A3b | fleet 7, committee v0-v4 (q 4); votes v0,v1,v2 + 2 non-members | rejected | FAIL (accepted) | PASS (vote filter: 3 committee votes, need 4) | PASS |
| A4 | committee 4; votes v0,v0,v0,v1 | rejected | PASS | PASS | PASS |
| A5a | every endpoint: `fastpay_recovery_committee_failed` | rejected | FAIL (accepted) | PASS | PASS |
| A5b | committee answers split 2/2 | rejected | FAIL (accepted) | PASS | PASS |
| A5c | 1/4 `unknown_method`, 3/4 failed, no epoch: no fleet fallback | rejected | FAIL (accepted) | PASS | PASS |
| A6 | slow epoch-1 lookup, cache cleared, epoch-2 cached, late epoch-1 answer | cache stays epoch 2 | FAIL (no committee lookup exists) | PASS | PASS |
| C1 | control: fleet = committee 4, 3 votes | accepted | PASS | PASS | PASS |
| C2 | control: fleet = committee 4, 2 votes | rejected | PASS | PASS | PASS |

Parent: 8 of 11 fail by assertion, exit 8, controls pass (L198-227). Merge and main: 11/11 (L249-252, L274-277).
A6 orders the race differently from #441's own cache test: the stale answer arrives after the fresh one is cached.

## 4. Mutation (log 01 L279-375)

| mutant | change in a scratch copy | killed by |
|---|---|---|
| M1 | vote filter `isFastpayCommitteeMember(committee, id)` -> `RPC_FLEET.some(...)` | A3b (merge L302, main L350) |
| M2 | convergence quorum `committee.quorum` -> `bftQuorumThreshold(fleet.length)` | A1 and A2 (merge L325, main L373) |

After the mutants both worktrees are clean and `rpc-routing.js` equals the HEAD blob (L326-327, L374-375).

## Deviations

- `npm ci` (from `package-lock.json`) and `cargo fetch --locked` download dependencies before the tests; this is the only
  network use. Every test ran with `--network none`.
- The parent has no `test_fastpay_committee_quorum.js` and no committee lookup, so A6 fails there because the API does not
  exist, not by a wrong answer.
- `python/postfiat_rpc/wallet.py` is outside #381 and #441 and was not checked.

## Reproduce

```
git clone https://github.com/darkmatter-sudo/pft-ledger-stats.git && cd pft-ledger-stats/reviews/pr441-fastpay-committee-quorum
git clone https://github.com/postfiatorg/postfiatl1v2.git ~/.cache/l1v2
./review-run.sh ~/.cache/l1v2 "$(mktemp -d -p ~/.cache)" | tee run.log     # needs docker, git, python3
./fresh-clone.sh <commit-sha>                                              # anonymous end-to-end re-check
```
