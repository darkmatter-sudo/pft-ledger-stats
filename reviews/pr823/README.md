# PR #823 review: transfer fee quotes while a committed root control is pending

Independent Linux review of [postfiatorg/postfiatl1v2 PR #823](https://github.com/postfiatorg/postfiatl1v2/pull/823)
by @bradsbots, "Keep transfer fee quotes working while a committed root control is pending" (fixes #822).
Prepared by an AI coding agent operated by darkmatter-sudo.

| pin | SHA |
|---|---|
| PR head | `ca1c408cf79106b59f341ed19a4559a50445955a` |
| PR base = merge base with main | `3fe5f55011e4af5ad185bbe72455d6824f6982ce` |
| postfiatl1v2 main (card pin) | `9636b309e1fab4521185a3aabf412557e8fbe246` |

Scope: crate `postfiat-node`, lib tests only, offline. No live network, no devnet or six-validator replay, no
live validator, node or key is touched (live containers are only read with `docker inspect`), and the scratch
probe and mutants are never pushed upstream.

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner (steps 1-9 below); every cargo command in a throwaway `rust:1.95.0-bookworm` container (`--memory 4500m`, `--network none --offline` after the dependency fetch) |
| `mutants.py` | the eight named `lifecycle_queries.rs` mutants M1-M8 with an exactly-once match check |
| `probe.rs` | scratch-only probe tests appended to the PR's test module in private trees (retention of `root_sequence()+1`, quote fixtures) |
| `fresh-clone.sh` | anonymous clone of this repo at a pinned commit, `sha256sum -c`, re-run of steps 1, 3, 5 with empty caches, raw-URL and review read-back |
| `SHA256SUMS` | sha256 of every other file in this folder |
| `logs/` | published logs (UTC; container paths only) |

## Runner steps

1. pins, merge base, four-file PR diff and hashes, mutant match check, `cargo fetch --locked`
2. lib test binaries for base and head; `feat` = debug + `--features new-devnet-accounts`, `dbg` = default features, debug
3. the seven new tests at head, then on the red tree = base + the PR's new test file + its two-line `lib_tests.rs`
   registration (no production change); every result and panic message printed, the two guard tests reported separately
4. eight named `lifecycle_queries.rs` mutants on head (+ the probe), each against the seven tests; killing tests printed
5. scratch probes: a live root payment at `root_sequence()+1` is kept in the retry; base vs head quotes byte-identical
   for fixtures with no committed entry listed
6. full `postfiat-node --lib` suites, base vs head, failure sets (and tests without a result) compared
7. trial merge of head onto main (local only, never pushed), the seven tests there
8. `cargo fmt --all -- --check` (head) and `cargo clippy -p postfiat-node --features new-devnet-accounts --all-targets -- -D warnings`
   at head and base, findings by file:line
9. live node containers unchanged

## Logs

| log | run | code | what |
|---|---|---|---|
| [`logs/01-review-run.log`](logs/01-review-run.log) | recorded run 03, validator host, 2026-12-20T20:12Z-2026-12-21T08:58Z | code freeze 3 `0488cfa9180ca5c3747d8e96b2365f721151ecb7` (`review-run.sh` sha256 `7a15e9d4...` at L6) | steps 1-9, `dbg` suites; `RESULT fails=0` at L553, but its step-8 clippy lines are superseded (see deviations) |
| [`logs/02-clippy-rerun.log`](logs/02-clippy-rerun.log) | recorded run 06, validator host | code freeze 5 `f801f178e8689c21e068643f4eed9bd153187f24` (sha256 `897c64b6...` at L6) | steps 1 and 8: fmt and clippy run to completion at head and base |
| [`logs/03-relay-feat-partial.log`](logs/03-relay-feat-partial.log) | run 05, second host, stopped early | code freeze 4 `9709bac4da27e3c85c2fb04bbd8f506a995296ad` (sha256 `831866b5...` at L9) | supplementary `feat` full suite, stopped by the operator after base chunks 000-006 |

Between freeze 3 and this folder's `review-run.sh`, only two things changed: 9709bac (a step-6 test with no result
is graded as a base-vs-head set; run 03 had `no_result=0` in both trees, 01:L477 and 01:L511, so it is unaffected) and
f801f17 (the step-8 clippy fix). `mutants.py` and `probe.rs` are byte-identical in all three runs (L7-8 of logs 01
and 02, L10-11 of log 03).

## Claim table

`01:Lnn` = line nn of `logs/01-review-run.log`, `02:` and `03:` likewise.

| card clause | result | log:line |
|---|---|---|
| head ca1c408c, base 3fe5f550, main 9636b309; merge base = base | all three commits present in both trees; merge base = pinned base | 01:L9-18 |
| four-file diff | `lib_tests.rs` +2, `lifecycle_queries.rs` +21 -1, new test file +326, tracker doc +2 | 01:L20-24 |
| base and head lib test binaries, capped containers | `MEM=4500m`; base and head dbg binaries built; `new-devnet-accounts` builds of the red and merge trees for the seven tests | 01:L5, L66-69, L88-89, L528-529 |
| seven new tests at head | 7/7 pass | 01:L72-80 |
| red tree = base + test file + registration only | status: `lib_tests.rs` modified (+2), test file added; `lifecycle_queries.rs` identical to base | 01:L81-89 |
| every red result and failure message | 7/7 FAILED, each with its panic line (`mempool dry-run blocked by stale pending ...`) | 01:L90-113 |
| the two guard tests at base | both FAIL at base: the stale-pending block fires before the guard's own root-sequence / epoch error | 01:L104-109, L115-116 |
| all seven fail at base? | yes, 7 of 7 | 01:L114, L117-121 |
| >= 5 named, line-numbered `lifecycle_queries.rs` mutants | M1-M8, each with its head line number and description | 01:L124-131 |
| M1 L3175 `bad_key_epoch` removed from the retry codes | KILLED by 6 tests (all but the prepaid key replacement test) | 01:L132-169 |
| M2 L3175 `fee_too_low` removed | KILLED by `a_committed_prepaid_key_replacement_still_listed_does_not_block_quotes` | 01:L183, L190 |
| M3 L3204 `<=` -> `<` | KILLED by all 7 | 01:L197-231 |
| M4 L3204 `root_sequence()+1` also dropped | KILLED by `a_root_control_for_another_epoch_behind_a_committed_appointment_still_fails` (+ the retention probe) | 01:L244, L249, L257 |
| M5 L3206 key edits also decremented | KILLED by 3 tests (appointing account, appointment+payment beside a live payment, prepaid key replacement) | 01:L266, L270, L278, L291 |
| M6 L3206 decrement not limited to the quoted sender | KILLED by `a_committed_root_payment_still_listed_is_not_counted_for_its_sender` | 01:L301, L312 |
| M7 L3198-3200 non-root asset transactions dropped too | SURVIVED, as predicted and disclosed: no PR test lists a non-root-authority asset transaction. Proposed gap test: a committed appointment plus a live everyday-key asset transaction must still be priced in the retry | 01:L130, L319-329 |
| M8 L3198 every asset transaction kept (root controls never skipped) | KILLED by all 7 | 01:L131, L370 |
| mutant summary | 8 mutants; 7/7 predicted kills killed; 1/1 disclosed survivor survived | 01:L372-374 |
| scratch check: `root_sequence()+1` retained | at head, a live root payment at listed_seq=2 (root_sequence=1) is counted (own_pending=1) and executed in the quote ledger (other balance 1000000 -> 1005000) | 01:L376-382 |
| scratch check: byte-identical base/head quotes, no committed entry listed | 2 fixtures x 2 senders: sha256 equal pairwise base vs head; fixtures unchanged by both runs | 01:L383-444 |
| full lib failure sets, default features | base 1244 listed / 1178 passed / 1 failed / 65 ignored / 0 without a result; head identical; the one failure (`block_ledger_work::block_work_is_constant_as_the_ledger_grows`) is the same in both: pre-existing | base 01:L477-478, head 01:L511-512, compare 01:L516-518 |
| full lib failure sets, `new-devnet-accounts` | partial only (deviation 1): base chunks 000-006 (350 tests) ran, head did not | 03:L68-86 |
| trial merge onto main, seven tests | merges cleanly (parents = main, head; PR files = head blobs); merge tree builds; 7/7 pass | 01:L520-538 |
| `cargo fmt --check` | rc 0, 0 `Diff in` lines | 02:L66-67 |
| clippy, pre-existing warnings by file:line | ran to completion in both trees; 1 finding, identical at base and head, pre-existing and outside the PR's files: `crates/node/src/transport_session.rs:317:17` `explicit_auto_deref` (bin targets); 0 findings in the PR's Rust files | head 02:L68-72, base 02:L73-77, compare 02:L78-79 |
| no live validator, network or keys touched | live container list identical before/after in every run; builds/tests `--network none --offline` | 01:L3-4, L549-551; 02:L3-4, L82-84; 03:L2-7 (before; stopped before step 9) |
| fresh public-clone red/green, hashes, fails=0 | `logs/04-fresh-clone.log`, committed after this commit with only that file added | 04 |
| deviations | three, listed below: `new-devnet-accounts` full-suite comparison partial; run 03 clippy superseded by log 02; debug profile without debuginfo | 01:L543-546, 02:L68-79, 03:L80-86 |

## Deviations

1. **`new-devnet-accounts` full-suite comparison not completed.** Run 05 (second host) was stopped by the operator
   after base chunks 000-006 passed (19 CHECK ok, 0 FAIL); the head side never ran. The operator capped this review's
   test time; run 05 is published only as a supplementary partial log. The default-features comparison is complete,
   and every `new-devnet-accounts` test this PR adds ran at head, red and merge.
2. **Run 03's step-8 clippy lines are superseded.** Both clippy processes were SIGKILLed at the 4.5 GB cap
   (2 build jobs), and the freeze-3 runner graded that as "identical, 0 file:line findings" (01:L543-546). Fixed in
   f801f17: `-j 1 --keep-going` and a per-tree completion check that fails when a compiler is killed or a nonzero exit has
   no file:line finding. Red: run 03's two clippy logs fail it; green: completed logs pass. Log 02 is the clippy result.
3. **Debug profile, no debuginfo.** Every build sets `CARGO_PROFILE_DEV_DEBUG=0`: with debuginfo the lib test crate was
   OOM-killed at the 4.5 GB cap on this 8 GB host. This changes no code, feature or test.
