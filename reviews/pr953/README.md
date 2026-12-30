# PR #953 review: Cobalt V2 STEP 7B handover, cobalt.state (0x43), bridge keys, COB-21

Independent, reproducible Linux review of
[postfiatorg/postfiatl1v2 PR #953](https://github.com/postfiatorg/postfiatl1v2/pull/953)
("cobalt v2: STEP 7B — BLK-3/BLK-6/BLK-8 handover, cobalt.state (0x43), bridge keys, COB-21 & #949 follow-ups",
secondfmaster), +5125 -121 in 16 files, with emphasis on quorum signatures and strict decoding of untrusted
consensus input, checked against the specification in
[PR #951](https://github.com/postfiatorg/postfiatl1v2/pull/951).

Everything ran in throwaway, memory- and CPU-capped Docker containers with `--network none`. No live node, key,
wallet or RPC was touched. Upstream stays read-only: the only write to postfiatl1v2 is one COMMENT review on the PR.
Review-only tests (`edge/`) are not part of the PR and were never pushed upstream.

| Pin | Commit |
| --- | --- |
| PR head (reviewed, card pin) | `dd1c56d3c533b58a1e552f6aa68966290d2b8519` |
| merge base | `ab7ced27019d93d94cd0468161eee9ad4e2949d5` |
| main at start (docs-only drift from the merge base) | `0940a2a247c0974f5f42f239fa3ad9ecd13217b2` |
| spec PR #951 head | `e2be644b5f54728d54534e80ba51e5f27c6d9257` |
| newer head built by `newhead.sh` | `23b5a005bd6f22a1ae3ca25dd6fddac0d6fc37a7` (5506e458 review fix + merge of main) |
| final PR head, not built | `156a21108bc45d45e1ffb4f027ca27a2b6351cdf` (2026-12-30T18:23Z, "close PR #953 final 5 points") |
| squash merge on main (2026-12-30T19:43:59Z) | `acb8932a90c9736eb0ddf322a4538c7ee5c22747` (PR files identical to 156a2110) |

## Files

| File | What it does |
| --- | --- |
| `build.sh` | Pins, cgroup readback, the PR's `cargo fmt --all -- --check` and clippy `-D warnings`, then head and merge-base test binaries of the four claimed suites (`CARGO_BUILD_JOBS=1`). |
| `tests.sh` | The four claimed suites at head and merge base (cobalt lib `v2::`, network lib `cobalt_v2::`, node lib `cobalt_v2_runtime::`, node `--test cobalt_v2_blocks`); counts from `test result:` lines, new/removed test lists. |
| `vectors.py` | Independent stdlib implementation of the #951 spec encodings: spec vectors and both size-limit calculations. |
| `mutants.sh`, `mutate.py` | Five safety-check mutants applied to a copy of head and reverted, each run against the PR suite and the edge tests. |
| `edge/handover_edge.rs` | Six review-only edge tests (E1-E6) at head. |
| `newhead.sh`, `edge/handover_edge_newhead.rs` | Same six edge tests ported to head 23b5a005 (only the three API changes of 5506e458 followed). |
| `claims.tsv`, `claims.sh` | 56 PR-description claims mapped to head file:line. |
| `fresh-clone.sh` | Anonymous clone of this repo at a pinned commit: `sha256sum -c SHA256SUMS`, recorded counts and results, anonymous postfiatl1v2 clone (pins, 16-file diff, squash merge, mutated head lines, `claims.sh` re-run), `vectors.py` re-run, every file as a pinned raw URL, review state. |
| `logs/` | Recorded runs (see below). |
| `SHA256SUMS` | Checksums of every other file in this folder. |

## Clause-to-evidence table

| Card clause | Evidence |
| --- | --- |
| S1 pin head, base, main, #951 | `logs/01-pins.log` L2-7, `logs/18-pins-update.log` (newer heads) |
| S1 cgroup memory limit | build.sh L59, L112 / `11-build.log` L56-57 `memory.max=4718592000`; `12-tests.log` L22 |
| S1 cgroup swap limit | build.sh L59, L113 / `11-build.log` L56, L58 `memory.swap.max=0` |
| S1 cgroup CPU limit | build.sh L60, L114 / `11-build.log` L56, L59 `cpu.max=300000 100000` |
| S1 jobs limit | build.sh L62 `CARGO_BUILD_JOBS=1` / `11-build.log` L6 |
| S1 network | build.sh L59 `--network none` / `11-build.log` L6; `12-tests.log` L22, L26 (loopback only) |
| S1 fmt | build.sh L118-121 / `11-build.log` L62, L83 |
| S1 clippy | build.sh L123-124 / `11-build.log` L84, L87-91 (0 warnings) |
| S2 four suites at head and merge base, counts reconciled (PR claims 264/49/48/17) | `12-tests.log` L29-39, L49-59, L61-71, L73-83, RESULT L86 |
| S2 new tests | `12-tests.log` L40, L60, L72, L84 (8 new in cobalt-lib, 0 removed) |
| S2 four spec vectors (heartbeat batch id + archive payload hash, block id, Cobalt ID, precommit vote) | `13-vectors.log` L4-25 |
| S2 size limit 1 (amendment 2,863) | `13-vectors.log` L26 |
| S2 size limit 2 (CHECK 4,795 / 3,674,755) | `13-vectors.log` L27-28, RESULT L29 |
| S3 five mutants applied and reverted (M1-M5) | `14-mutants.log` L24-110 (per mutant: applied line, diff, build, run, revert, byte-identical check, e.g. M1 L26-41), workspace check L112-114, RESULT L116 |
| S3 killing test or surviving line per mutant | table below |
| S3 >= 3 review-only edge tests (6) | `edge/handover_edge.rs` L93, L109, L123, L144, L164, L212 / `14-mutants.log` L6-22 (E1-E3, E5, E6 PASS; E4 EDGE-FINDING L19-20); all 264 PR tests still pass with the module L15; newer head `15-newhead.log` L19-27 (all six PASS) |
| S4 every PR-description claim -> head file:line | `claims.tsv`, `17-claims.log` (55 ok, 1 unsupported) |
| S4 COMMENT review with AI disclosure | [pullrequestreview-6566125309](https://github.com/postfiatorg/postfiatl1v2/pull/953#pullrequestreview-6566125309) (COMMENTED on dd1c56d3) |
| S5 raw logs, results, tests, vector script | `logs/`, `edge/`, `vectors.py` |
| S5 SHA256SUMS | `SHA256SUMS` |
| S5 fresh anonymous-clone transcript | `logs/19-fresh-clone.log`, committed in the commit after the one it checks (a transcript cannot be inside the commit it verifies) |
| V disclose unsupported claims | C56 (Kimi/GLM DOUBLE-GO, no public artifact) |
| V disclose undefined spec input | block-id / mempool / archive tags: spec says "tag followed by header"; only `tag || 00 || body` reproduces the spec vector `d43f476e`; `finality.payload.v1` uses no separator (spec explicit) |
| V disclose surviving mutants | M1-M4 survive the PR's own suite (no PR test drives these paths to the boundary) and are each killed by one review-only edge test; M5 survives every test (`14-mutants.log` L106-108), see below |
| V disclose deviations | review pinned to dd1c56d3 per card; newer heads recorded, edge tests re-run at 23b5a005, the final head 156a2110 (merged as acb8932a) not built; COMMENT review posted after the merge (the PR merged 19:43Z while the recorded runs were in progress) |

## Mutants (S3)

Each mutant changes one safety check at head, is built and run against every `v2::` test (PR tests plus the
review-only module), then reverted and compared byte for byte (`14-mutants.log`).

| Mutant | Head line | Change | PR suite | Killed by |
| --- | --- | --- | --- | --- |
| M1 | `handover.rs:196` | FastPay quorum `floor(2n/3)+1` -> `floor(2n/3)` | survives | E1 (4 of 6 precommits must not be a quorum) |
| M2 | `handover.rs:648` | duplicate signer in `verify_finality_quorum` no longer refused | survives | E2 (repeated signer refused) |
| M3 | `start_state.rs:510` | start-approval positions only non-decreasing | survives | E5 (repeated approval position) |
| M4 | `start_state.rs:597` | strict Base64: non-zero trailing bits accepted | survives | E3 (`QR==` must be refused) |
| M5 | `start_state.rs:1443` | SBK1 set-level round-trip canonicality check removed | survives | nothing (survives all) |

M5: the per-row parsers already refuse the non-canonical inputs I could construct: keys must be lower-case hex of
exact width (`start_state.rs:1631`) and every value must re-encode to the same JSON hex string (`:1659`), so E6
(upper-case hex in a complete row) is refused before the round-trip check. The set-level check is defence in depth.
I did not prove M5 equivalent; an input that passes every row parser but is not canonical as a set would show it.

## Findings

- E4 (EDGE-FINDING at dd1c56d3): a committee member with an all-zero block key is accepted
  (`14-mutants.log` L19-20). This is the maintainer's review point 1 (2026-12-30T15:54Z); the fix in 5506e458 makes
  E4 pass at 23b5a005 (`15-newhead.log` L25).
- PR suites (PR tests, `12-tests.log`): 264/49/48/17 at head = the PR's claim; 256/49/48/17 at the merge base;
  8 new cobalt tests, 0 removed. Review-only tests are counted separately (`14-mutants.log`, `15-newhead.log`).
- Claims: 55 of 56 PR-description claims map to head file:line; C56 (Kimi/GLM "DOUBLE-GO") has no public artifact
  and is reported as unsupported, not as wrong.
- Spec reading: for the block-id / mempool / archive tags the spec says "tag followed by header"; only
  `tag || 00 || body` reproduces the spec vector `d43f476e`. Worth one explicit sentence in #951.

## Reproduce

```
bash fresh-clone.sh <pft-ledger-stats commit> [<review id>]
```

The builds and test runs need Docker and ~3 h at `-j1`: `build.sh`, `tests.sh`, `mutants.sh`, `newhead.sh` (see
the header of each script); `vectors.py` and `claims.sh` run in seconds.

## COMMENT review

[pullrequestreview-6566125309](https://github.com/postfiatorg/postfiatl1v2/pull/953#pullrequestreview-6566125309):
COMMENTED on `dd1c56d3`, posted 2026-12-30 after the merge, citing bundle commit `e8025a787682c4ee55f7452a220f8ebd50f8ec4d`;
it discloses preparation by an AI coding agent operated by darkmatter-sudo. `fresh-clone.sh <commit> 6566125309` checks it.
