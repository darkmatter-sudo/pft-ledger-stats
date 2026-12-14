# PR #693 review: FastPay account routing on the Wave D proxy, three trees

Independent, offline review of [postfiatorg/postfiatl1v2 PR #693](https://github.com/postfiatorg/postfiatl1v2/pull/693)
("Preserve FastPay account routing on the Wave D proxy", by goodalexander; head
`ef7ee0f1c2fc91f986300fd580957df70dc1c40e`, 2 commits, 2 files) on three trees: merge-base
`c845b063211e3fe728813d6d34cfa17b9f028632`, PR head, and current `main` `117110071ef4c5d02be62879de93528f64d82955`
(2026-12-13). Prepared by an AI coding agent operated by darkmatter-sudo.

**Disclosure up front:** PR #693 is still open, but both of its commits are already on `main` as cherry-picks
`0a5b305a` and `a524a9de`, which arrived with the merge of PR #713 (`b8794b59`, log 01 L17-L22). `test_read_replica_routing.js`
is identical on head and main, and the replica set is identical too (log 01 L23, L57). So "main" below is the merged
state of this change, and the review covers both the PR head and main.

Tests ran in a throwaway container with `--network none` and the tree mounted read-only: `node:22-bookworm-slim`
pinned by digest plus Debian `python3` (`Dockerfile.node-py`; node v22.24.0, Python 3.11.2, log 01 L66). Python is
needed only because `test_gate8.js` zips the wallet extension with `python3`. The only servers are mock RPC servers on
127.0.0.1 inside the container. No live wallet proxy, node, wallet, key or RPC endpoint was used. The node container on
the test host was only read with `docker inspect`, before and after (log 01 L4, L408-L409).

**Result: 46/46 checks pass (`RESULT fails=0`, log 01 L411). The change does what it says. Direct `account` reads, the
`account` majority read, and the wallet-subscription snapshot now go only to validators. Failover and one-validator-down
majority reads keep working, and the replica request count is unchanged. One FastPay-mutable read is still served by
replicas: `account_assets`, used by `wallet_subscribe` with `include_assets`. It matters only on `new-devnet-accounts`
builds (see Residuals). The full wallet-proxy suite passes on all three trees.**

## Files

| file | what |
|---|---|
| `review-run.sh` | the recorded runner, steps 1-8; prints `CHECK ok/FAIL` lines and `RESULT fails=N` |
| `claims.sh` | claim table: 17 fixed strings located on merge-base / head / main, printed as `sha:file:line` |
| `tests/routing_edges.js` | 18 out-of-tree cases (2 controls + E01-E13) driving the tree's own `rpc-routing.js` against stale replicas and fresh validators |
| `tests/suite.sh` | the full wallet-proxy suite, one process per `test_*.js` (same discovery, cwd and 120 s limit as `run_tests.js`) |
| `Dockerfile.node-py` | test image: pinned node digest + `python3` |
| `fresh-clone.sh` | anonymous re-check: clone this repo at a pinned commit, `sha256sum -c`, re-run `review-run.sh`, raw URLs |
| `logs/01-review-run.log` | the recorded run |
| `logs/02-fresh-clone.log` | the anonymous fresh-clone run at `bedb55572ddd5f99af0c16f073dded6816633b17` (51 checks ok, `failures=0`, L447) |
| `SHA256SUMS` | sha256 of every other file in this folder |

## Per-tree suite counts (log 01)

| tree | `test_read_replica_routing.js` | full wallet-proxy suite (files) |
|---|---|---|
| merge-base `c845b063` | exit 0 (L77) | 66 / 66 pass (L147) |
| head `ef7ee0f1` | exit 0 (L149) | 66 / 66 pass (L219) |
| main `11711007` | exit 0 (L221) | 68 / 68 pass (L293) |

The tree's own `run_tests.js` stops at the first failing file. `tests/suite.sh` runs every file on its own, so the count
is per file. Main has two more test files than the merge-base (diff at log 01 L295-L298).

## Red/green (log 01 step 5)

The head's `test_read_replica_routing.js` was run against the merge-base `rpc-routing.js`, then on the head:

```
L304 RED 1:AssertionError [ERR_ASSERTION]: The expression evaluated to a falsy value:
L305 RED 5:    at testReadRoutingAndWriteIsolation (/src/wallet-proxy/test_read_replica_routing.js:162:12)
L307 RED exit=1
L310 head L161-162:     assert.ok(accountTarget.endpoint.validatorId.startsWith('validator-'));
L311 GREEN exit=0 output_lines=1
L312 GREEN PASS test_read_replica_routing
```

The new `owned_objects` assertions (L175-L182) pass on the merge-base as well, because `owned_objects` was never a replica
method (log 01 L58). They guard against a regression rather than fix one. Mutant M2, which puts `owned_objects` back into
the set, shows that they catch it: the PR's own test fails at L176 (log 01 L332). Mutant M1 puts `account` back; the
test fails at L162, and the edge suite fails exactly the 8 cases that fail on the merge-base (log 01 L326). The
replica-count check (`replicaCountBeforeWrites`, 21-line block) is unchanged between the merge-base and the head (log 01
L316-L320). The new `before` checks are at L172 and L182 (log 01 L314-L315).

## Claim table (log 01 L26-L45)

| claim | merge-base c845b063 | head ef7ee0f1 | main 11711007 |
|---|---|---|---|
| 1 old set: account is a replica method (removed by the PR) | rpc-routing.js:1671 | absent | absent |
| 1 new set: account dropped, reason comment | absent | rpc-routing.js:1672 | rpc-routing.js:1676 |
| 1 new set first line (no account, no owned_objects) | absent | rpc-routing.js:1674 | rpc-routing.js:1678 |
| 2 resolveRpcTarget/majority gate: replica only for set members | rpc-routing.js:1696 | rpc-routing.js:1699 | rpc-routing.js:1703 |
| 2 rpcForwardLine: replica preferredEndpoint used only for set members | rpc-routing.js:1774 | rpc-routing.js:1777 | rpc-routing.js:1781 |
| 3 subscription snapshot: account via readFleetRpcMajority | rpc-routing.js:2365 | rpc-routing.js:2368 | rpc-routing.js:2372 |
| 3 subscription snapshot: owned_objects via readFleetRpcMajority | rpc-routing.js:2368 | rpc-routing.js:2371 | rpc-routing.js:2375 |
| R include_assets reads account_assets (still a replica method) | rpc-routing.js:2379 | rpc-routing.js:2382 | rpc-routing.js:2386 |
| R issued FastPay unwrap touches the recipient trustline | fastpay_recovery_node.rs:3707 | fastpay_recovery_node.rs:3707 | fastpay_recovery_node.rs:3729 |
| R issued-asset unwrap only on new-devnet-accounts builds | execution/src/owned_transfer.rs:1084 | owned_transfer.rs:1084 | owned_transfer.rs:1084 |
| R account_assets reads the FastPay view (read_fastpay_ledger +3 lines) | lifecycle_queries.rs:4946 | lifecycle_queries.rs:4946 | lifecycle_queries.rs:4956 |
| R non-transactional storage: FastPay view = stored ledger | fastpay_recovery_node.rs:1566 | fastpay_recovery_node.rs:1566 | fastpay_recovery_node.rs:1567 |
| R non-transactional storage: FastPay apply writes the stored ledger | fastpay_recovery_node.rs:3587 | fastpay_recovery_node.rs:3587 | fastpay_recovery_node.rs:3609 |
| T new test: direct account target must be a validator | absent | test_read_replica_routing.js:161 | test_read_replica_routing.js:161 |
| T new test: direct owned_objects target must be a validator | absent | test_read_replica_routing.js:175 | test_read_replica_routing.js:175 |
| T new test: replica request count unchanged by these reads | absent | test_read_replica_routing.js:172 | test_read_replica_routing.js:172 |
| T unchanged: replica count before writes | test_read_replica_routing.js:164 | test_read_replica_routing.js:188 | test_read_replica_routing.js:188 |

`wallet-proxy/` paths are under `wallet-proxy/`, `.rs` paths under `crates/node/src/` unless written otherwise. The
`read_fastpay_ledger` line under `account_assets` is checked by the runner on each tree (log 01 L48-L53). The set
changes by exactly one entry between the merge-base and the head: `account` is removed (log 01 L54-L56).

## Edge cases (`tests/routing_edges.js`, log 01 step 7)

Replicas answer with a stale view (native balance 100, trustline 5). Validators answer with the view after a FastPay
unwrap (balance 150, trustline 9).

| id | case | expected | merge-base | head | main |
|---|---|---|---|---|---|
| CTRL1 | `tx` still resolves to a replica | replica | PASS | PASS | PASS |
| CTRL2 | `owned_objects` resolves to a validator | validator | PASS | PASS | PASS |
| E01 | `account`: resolveRpcTarget | validator | FAIL (replica) | PASS | PASS |
| E02 | `account`: direct forward returns the post-unwrap balance | 150 | FAIL (100) | PASS | PASS |
| E03 | `account` with a replica passed as preferredEndpoint (target resolved before an upgrade) | validator | FAIL (replica) | PASS | PASS |
| E04 | `account` majority read: 3 validators agree, no read_replica flag | 150, 3/3 | FAIL (100, 1/1 replica) | PASS | PASS |
| E05 | wallet_subscribe snapshot (address + owner key): account + owned from validators, 0 replica requests | 150, 0 | FAIL (100, 1 replica request) | PASS | PASS |
| E06 | [residual] wallet_subscribe `include_assets`: assets from a replica | replica (5) | PASS | PASS | PASS |
| E07 | [residual] `account_lines` resolves to a replica | replica | PASS | PASS | PASS |
| E08a-d | method casing / whitespace `Account`, `ACCOUNT`, `account_LINES`, ` account` | validator | PASS | PASS | PASS |
| E09 | unknown method `account_balance_v9`: validator, 0 replica requests | validator, 0 | PASS | PASS | PASS |
| E10 | moved-method failover: `account` with validator 0 refusing connections | other validator, 150, 0 replica | PASS | PASS | PASS |
| E11 | majority read `account`, 3 validators, 1 down | ok, 150, 2/3 | FAIL (100, replica) | PASS | PASS |
| E12 | majority read `account`, 2 validators, 1 down | ok, 150, 1/2 | FAIL (100, replica) | PASS | PASS |
| E13 | account + owned_objects direct and majority reads add 0 replica requests | 0 | FAIL (2) | PASS | PASS |

Merge-base: fails exactly `E01 E02 E03 E04 E05 E11 E12 E13` (exit 8, log 01 L356-L358). Head and main: 18/18 (log 01
L379-L381, L401-L403). E06 and E07 record where a read goes today. They are not a verdict that a real replica serves
stale trustlines; see below. E12 records existing `readFleetRpcMajority` behaviour that `account` now inherits: the
"majority" is the largest group of successful answers, so with 2 validators and 1 down a single answer is returned as
`ok` with `consensus_count 1`.

## Residuals: remaining replica methods (code-read, not exercised on a node)

FastPay effects change native accounts, owned objects and, for issued assets, the recipient trustline
(`fastpay_recovery_node.rs:3707`). Issued-asset unwraps exist only on `new-devnet-accounts` builds that have
everyday-key owners (`owned_transfer.rs:1084`); default builds refuse them with `UnsupportedAsset`.

| method(s) | reads | FastPay-mutable on a replica? |
|---|---|---|
| `account_assets` | `read_fastpay_ledger` (`lifecycle_queries.rs:4949` on head) | **yes on `new-devnet-accounts` builds** (issued unwrap credits the trustline). Used by `wallet_subscribe` with `include_assets` (`rpc-routing.js:2382`) |
| `account_lines` | `store.read_ledger()` | only with non-transactional storage, where a FastPay apply writes the stored ledger directly (`fastpay_recovery_node.rs:3587`) and the FastPay view is the stored ledger (`:1566`); same build condition |
| `account_escrows`, `account_nfts`, `account_offers`, `account_bridge_holds`, `asset_info`, `book_offers`, `offer_info`, `nav_reserve_proof_status`, `navcoin_bridge_*`, `vault_bridge_*` | `store.read_ledger()` | no FastPay effect touches these objects (read of the apply paths above) |
| `account_tx`, `tx`, `receipts`, `blocks`, `ledger`, `fee`, `validators`, `bridge_status` | block/finality stores | block-derived; height-gated replicas are fine |

Suggested follow-up, outside this PR's scope: give `account_assets` (and `account_lines` where storage is
non-transactional) the same treatment as `account` on builds that allow issued FastPay unwraps, or document why the lag is
acceptable there.

## Deviations and untested areas

- The PR is open, but its content is already on main via #713 (above). No substitution was needed: the PR head was
  reviewed as asked, and main as well.
- Full suite: one process per file through `tests/suite.sh` instead of `node run_tests.js`, so that one failure cannot
  hide the rest. Python 3 was added to the image for `test_gate8.js`. Without it, that file fails with `spawnSync python3
  ENOENT` (seen in a dry run before recording).
- `logs/01-review-run.log` is the second recording. The first one also passed 46/46, but it printed one upstream
  merge date with the committer's UTC offset, and this repo's publish scanner blocks UTC offsets. The runner now prints
  dates in UTC; apart from timestamps and durations, the two logs differ only in that one line (L22).
- Fresh clone: the first attempt (2026-12-13T23:51Z) stopped while cloning postfiatl1v2 (`fetch-pack: unexpected
  disconnect ... early EOF`), before any test ran. The unchanged script was re-run, and `logs/02-fresh-clone.log` is that
  second attempt (`FRESH CLONE bedb5557... failures=0`). The last line `exit=0` was appended by the caller.
- All routing behaviour was exercised against mock RPC servers. No real replica, validator or FastPay certificate was used,
  and the residual table is a code reading.
- Not tested: the browser wallet, WebSocket transport framing of `wallet_subscribe` (only the snapshot function it calls
  was tested), and the server-side push path `notifyWalletSubscribersForOwnedApply`.

## Reproduce

```
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
reviews/pr693-fastpay-account-routing/review-run.sh l1v2 "$HOME/.cache/pr693-scratch"   # needs docker; ~6 min
reviews/pr693-fastpay-account-routing/fresh-clone.sh <pft-ledger-stats commit>          # anonymous end-to-end re-check
```
