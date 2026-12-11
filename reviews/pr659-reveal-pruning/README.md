# PR #659 review: recovery-reveal pruning vs issue #376

Recorded Linux verification of [postfiatorg/postfiatl1v2 PR #659](https://github.com/postfiatorg/postfiatl1v2/pull/659)
(squash merge `134378772d7c3fbeac00d19799a1099af4ea8ce6`, only parent `a7927494730d42e81c1fbded3461f0d4f2268e9b`)
against open [issue #376](https://github.com/postfiatorg/postfiatl1v2/issues/376) ("FastPay recovery reveals are never
pruned: a full reveal table blocks every later reveal"), prepared by an AI coding agent operated by darkmatter-sudo.

Everything ran in throwaway `rust:1.95.0-bookworm` containers (`--memory 4g`, one cargo job, `l1v2-cargo.sh`) on an
anonymous clone of postfiatl1v2, limited to `postfiat-execution` and `postfiat-types`. No live node, key or config was
touched: the node containers were only read with `docker inspect` before and after (log 02 L13-14, L308-311).

**Result: all 47 checks pass (`REVIEW RUN fails=0`, log 02 L313). #659 appears to resolve #376.**

## Files

| file | what |
|---|---|
| `review-run.sh` | the recorded runner (steps 0-4 below); prints to stdout, the caller tees it |
| `l1v2-cargo.sh` | cargo in a throwaway rust container (memory cap, `L1V2_JOBS=1`) |
| `mutate.py` | applies mutation M1 or M2 to `prune_finalized_fastpay_records` exactly once and prints the diff |
| `tests/pr659_setup.rs` | shared helpers: a full table (4,096 reveals of distinct locks on one input), decide every lock |
| `tests/pr659_attack_parent.rs` | RED side of the #376 attack, built at the parent |
| `tests/pr659_review_tests.rs` | GREEN side of the attack + 4 named safety tests, built at the merge |
| `fresh-clone.sh` | anonymous re-check: clone this repo at a pinned commit, `sha256sum -c`, re-run the attack test both sides, raw URLs |
| `logs/02-review-run.log` | recorded run 02 (2026-12-11T07:10:20Z - 07:46:32Z) |
| `SHA256SUMS` | sha256 of every other file in this folder |

The tests are not part of the PR; the runner copies them into `crates/execution/src/` of a worktree and adds one
`include!` line to `fastpay_recovery_v2_tests.rs` (`mod recovery_v2`), shown as a `git diff` in the log (L134-149).

## Results (log = `logs/02-review-run.log`)

| card step | result | log lines |
|---|---|---|
| 1 commits | merge has exactly one parent = `a7927494`, merge is an ancestor of `origin/main` | L18-22 |
| 1 toolchain | `rust-toolchain.toml` channel 1.95.0 at both commits; `rustc 1.95.0 (59807616e 2026-04-14)` at both | L37, L45, L47-49 |
| 1 per-suite counts | table below; every suite `failed=0` | L123-131 |
| 2 attack, RED (parent) | 4,096 reveals + 4,096 decided fences; a new valid reveal is `ResourceLimitExceeded` before and after deciding every lock | L169-173 |
| 2 attack, GREEN (merge) | same refusal before activation; at the activation block the decided locks are pruned (reveals 0, fences 0) and the new reveal is accepted | L176-180 |
| 3 safety tests | baseline (unmutated merge + tests): `recovery_v2::` 18 passed 0 failed, each named test `ok` | L184-191 |
| 3 M1 revert #659's reveal pruning | exact diff L209-226; 12 passed / 6 failed = the expected set | L230-252, L299-300 |
| 3 M2 control: prune every reveal | undecided/unfenced retention test fails, decided-lock test still passes | L270-302 |
| 4 format, live guard | `rustfmt --check` of the 3 test files exit 0; node containers unchanged | L305-311 |

Per-suite counts (`cargo test`, one job; `--lib` filter for postfiat-execution, filter `fastpay` for postfiat-types):

| suite (filter) | parent a7927494 passed/failed/ignored | merge 13437877 passed/failed/ignored |
|---|---|---|
| owned_transfer (`owned_transfer`) | 47/0/0 | 51/0/0 |
| fastpay_pruning (`recovery_v2::fastpay_pruning::`) | 0/0/0 (file added by #659, L50) | 4/0/0 |
| fastpay_recovery_v2 (`recovery_v2::`, includes fastpay_pruning) | 9/0/0 | 13/0/0 |
| postfiat-types fastpay (`fastpay`) | 27/0/0 | 27/0/0 |

### Named safety tests (`tests/pr659_review_tests.rs`)

| test | asserts | fails under |
|---|---|---|
| `pr659_attack_full_reveal_table_recovers_after_activation` (L14) | refused pre-activation (L18-28); empty tables and accepted reveal after activation (L31-37) | M1 (L32) |
| `pr659_safety_undecided_unfenced_reveal_is_retained` (L54) | a reveal with no fence on an unspent input survives two prune passes, the decided ones are removed (L82-90) | M1 (L83: decided reveals stay), M2 (L83: the undecided reveal is dropped) |
| `pr659_safety_decided_lock_reveal_is_pruned` (L97) | fences in the current block's effects are kept, then a later pass removes reveals and fences (L102-115) | M1 (L113) |
| `pr659_safety_reveal_on_spent_input_is_pruned` (L122) | an undecided reveal whose input was consumed by another lock's fence is pruned (L126-144) | M1 (L144) |
| `pr659_safety_pre_activation_replay_is_byte_identical` (L151) | with activation unset or in the future, prune hooks leave the serialized ledger and its replay byte-identical | none (passes under M1, L300: pruning is gated) |

The upstream tests that M1 also breaks are `fastpay_pruning::both_full_tables_release_capacity_for_successive_recoveries`
and `fastpay_pruning::governed_activation_preserves_legacy_bytes_until_the_scheduled_block` (L230-231, panics L238-239).

## Notes

- The full tables are built with real `run()` calls for the first lock and its decision, then filled to 4,096 rows by
  cloning that row with distinct lock ids and inputs (`tests/pr659_setup.rs` L25-60), as the upstream
  `duplicate_reveal_at_full_table` test does (capacity counts rows). The
  retention test constructs its undecided reveal by removing that lock's fence and restoring its input (L58-77).
- Unpublished: dev run 01 (its `fastpay_recovery_v2` filter matched 0 tests because the module path is
  `recovery_v2::`) and dry run 1 (same scripts, `REVIEW RUN fails=0`; one host-info line removed before the freeze).

## Reproduce

```
git clone https://github.com/darkmatter-sudo/pft-ledger-stats.git && cd pft-ledger-stats/reviews/pr659-reveal-pruning
sha256sum -c SHA256SUMS
bash review-run.sh 2>&1 | tee review-run.log        # ~40 min on 2 CPUs; needs docker and rust:1.95.0-bookworm
bash fresh-clone.sh <commit-sha> 2>&1 | tee fresh-clone.log
```

`review-run.sh` also inspects the operator's own node containers (`postfiatd` and, over `ssh relay`, `postfiatd-sentry`)
as a no-touch guard; on another host, drop the two `live` calls.
