# PR #955 review: COB-20 connection-point allowances scale with active coin keys K


Independent, reproducible Linux review of
[postfiatorg/postfiatl1v2 PR #955](https://github.com/postfiatorg/postfiatl1v2/pull/955)
("cobalt v2: scale COB-20 connection-point allowances with active coin keys K", secondfmaster),
+521 -5 in 3 files. The questions were whether scaling by K drops honest peers, lets through excess DoS
traffic, or weakens fatal charges.

Everything ran in throwaway Docker containers with memory, swap, CPU and time limits and `--network none`.
No live node, key, wallet or RPC was touched. Upstream is read-only: the only write to postfiatl1v2 is
one AI-disclosed COMMENT review. Review-only tests (`edge/`) are not part of the PR and were never pushed
upstream.

| Pin | Commit |
| --- | --- |
| PR head (reviewed, card pin) | `74d2ef0ad8854d3b5b589220584cdf6eba72ba2e` |
| base = merge base (card pin) | `acb8932a90c9736eb0ddf322a4538c7ee5c22747` |
| rebased head (range-diff `=`, same patch-id `8c7f535e`) | `c5dbe837cccdf4b5ae87a7827b6c6c60f60d035f` on `82ada8a942f0ca9a6a230052c75fe62bd2c613da` (#954) |
| merged (squash, tree = rebased head) | `2416a3617e06a42c87e70db1bc8042105ae790d5` at 2026-12-30T23:18:55Z (`logs/17-pins-update.log`:3, 8, 10-18) |

Head movement: the PR was rebased onto #954 (5 files, none overlapping the 3 PR files) and merged while this
review ran. Results 11-13 are for the card pin; 14-15 rebuild and re-run the same suites at the rebased head.
The COMMENT review was posted after the merge (disclosed).

## Files

| File | What it does |
| --- | --- |
| `build.sh` | Pins, cgroup readback, `cargo fmt --all -- --check`, clippy `-D warnings` for postfiat-network and postfiat-node, head and base test binaries (`CARGO_BUILD_JOBS=1`). `PR955_HEAD`/`PR955_BASE` select the rebased head. |
| `tests.sh` | Both full cobalt_v2 modules (network lib `cobalt_v2::`, node lib `cobalt_v2_runtime::`) at head and base; counts from `test result:` lines; the PR's three new tests at head (2 network-lib, 1 node-lib), and absent at base. |
| `vectors.py` | Stdlib-only Python model of `PeerChargeConfig::for_coin_keys()`: CHECK lines for the PR's numeric examples and VEC lines for K = 0, 1, 4, 300, near `usize::MAX`. |
| `edge/pr955_vectors.rs` | Rust harness printing the same VEC lines from `for_coin_keys()` at head. |
| `mutants.sh`, `mutate.py` | Eight safety mutants (M1-M8) applied to a copy of head and reverted; each run against the PR suite and the edge tests. |
| `edge/charges_edge.rs` | Six review-only peer-penalty edge tests (E1-E6) at head. |
| `claims.tsv`, `claims.sh` | PR-description claims and numeric examples mapped to head file:line and log lines. |
| `fresh-clone.sh` | Anonymous clone at the evidence pin: `sha256sum -c SHA256SUMS`, pins, cited lines, every file as a pinned raw URL. |
| `logs/` | Recorded runs (redacted): 01 pins, 11 build, 12 tests, 13 vectors + edges + mutants (card pins), 14 build + 15 tests at the rebased head, 16 claims, 17 merge pins, 18 fresh clone. |
| `SHA256SUMS` | Checksums of every other file in this folder. |

## Resource caps

| Cap | Script line | Recorded readback |
| --- | --- | --- |
| memory | build.sh:32 `MEM=4500m`, :56 `--memory` | `11-build-rec.log`:44-45 `memory.max=4718592000`; `12-tests-rec.log`:25 |
| swap | build.sh:56 `--memory-swap "$MEM"` | `11-build-rec.log`:44,46 `memory.swap.max=0`; `12-tests-rec.log`:26 |
| CPU | build.sh:33 `BUILD_CPUS=3`, :57 `--cpus` | `11-build-rec.log`:44,47 `cpu.max=300000 100000`; `12-tests-rec.log`:27 |
| cargo jobs | build.sh:59 `CARGO_BUILD_JOBS=1` | `11-build-rec.log`:8 |
| network | build.sh:56 (`none` except the one `cargo fetch --locked` step), tests.sh:82, mutants.sh:66 `--network none` | `11-build-rec.log`:8, 28 (fetch step); `12-tests-rec.log`:28 loopback only |
| timeout | tests.sh:25 `TIMEOUT=1800`, :82; mutants.sh:66 `timeout 1800` (build.sh has no timeout; builds ran 13-798 s) | `12-tests-rec.log`:5; `11-build-rec.log`:72, 80 wall times |

## Clause-to-evidence table

| Card clause | Evidence |
| --- | --- |
| S1 pins, merge base, changed files, diffstat | `logs/01-pins.log` |
| S1 caps read back from the cgroup | resource-cap table above |
| S2 fmt | `11-build-rec.log`:50, 71 |
| S2 clippy postfiat-network / postfiat-node | `11-build-rec.log`:72, 75-77 (warnings=0 errors=0) |
| S2 the PR's new tests at head (2 network-lib + 1 node-lib) | `12-tests-rec.log`:42, 56, 84-89 |
| S2 full cobalt_v2 modules at head and base, counts | `12-tests-rec.log`:32-55 (network 51/49, node 48->49), 59-81 (blocks 17/17, sixproc 1/1) |
| S2 new tests absent at base | `12-tests-rec.log`:84, 86, 88 |
| S3 Python vectors K = 1, 4, 300, 0, near usize::MAX vs Rust | `13-mutants-rec.log`:14 (54 VEC lines), 23-33 (Python == Rust) |
| S3 >= 5 safety mutants, survivors killed by edge tests | mutant table below |
| S3 >= 3 review-only peer-penalty edge cases | E1-E6, `13-mutants-rec.log`:43-49 |
| S4 claims to head file:line + log lines | `claims.tsv`, `logs/16-claims-rec.log`:36-37 (ok=30, unsupported=1: C31 has no public artifact) |
| S4 COMMENT review with AI disclosure | [pullrequestreview-6569684135](https://github.com/postfiatorg/postfiatl1v2/pull/955#pullrequestreview-6569684135) (COMMENTED on `74d2ef0a`, posted 2026-12-31T03:13:41Z after the merge, citing bundle commit `addfa7041d55b7d009ba78457ab60d86b6fd43e2`) |
| S5 SHA256SUMS, fresh clone, anonymous 200s | `SHA256SUMS`; `fresh-clone.sh`; `logs/18-fresh-clone.log` (recorded at the commit after this README, which adds only that log) |
| head movement | `01-pins.log`:19-38 (rebase onto #954, same patch-id, 0 overlapping files); `14-build-newhead.log`, `15-tests-newhead.log` (same counts at `c5dbe837`); `17-pins-update.log` (squash merge) |

## Mutants (`13-mutants-rec.log`:51-190)

| Mutant | Change | PR tests | Edge tests |
| --- | --- | --- | --- |
| M1 | `u64::MAX - 1` cap removed (cobalt_v2.rs:146) | killed (`coin_key_allowances_...`) | killed (E4) |
| M2 | fatal weights not raised to scaled threshold + 1 (:163) | killed (`coin_key_allowances_...`) | killed (E4) |
| M3 | weight == base threshold treated as fatal (`>` -> `>=`, :163) | survives | killed (E1 only) |
| M4 | update_config: no decay up to the switch (:206) | killed (`coin_key_allowances_...`) | killed (E2, E4, E6) |
| M5 | K = 0 no longer clamped to 1 (:576) | killed (`transport_updates_...`) | not killed |
| M6 | restored stranger tracker keeps old allowance (:870) | survives | survives: equivalent, cobalt_v2.rs:588-590 already rescales parked strangers and tests.rs:2588 asserts it |
| M7 | decay rate not scaled with K (:151) | killed (`coin_key_allowances_...`) | killed (E2, E3, E6) |
| M8 | member_answers meters not rescaled (:586) | killed (`transport_updates_...`) | not killed |

## History

One line on unpublished dev runs (02-07): dev mutant run 05 fails=1 was a harness bug (first VEC line glued to libtest's
`test ... ` line under `--nocapture`), fixed in `edge/pr955_vectors.rs` before the recorded run.

## Deviations and disclosures

- Head movement: the PR was rebased onto #954 and squash-merged (`2416a361`) while the recorded runs were in progress. Results
  11-13 and 16 are for the card pin `74d2ef0a`; 14-15 re-run the build and both suites at the rebased head `c5dbe837` with
  the same counts. The 3 PR files are byte-identical at the card head and the merge (`17-pins-update.log`:18).
- The COMMENT review was posted after the merge, as a record; it does not block anything.
- Coverage is targeted, not full-workspace: the network lib `cobalt_v2::` module, the node lib `cobalt_v2_runtime::`
  module, the cobalt_v2 block suite and the six-process test, at head and base. Other workspace tests were not run.
- One unsupported claim (C31, pre-push GO from three external reviewers): no public artifact exists.
- One mutant (M6) survives every test; it is judged equivalent (see the mutant table), not proven equivalent.
- 4-core host; builds used `--cpus 3`, `CARGO_BUILD_JOBS=1`. Timing was not part of this card and was not measured.
