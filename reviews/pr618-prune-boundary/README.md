# PR #618 review: history-prune-plan refuses a no-op boundary

Recorded Linux review of [postfiatorg/postfiatl1v2 PR #618](https://github.com/postfiatorg/postfiatl1v2/pull/618)
(head `95585e65a7ac66bee97a1cdccc902396844e668a`, base `1a5246652895e5fc838dfa73c8b6d4f20e21aa8e`, fixes #612),
prepared by an AI coding agent operated by darkmatter-sudo. Everything ran in throwaway `rust:1.95.0-bookworm`
containers (`--network none` for tests and CLI runs) on fresh devnet data dirs with test keys; the live node
containers were only read with `docker inspect` before and after (log 04 L21-23, L1094-1099; log 05 L3-5, L37-40).

## Deviations and limits (read first)

- **redb byte diffs are not empty for any call, including a plain `status`.** redb 4.2.0 rewrites its allocator
  state on every database close, so the `.redb` file bytes change whenever a command opens the store. Refused calls
  on redb are graded `redb-close-only`: every non-redb file byte-identical, `.redb` size unchanged, logical store
  digest (`logical.py`: status commitments + history-status) identical. The R0 control shows a plain `status` does
  the same (log 04 L775-776). File backend: every refused call has an empty byte diff.
- **One lib test has no result on this 4 GB box.**
  `asset_orchard_sound_circuits_cutover_tests::builders_batch_wrappers_and_real_proof_differential_switch_at_cutover_height`
  is OOM-killed at 4 GB alone in a fresh process at head (6151 s, peak 3.988 GiB) and on the red tree (5328 s,
  peak 3.518 GiB) (log 05 L26-32). It is not touched by the PR. This is why log 03 L407/L497 and log 04 L169/L363
  record CHECK FAIL (coverage gates); every other gate passes.
- **Recorded runs 01-02 are not published**: the harness OOM-killed 2 cargo jobs and a one-process lib suite; fixed in
  `6bac0b3` and `df7ebae` (1 cargo job, fresh-process chunks). Run 03's isolated re-runs ran test executables
  without the source tree, so fixture-reading tests failed; run 03 was stopped at that loop (log 03 ends at L536 without
  an end line) and run 04 (`recheck-run.sh`) re-ran every run 03 head failure with the tree mounted.
- The PR head moved to `8002d76f977dd02626bc68b4ba0c6cc8d26c0828` (author merged main) during the review. Log 06:
  the history.rs and test-file deltas are identical (L15, L19), range-diff `1: 95585e65a = 1: 95585e65a` (L22), and
  both the #615 and #618 tests are present at the new head (L26-27). The evidence stays pinned to `95585e6`.

## Results

| card step | result | where |
|---|---|---|
| 1 toolchain | rustc 1.95.0 (59807616e 2026-04-14) from rust-toolchain.toml, identical at base and head | log 03 L61-72 |
| 1 sealed binaries | head `postfiat-node` b6a1d979..., base 8613ef06... (dev build); the scenario binaries (relinked by the later `cargo test` builds in the same target dir) head 5346aa57..., base 8e7524a2... | log 03 L96, L119; log 04 L28-29 |
| 1 RED/GREEN | red tree = base + only the PR test file (93/0); head 1 passed; red 0 passed 1 failed at the first plan (`height 0 removes no block`) | log 03 L126-128, L178-192 |
| 1 fmt / clippy | `cargo fmt --all -- --check` exit 0; `clippy --workspace --all-targets -D warnings` exit 0 at head | log 03 L236-237, L272 |
| 1 postfiat-node tests | head totals passed=1410 failed=81 ignored=94 in run 03 (most failures = fixture paths, see above); recheck with tree: 100 -> ok 82, FAILED 17, no result 1; 11 of the 17 also fail at base; the 6 that passed at base were re-run 3x alone at head and base: none is 0/3 at head and 3/3 at base (flaky consensus/transport tests in src/main.rs; the PR touches history.rs only) | log 03 L409; log 04 L150-169, L246-359; results/run04/regression-check.tsv |
| 1 lib coverage | 1084 listed: ok 1025, FAILED 1 (also FAILED at base), ignored 57, no result 1 (the OOM test above) | log 04 L361-363; results/run04/recheck-base.tsv |
| 2 real CLI, file + redb | 7 transfer blocks per data dir; cases C1-C6 x {plan, prune} x {base, head} x {file, redb} | log 04 L364-911; results/run04/results.md |
| 3 refusal diffs | file: every refused call `diff empty`; redb: `redb-close-only`; R0 controls | log 04 L656-657, L775-776; results/run04/manifests/ |
| 3 same-tip restart | `rpc-serve` after the refusals serves status + ledger at the pre-refusal tip (height 7) on all 4 data dirs | log 04 L744-748 (head/file), L905-909 (head/redb) |
| 4 merge both orders | #615 `3c49574e` and #618 onto main `0dd4f06f`: 1 conflict (test file, 3 markers) each order, resolved keeping all 3 tests, trees identical outside the test file, 3 passed 0 failed each order | log 04 L1000-1093 |
| 5 fresh clone | `fresh-clone.sh` from an anonymous clone: SHA256SUMS, PR test at head, raw URLs | logs/07-fresh-clone.log (next commit) |

Scenario summary (head vs base, both backends agree; full table in `results/run04/results.md`):

| case | base plan | head plan | head prune |
|---|---|---|---|
| C1 boundary 0, never pruned | allowed true, eligible 0 | allowed false, `prune height 0 removes no block` | exit 1 |
| C2 above retention (7 > 6) | allowed false | allowed false | exit 1 |
| C3 valid positive (2) | allowed true, eligible 2 | allowed true, eligible 2 | exit 0 (real prune) |
| C4 equal to checkpoint (2) | allowed true, eligible 0 | allowed false | exit 1 |
| C5 below checkpoint (1) | allowed true, eligible 0 | allowed false | exit 1 |
| C6 checkpoint + 1 (3) | allowed true, eligible 1 | allowed true, eligible 1 | (plan only) |

## Findings

1. The fix works through the real binary on both backends: head refuses C1/C4/C5 in the plan with a specific reason
   and the plan matches what `history-prune` does; base reports `prune_allowed: true` for them (the #612 bug).
2. Operator gate: `history-prune-plan` exits 0 when `prune_allowed` is false (log 04 L661-667: `# exit=0` then
   `prune_allowed: false`), so a script gating on the shell exit code would go on to prune. `history-prune` itself
   exits 1 and changes nothing (L669-672), so no data is at risk. Suggested follow-up: a non-zero exit (or a
   `--require-allowed` flag) for refused plans, or document `jq -e .prune_allowed`.
3. redb close rewrite (above) is not caused by the PR (present at base and for a plain `status`).

## Files

| file | role |
|---|---|
| review-run.sh | recorded runner for run 03 (sections 1-5) |
| recheck-run.sh | recorded runner for run 04: run 03 failures with the tree mounted, base comparison, CLI scenarios, merges |
| supp-run.sh | recorded runner for run 05: the no-result test alone at head and red tree, 4 GB |
| head-moved.sh | recorded commands for log 06 (PR head moved) |
| l1v2-cargo.sh | cargo in a throwaway rust:1.95.0-bookworm container |
| scenario.sh | real CLI, file + redb x base + head, cases C1-C6, R0 control, rpc-serve restart |
| manifest.py / logical.py | sha256 data-dir manifests / logical store digest |
| rpcq.py | post-refusal rpc-serve status + ledger query |
| tables.py | result tables from scenario rows |
| resolve_tests.py | resolves the #615/#618 conflict in the test file keeping all 3 tests |
| fresh-clone.sh | anonymous clone, `sha256sum -c`, PR test at head, raw URL check |
| logs/03..06 | recorded logs (home path shown as `~`) |
| results/run03, run04, run05 | chunk lists, recheck/base tables, scenario rows, results.md, before/after manifests |
| SHA256SUMS | sha256 of every other file in this folder |

## Reproduce

```
bash reviews/pr618-prune-boundary/fresh-clone.sh <commit-sha> | tee 07-fresh-clone.log
```
