# PR #960 review: re-derivation of the cobalt v2 6-process load benchmark evidence

Independent re-derivation of the published numbers in
[postfiatorg/postfiatl1v2 PR #960](https://github.com/postfiatorg/postfiatl1v2/pull/960)
("cobalt v2: reproducible 6-process load benchmark harness and Issue #925 Item #2 evidence", secondfmaster),
+6719 -0 in 19 files, from its 17 committed JSON files, plus the BEFORE column that
[PR #962](https://github.com/postfiatorg/postfiatl1v2/pull/962) quotes from them.

Nothing was rebuilt or re-timed. No node, key, wallet or RPC was touched. All scripts are stdlib-only Python
or bash and read committed files. The only write to postfiatl1v2 is one AI-disclosed COMMENT review.

| Pin | Commit |
| --- | --- |
| PR head (reviewed, card pin) | `160571cfdf7ba13cf2ed31bfd8480b4934292ff5` |
| merge base (card pin) | `7ab5b1a8b00f258e249d877b927b1880b7f7113f` |
| merged (squash) | `8287d3884db6763f35c2c62394a06934049b47aa` at 2026-12-31T05:41:08Z |
| evidence document | `docs/evidence/cobalt-v2-load-2026-12-30.md`, sha256 `932f6efa3df2f7c46e308da64fbf48f78374efc9e868d12a0741676f31bdc7ec` |
| PR #962 body snapshot | `data/pr962-body.md` (API `.body`, `updated_at` 2026-12-31T03:40:44Z), sha256 `7f2d69785df15fd2c20c3c3dcd00e1a773a16e145bc699259da11e32fc1f8dbf` |

Head movement: none. The PR head stayed `160571cf` (`logs/01-review-run.log`:19). PR #960 was squash-merged
while this review ran (`logs/01-review-run.log`:92 `state=MERGED`). The 19 PR files are byte-identical at the
head and in the merge commit (`logs/02-merge-check.log`:5-6). The COMMENT review was posted after the
merge. The findings apply equally to `main`.

## Results

`logs/01-review-run.log`:610-613, counted again from `claims.tsv` column 9 at :640-645:

| Source | Numbers | MATCH | ROUNDING | MISMATCH | NOT-IN-DATA |
| --- | ---: | ---: | ---: | ---: | ---: |
| PR #960 evidence document | 827 | 819 | 1 | 5 | 2 |
| PR #962 BEFORE column | 65 | 57 | 0 | 5 | 3 |
| all | 892 | 876 | 1 | 10 | 5 |

Data consistency: 19 invariants x 17 files = 323 results, 0 inconsistent (`logs/01-review-run.log`:523).
The JSON files agree with each other. Every MISMATCH is in the prose and tables written from them.

### Mismatches (`logs/01-review-run.log`:616-625, `claims.tsv` rows with the same id)

| id | Line | Printed | Re-derived | JSON path | What the printed number is |
| --- | --- | --- | --- | --- | --- |
| C397 | doc:56 | Listed/Ratified `2 / 2` | ratified min `1` | `fault_max_flood_20tps.validators[0..4].cobalt_ratified_slots` | per validator `[2, 2, 2, 2, 1, 0]`: honest validator-4 ratified 1 |
| C768 | doc:21 | `8.49 MiB` at 100 pruned slots | `8.29` | `full_pruned_100_amend_20tps.prepop_snapshot_bytes` / 2^20 | close to the mean END snapshot (8.48 MiB), not the prepopulated store |
| C805 | doc:28 | stored frames `14.4 MiB` | `14.1` | `fault_max_flood_confirmed_20tps.validators[0..4].cobalt_snapshot_bytes` max / 2^20 | KiB/1000 (14.44); the per-validator table prints 14445 KB |
| C809 | doc:28 | honest RSS `679–711 MB` | min `473` | `fault_max_flood_confirmed_20tps.validators[0..4].rss_kb_total` min / 1024 | 679 is the 2nd lowest; validator-0 is 473 |
| C823 | doc:94 | Cobalt TCP / wire `4–6×` | min `3` (2.75) | mean `tcp_bytes_sent_cobalt` / mean `cobalt_committed_wire_bytes`, 6 fresh ON runs | amend_1tps 2.75 and amend_5tps 2.96 are below 4 |
| C833 | pr962:49 | median `148.69 s` | `148.67` | `full_pruned_50_quiet_20tps.validators[*].cobalt_cpu_ms` median / 1000 | upper middle of 6 (`statistics.median_high`) |
| C847 | pr962:54 | median `151.21 s` | `151.18` | `full_pruned_50_amend_20tps.validators[*].cobalt_cpu_ms` median / 1000 | upper middle of 6 |
| C863 | pr962:60 | median `241.96 s` | `241.90` | `full_pruned_100_amend_20tps.validators[*].cobalt_cpu_ms` median / 1000 | upper middle of 6 |
| C885 | pr962:68 | `7.4` MiB | `7.1` | `fault_max_flood_confirmed_20tps.validators[0..4].cobalt_snapshot_bytes` min / 2^20 | decimal MB (7.42) labelled MiB |
| C886 | pr962:68 | `14.8` MiB | `14.1` | same, max | decimal MB (14.79) labelled MiB |

ROUNDING (1): C778 doc:21 `~4.4 blocks/s` vs 4.5 from `amend_20tps` (the document doesn't say which run).
NOT-IN-DATA (5): C798 doc:23 the 45 s outage window, C827 doc:96 `MAX_CHECK_BYTES` (a code constant), and
C853/C869/C888 pr962 "expected amendments 2" (a schedule, not a JSON field), at `logs/01-review-run.log`:628 and :631-635.

None of the mismatches changes a verdict. The blocker finding (doc:28) and the 50/100-slot slowdowns hold
on the re-derived numbers. They are presentation errors: a minimum, a unit, a median convention and one
`2 / 2` cell that hides a validator that ratified 1 of 2.

## Derivation rules

These are fixed in `rederive.py`'s docstring (lines 2-23) before any comparison.
- Honest validators are all 6, or validator-0..4 when `fault_mode` is not `None`. Max RSS uses all 6.
- Units: MB = 1e6, KB = 1e3, MiB = 2^20. RSS uses KiB/1024, which is what the tables call "MB".
- Slowdown = (x - x_off) / x_off * 100, measured against `off_<rate>tps`.
- Table Cobalt TCP and wire values are honest means. CPU and total TCP are honest min-max ranges.
  Listed/Ratified is the honest minimum.
- MATCH: the JSON value formatted at the printed number of decimals equals the printed number.
- ROUNDING: within one unit of the last printed digit. Integer counts are never ROUNDING.

## Files

| File | What it does |
| --- | --- |
| `pins.sh` | Step 1: live PR head vs card head, merge base, commits, diffstat, sha256 of the 17 JSON files and the document at the head pin, main drift, PR state. |
| `consist.py` | Steps 1-2: `census` (stdlib schema census), `check` (19 invariants per file, CONSISTENT/INCONSISTENT with reason), `controls` (one mutated copy per invariant). Each copy must fail exactly its own invariant. |
| `rederive.py` | Step 3: `claims` (one row per printed number, with document line, JSON path, class and note) and `controls` (A: single-field JSON mutation per rule; B: all-leaf mutation; C: document-side +10 units; D: classifier boundaries). |
| `claims.tsv` | The claim table: 892 rows, columns `id src line scenario item doc derived path cls note`. |
| `tests/test_pr960.py` | Step 4 pytest suite (38 tests). Data tests fail rather than skip when `PR960_JSON`/`PR960_DOC` are unset. |
| `review-run.sh` | Runs all of the above from a postfiatl1v2 clone into an empty scratch dir. It also checks that the re-derived `claims.tsv` is byte-identical to the committed one. |
| `data/pr962-body.md`, `.meta` | PR #962 body snapshot with source, `updated_at`, head at fetch and sha256. |
| `fresh-clone.sh` | Anonymous clone at a pinned commit: `sha256sum -c SHA256SUMS`, cloned `review-run.sh` end to end, every file as a pinned raw URL, the review URL. |
| `logs/` | 01 recorded review run, 02 merge check, 03 fresh-clone transcript. |
| `SHA256SUMS` | Checksums of every other file in this folder. |

## Clause-to-evidence table

| Card clause | Evidence (`logs/01-review-run.log` unless named) |
| --- | --- |
| S1 pin head, base, diffstat | :17-22 pins, :48 `19 files +6719 -0`; head unchanged :19 |
| S1 hash all 17 JSON files | :50-66 (sha256 per file), :67 `found 17`; document sha256 :100 |
| S1 stdlib-only schema census | :104-176 (key paths, types, files present, min/max; 2 mixed-type paths :175) |
| S2 per-file consistency checks, explicit pass/fail | :178-525 (`CONSISTENT`/`INCONSISTENT` per invariant and file), :523 |
| S2 mutated-copy control for every invariant | :527-606: 19/19 copies fail exactly their own invariant; each target is CONSISTENT unmutated |
| S3 recompute each table and verdict value, plus PR #962 BEFORE | :610-613; `claims.tsv` (892 rows) |
| S3 classify each with document line and JSON path | `claims.tsv` columns `line`, `path`, `cls`; :646 every MISMATCH has line, path and note |
| S3 controls for the classifier | :649-708 (48 A, B :697, C :698, 10 D), :713 `60 ok, 0 FAIL` |
| S4 pytest suite | :715-720 `38 passed` |
| S4 scripts, tests, CSV/README claim tables, raw logs, SHA256SUMS | this folder; `SHA256SUMS` |
| S4 fresh public-clone rerun transcript | `logs/03-fresh-clone.log` |
| S5 AI-disclosed COMMENT review listing confirmed mismatches | [review 6570986935](https://github.com/postfiatorg/postfiatl1v2/pull/960#pullrequestreview-6570986935) (COMMENTED, commit_id `160571cf`) |
| V command-derived class counts | :610-613 and :640-645 (from the TSV) |
| V moved head disclosed | none moved (:19); merge disclosed above |

## Reproduce

```
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
bash reviews/pr960/review-run.sh l1v2 "$(mktemp -d)/s"       # ends RESULT fails=0
```

Python 3.10, pytest 9.1.1 and git 2.34.1 were used (`logs/01-review-run.log`:3).
