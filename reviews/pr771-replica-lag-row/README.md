# PR #771 review: replica-lag row when no replica gives a usable sample

Independent offline check of [postfiatorg/postfiatl1v2 PR #771](https://github.com/postfiatorg/postfiatl1v2/pull/771)
by bradsbots ("Write the replica-lag row when no replica gives a usable sample", fixes #770). The PR changes
`collect()` in `benchmarks/live-network/run` (+3 -2) and adds two tests to `benchmarks/live-network/test_run.py`.

Prepared by an AI coding agent operated by darkmatter-sudo.

## Pins

| item | value |
|---|---|
| PR head | `b4e85a00c23037ee2ca525617273b8249e1a2463` |
| base (= main at run time, = merge-base) | `2449b304bb087eac56c1e31291bc5eea5d4d7a68` |
| PR state at run time | open, not merged (log L10) |
| Python | 3.10.12, stdlib only (log L4). The PR author used 3.12.3. |

## What the runner does

`review-run.sh <postfiatl1v2 clone> <empty scratch dir>`:

1. `git ls-remote` of main and `refs/pull/771/head`, one unauthenticated GitHub API read of the PR state,
   merge-base check, the PR's file list and the `run` diff.
2. Extracts `benchmarks/live-network` at base and head (`git archive`), plus a third "red" tree: the base
   `run` with the head `test_run.py`. Runs `python3 test_run.py -v` in all three.
3. `harness.py` drives `collect()` through the PR's own fixture (`ReaderTests.setUp` and `fake_run`, which
   patch `subprocess.run` and the clock) in two modes:
   - `matrix`: 120 cases = (5 one-replica states + 25 ordered two-replica states) x validators up / all six
     down x `--max-replica-lag` unset / 5. Replica states: `ready` (ready true, lag 0), `lagging` (ready
     false, lag 7), `nulllag` (ready false, lag null), `down` (status times out), `othergen` (other
     genesis hash, ready true, lag 0).
   - `edges`: 10 named cases run through the CLI `main()`, so the output is the real JSON lines.
   `compare.py` classifies every case as `unchanged`, `no-row-to-row` or `other` (any exception, any change
   to another row or to stderr, or a new row with unexpected values) and checks the edge cases.
4. `mutants.py` holds 10 mutants of the changed lines (old text must occur exactly once, checked by
   `tests/test_mutants.py`). Each mutant is applied to a copy of the head tree; the runner runs the PR suite
   and the harness on it and compares the harness output with the unmutated head output.
5. Removes the scratch trees.

It prints `CHECK ok|FAIL` lines and ends with `RESULT fails=N` (exit 0 only if N=0). No ssh, RPC, live node,
key or wallet is used. `fresh-clone.sh <pft-ledger-stats commit>` clones this repo and postfiatl1v2
anonymously, verifies `SHA256SUMS`, runs the cloned runner end to end and checks every file here as a
pinned raw URL.

## Results

From `logs/01-review-run.log` (`RESULT fails=0` at L358, 64 `CHECK ok`, 0 `CHECK FAIL`). `L<n>` = line of that log.

| card step / PR claim | result | log |
|---|---|---|
| pins: head, base = main = merge-base, PR open | match | L2-L3, L7-L13 |
| PR touches only `run` and `test_run.py` | yes, +28 -2 | L14-L17 |
| base suite | `Ran 11 tests ... OK` | L105, L108 |
| head suite (green) | `Ran 13 tests ... OK` | L106, L109 |
| new tests red at base | head tests on the base reader: `FAILED (errors=2)`, exactly the two new tests | L107, L110 |
| how they are red | both stop at `rows["replica-lag"]` inside the first `assertEqual` with `KeyError: 'replica-lag'` (unittest ERROR, not FAIL) | L111-L117 |
| assertion-level red | `compare.py` asserts that the base writes no 0-sample row in any of the 84 changed cases | L249 |
| 120 runs, no exception either side | 0 / 0 | L243, L245 |
| 36 runs with >= 1 usable sample unchanged | unchanged = 36, all with >= 1 sample | L243, L247 |
| 84 runs go from no row to the documented row | 84; each new row checked: lag null, `replica_ready` false, `sample_count` 0, `samples` [], `meets_target` null with `--max-replica-lag`, no `targets`/`meets_target` without | L243, L248 |
| no stderr or other-row change | 0 `other` (other rows and stderr compared per case) | L246 |
| per-case lines | `CASE 1` .. `CASE 120` | L123-L242 |
| empty `replicas: []` | no row at base and head | L253, L273, L293, L299 |
| missing `replicas` key | no row at base and head | L255, L275, L294, L300 |
| lag 0 | lag 0, ready true, `meets_target` true | L277, L301 |
| `--max-replica-lag 0` | lag 0 -> true, lag 7 -> false, null lag -> row with `meets_target` null at head, no row at base | L279-L283, L302-L306 |
| null lag with `replica_ready: true` | rejected by `read_status` as before; head writes the 0-sample row | L287-L289, L309-L312 |
| every output line passes `json.loads` without NaN/Infinity | 20 / 20 edge runs | L253-L292 (`json_strict_bad=0`) |
| key set vs `baseline-20261215.jsonl` | the baseline file has no replica-lag row (only `validators-online` and `empty-round-time`), so the 0-sample row's top-level keys are compared with the baseline rows' keys (equal), and its `metrics`/`summary` keys with the 1-sample replica-lag row from the same flags (equal) | L250-L252, L313-L318 |
| mutants (>= 5) | 10 mutants; 8 non-equivalent all killed; 2 equivalent survive | L330-L353 |

### Mutants

| id | change | PR tests | matrix | edges | verdict |
|---|---|---|---|---|---|
| M1 | `if replica_samples:` (base guard) | killed by both new tests | 84/120 | killed | killed by the new tests |
| M2 | `if True:` | killed by `test_incomplete_and_failed_reads` | survived | killed | killed by an existing test (the matrix always has replicas) |
| M3 | `if len(replicas) > 1:` | killed (3 tests) | 20/120 | killed | killed by the PR tests |
| M4 | `default=0` | killed by both new tests | 84/120 | killed | killed by the new tests |
| M5 | `default=-1` | killed by both new tests | 84/120 | killed | killed by the new tests |
| M6 | drop lag-0 samples from the `max` | **survived** | 16/120 | killed | test gap: no PR test has a replica with lag 0 |
| M7 | `min` instead of `max` | killed by `test_status_and_replicas` | 4/120 | survived | killed by an existing test |
| M8 | `if config.get("replicas") is not None:` | **survived** | survived | killed (`empty-replicas-list`) | test gap: no test pins "no row for `replicas: []`" |
| M9 | `if replicas or replica_samples:` | survived | survived | survived | equivalent: samples come only from `replicas` |
| M10 | `if replicas and validators:` | survived | survived | survived | equivalent: `collect()` raises on an empty validator list earlier |

Rows: L340-L351.

## Findings

1. The fix does what the PR says. All numeric claims reproduce: 120 runs, 0 exceptions, 36 unchanged, 84 no
   row -> row with the documented values, no stderr change.
2. Test gaps (small, non-blocking): M6 (lag 0) and M8 (`replicas: []`) survive the PR suite. A replica that
   has just caught up reports lag 0; one assert with lag 0 in an existing replica test and one with
   `replicas: []` would pin both.
3. A replica dropped for another genesis is silent: case 5 (`othergen`, validators up) now gets a row with
   `sample_count` 0 and `replica_ready` false and **no** stderr line (L127 `stderr_lines=0`), while the
   null-lag and down cases print `Status unavailable or invalid for input 0` (L125, L126). The drop itself
   is unchanged from the base; the PR only makes it visible as a row.
4. With all validators down, a replica that is ready and in sync is reported `replica_ready: false` (case 61,
   L183), because `genesis` is `None`. The PR text states this; the row cannot tell "replica not ready"
   from "nothing to compare against". This and finding 3 fit the PR's own "Not in this PR" note (no
   `replica_unready_reason` in the row).

## Deviations from the review card

- The card asks to match the empty-sample row against the replica-lag key set of `baseline-20261215.jsonl`.
  That file has no replica-lag row (L250-L251), so the comparison uses the baseline rows' top-level keys and
  the same-revision 1-sample replica-lag row for `metrics`/`summary` (L313-L318).
- "Assertion-red": the two new PR tests are red at the base as unittest ERRORs (`KeyError` while building the
  first `assertEqual` argument), not as assertion FAILs. The assertion-level red is the harness check at L249.
- Host Python 3.10.12, not the author's 3.12.3.

## Files

| file | purpose |
|---|---|
| `review-run.sh` | the runner |
| `harness.py` | matrix and edge-case driver on the PR's fixture |
| `compare.py` | classification and checks |
| `mutants.py` | mutant list and applier |
| `tests/test_mutants.py` | each mutant's old text occurs once; mutated file compiles |
| `fresh-clone.sh` | anonymous fresh-clone rerun and raw URL check |
| `logs/01-review-run.log` | recorded run |
| `logs/02-fresh-clone.log` | fresh public clone transcript (added in a follow-up commit) |
| `SHA256SUMS` | checksums of every other file in this folder |
