# PR #796 review: proxy proposer height from a quorum of validators

Independent Linux review of [postfiatorg/postfiatl1v2 PR #796](https://github.com/postfiatorg/postfiatl1v2/pull/796)
by DRavlic, "Take the proxy's chain height from a quorum of validators". Prepared by an AI coding agent operated by
darkmatter-sudo. Scope: the wallet proxy now keeps the last tip height reported by each fleet validator and picks the
next proposer from the highest height a BFT quorum of the fleet reached within `PROPOSER_TIP_TTL_MS` (15 s), where one
fresh report may lead that height by at most 1 block. The scope is the `wallet-proxy` suite under Node 20, review-only
edge tests and mutants of `wallet-proxy/rpc-routing.js`. Out of scope: a live testnet and payment latency.

| pin | commit |
|---|---|
| PR head (card) | `6f29f8f4debdabd1070aea0444a3ff56d9a6658e` (unchanged during the run, `logs/01-review-run.log` L9) |
| merge base | `f588f93ad0083a71f5216204fa72af8e2b058bc7` (L4, checked L7-8) |
| main for the trial merge | `3fe5f55011e4af5ad185bbe72455d6824f6982ce` (unchanged during the run, L10) |
| image | `node:20.20.2-bookworm` `node@sha256:8f693eaa7e0a8e71560c9a82b55fd54c2ae920a2ba5d2cde28bac7d1c01c9ba5`: node v20.20.2, npm 10.8.2 (L21-22) |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner. Steps: 1 pins/diff/versions; 2 trees (`git worktree`: base, head, trial merge onto main, red = base + the PR's new test), one `npm ci --ignore-scripts` (the only networked step); 3 every `wallet-proxy/test_*.js` on its own, then `node wallet-proxy/run_tests.js`, at base, head and trial merge; 4 every file with a first-try failure on any tree, run alone 5 times on base, head and merged, and classified; 5 red/green; 6 edge cases at head and base; 7 mutants; 8 revert. Tests run in `--network none --memory 1536m --memory-swap 1536m --cpus 2 --pids-limit 512` containers. It ends with `RESULT fails=N` (N = failed `CHECK` lines, not failing tests) |
| `tests/review_pr796_edge.js` | 14 review-only cases, e01-e14 (copied into `wallet-proxy/` for step 6 and removed in step 8) |
| `mutants.py` | 11 mutants (L12-79), each an exact head text that must occur once |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, then `sha256sum -c`, the cloned runner end to end, and every folder file as a pinned raw URL (HTTP 200, identical) |
| `logs/01-review-run.log` | **recorded run 01**, from a `git archive` of `7b0575f60bf7747cd8d6270e76935a1a5333e248` (L1; the runner, edge tests and mutants are unchanged since), `RESULT fails=0` (L562), 73 `CHECK ok`, 0 `CHECK FAIL` |
| `SHA256SUMS` | every other file of this folder |

Run: `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (run 01 took 16:21-16:54Z on 2026-12-18).

## Card clause → evidence (`logs/01-review-run.log`)

| card clause | evidence |
|---|---|
| pins: head, merge base, main | L4-6 pins; L7-8 merge base of head and main; L9 PR head unchanged; L10 main unchanged; L11-14 PR commits (UTC); L15-20 4 files +207/-64, `CHECK` L20 |
| Linux node:20 Docker | L21-24 image digest, node/npm versions, container limits |
| full suite at base / head / trial merge, every file separately, counts | per file: base **73/73** L119, head **74/74** L212, trial merge **75/75** L296 (merged tree L31-32, local only); `node run_tests.js`: base L125-137 (73/73 on try 3, see Timing), head L218-220 (74/74, try 1), merged L302-304 (75/75, try 1) |
| 127.0.0.2 results | L24 bind check in the container; 4 files that bind 127.0.0.2 pass at base L121-124, head L214-217, merged L298-301 |
| single-tree failures rerun 5 times on both trees, classified | L306-322: the only first-try failures were two base `run_tests.js` stops; each file run alone 5× on base, head and merged: `test_fastpay_certificate_finality.js` 0/5, 0/5, 0/5 (L312-316); `test_fastpay_instant_push.js` 0/5, 0/5, 1/5 (L317-322); neither file is changed by the PR |
| red on base with the failing assertion, green on head | red rc 1, 1 PASS then `actual: 'v2'`, `expected: 'v0'` (L325-331); head rc 0, 6 PASS (L332-339); merged rc 0, 6 PASS (L340-347) |
| ≥ 8 edge tests: fleet sizes 1 and 3, duplicate endpoints, replica/fleet overlap, backward clock, exact TTL, height regression, lead 1 vs 2 | 14 cases, expected/actual per case, head L351-366 (exit=1, only e05 fails = finding F1), base L370-385 (exit=1, 6 fail); table below |
| scratch-file reversion recorded | step 8 L550-560: before (edge file in head/base, PR test in red), after 0 status / 0 diff lines per tree at their commits |
| ≥ 6 line-numbered mutants on changed `rpc-routing.js` lines, killing tests, survivors | 11 mutants L389-548, 10 killed, 1 equivalent survivor (M05); table below. Every mutated line is an added line of the PR diff |
| RESULT | L562 `RESULT fails=0` |

## Findings

1. **F1: a duplicated `host:port` in `RPC_FLEET` counts twice toward the quorum** (e05, head L355). `quorumObservedTipHeight()`
   (head `rpc-routing.js` L1626-1638) loops over fleet *entries* and looks each up by `endpointAddressKey()` (L1629-1631), while
   `recordObservedTipHeight()` stores one report per address key (L1613-1616). If two validator ids share one `host:port`,
   one report fills two slots. In e05 the fleet has 4 entries (`v0` and `v1` on the same server, quorum 3), only 2 distinct
   servers report, and the proxy still sets a preference (`actual=pref:v3`, expected no preference). `parseRpcFleet()`
   (head `server.js` L987-1005) accepts duplicate endpoints. It is a config mistake, not a normal setup, so the impact is low;
   suggested fix: count distinct address keys in `quorumObservedTipHeight()`, or refuse duplicate `host:port` in
   `parseRpcFleet()`/`create()` the way a replica/fleet overlap is already refused (e06).
2. **Red/green is exact** (L325-347): on base the PR's test fails on its second case (`v2` vs `v0`); head and the trial merge pass 6/6.
3. **No regressions on Linux:** per file head 74/74 and trial merge 75/75; `run_tests.js` passes on the first try at head and merged.
4. **Edge cases 13/14 at head** (table below): the quorum, TTL (exact 15000 ms fresh, 15001 ms stale), backward clock step,
   height regression, lead cap (1 block yes, 2 blocks no) and replica exclusion behave as the PR describes.
5. **Mutants: 10/11 killed.** The PR's two tests kill 7. M07 (equal height does not refresh the report time) is killed only by
   e14, M08 (exact-TTL bound) only by e09, M09 (backward clock guard) only by e08. M05 survives and is equivalent (below).

## Edge cases (`tests/review_pr796_edge.js`; fleets of 4 (quorum 3) unless stated)

| id | test line | case | expected | head (L) | base (L) |
|---|---|---|---|---|---|
| e01 | 64 | fleet of 1 (quorum 1): one report at 10 | `pref:v0` | PASS 351 | PASS 370 |
| e02 | 68 | fleet of 3 (quorum 3): 2 fresh reports | `rotate` | PASS 352 | FAIL 371 (`pref:v2`) |
| e03 | 72 | fleet of 3: 3 reports at 10 | `pref:v2` | PASS 353 | PASS 372 |
| e04 | 76 | fleet of 2 (quorum 2): 1 fresh report | `rotate` | PASS 354 | FAIL 373 (`pref:v1`) |
| e05 | 80 | duplicate endpoint: `v0`+`v1` share a server, 2 distinct servers report | `rotate` | **FAIL 355** (`pref:v3`, F1) | FAIL 374 |
| e06 | 84 | read replica that is also a fleet endpoint | `throw:overlaps` | PASS 356 | PASS 375 |
| e07 | 91 | read replica (not in fleet) reports 11, quorum at 10 | `pref:v3` | PASS 357 | FAIL 376 (`pref:v0`) |
| e08 | 95 | backward clock step of 5 s after 3 reports | `rotate/rotate` | PASS 358 | PASS 377 |
| e09 | 104 | report age exactly 15000 ms, then 15001 ms | `pref:v3/rotate` | PASS 359 | PASS 378 |
| e10 | 113 | height regression: `v0` reports 11 then 10 | `pref:v0/pref:v0/pref:v3` | PASS 360 | PASS 379 |
| e11 | 125 | lead of 1 block: quorum at 10, `v3` reports 11 | `pref:v0` | PASS 361 | PASS 380 |
| e12 | 129 | lead of 2 blocks: quorum at 10, `v3` reports 12 | `pref:v3` | PASS 362 | FAIL 381 (`pref:v1`) |
| e13 | 133 | spread heights 10/11/12/13 | `pref:v1` | PASS 363 | FAIL 382 (`pref:v2`) |
| e14 | 137 | quorum re-reports the same height 10 s later | `pref:v3` | PASS 364 | PASS 383 |

Base keeps a single latest tip, so the 6 base failures are the old behaviour the PR replaces (the runner asserts both lists
exactly, L368 and L387). `pref:<id>` = all 2×N `resolveRpcTarget` calls picked `<id>`; `rotate` = they covered every fleet validator.

## Mutants (`mutants.py`; head line numbers of `wallet-proxy/rpc-routing.js`)

PR tests = `test_proposer_quorum.js`, `test_proposer_routing.js`; edge = e01-e14 (e05 excluded, it fails unmutated).

| id | mutants.py | head line | change | killed by PR tests | killed by edge | log |
|---|---|---|---|---|---|---|
| M01 | L14 | 1488 | lead cap `1n` → `2n` | quorum | e12, e13 | L390-404 |
| M02 | L20 | 1488 | lead cap `1n` → `0n` | quorum, routing | e10, e11, e13 | L405-422 |
| M03 | L26 | 1636 | lead base `heights[quorum - 1]` → `heights[quorum]` | routing | e13 | L423-436 |
| M04 | L32 | 1634 | accept `quorum - 1` reports | quorum (`TypeError: Cannot mix BigInt`, a crash, not an assertion) | e02, e04 (same TypeError) | L437-450 |
| M05 | L38 | 1612 | drop the fleet-endpoint filter | none | none (**survives, equivalent**) | L451-461 |
| M06 | L44 | 1598 | never prune stale reports | quorum, routing | e08, e09, e10 | L462-479 |
| M07 | L50 | 1615 | `>=` → `>` (equal height does not refresh) | none | e14 | L480-491 |
| M08 | L56 | 1592 | TTL bound `<=` → `<` | none | e09 | L492-503 |
| M09 | L62 | 1592 | drop `ageMs >= 0` | none | e08 | L504-515 |
| M10 | L68 | 1637 | take the highest report, no lead cap | quorum | e12, e13 | L516-530 |
| M11 | L74 | 1635 | sort ascending | quorum, routing | e10, e11, e13 | L531-548 |

M05 is equivalent: without the filter, a replica's report is stored under the replica's address key, but
`quorumObservedTipHeight()` only reads keys of fleet entries (L1629-1631) and `create()` refuses a replica that is also a
fleet endpoint (e06), so a stored replica report can never be read. It only costs a map entry until it goes stale.

## Timing (base `run_tests.js`)

`node run_tests.js` stops at the first failing file. At base, try 1 stopped on `test_fastpay_certificate_finality.js`
(`critical path must return before any slow replication acknowledgement`, L125-128) and try 2 on
`test_fastpay_instant_push.js` (`drained socket must receive deferred snapshot updates`, L130-133); try 3 passed 73/73 (L135-136).
`official()` retries only when an attempt stops on a file the PR does not change, prints every attempt, and sends that file
through step 4. There both files passed 5/5 alone on base and head; `test_fastpay_instant_push.js` failed 1/5 on the trial
merge with the same message (L317-321). Both are wall-clock assertions on a host that also runs a validator (seen in the
PR #795 review on the same host, `../pr795-fastpay-outbox-single-writer/README.md` "Timing flakes"); the PR does not touch them.

## Deviations

- Mutants: 11 instead of the card's minimum of 6, one of them equivalent (M05, reason above); M04's kills are a `TypeError`
  crash, not an assertion.
- The edge-test exit code at head is 1, by design: e05 is finding F1, and the runner asserts the failing list exactly (L368).
- Base `run_tests.js` needed 3 tries (Timing above). Per-file counts at every tree had no failure.
