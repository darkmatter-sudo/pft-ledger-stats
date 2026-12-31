# PR #968 review: re-derivation of the merged-main real-ext4 Cobalt v2 benchmark claims

Read-only re-derivation of every number printed in
[postfiatorg/postfiatl1v2 PR #968](https://github.com/postfiatorg/postfiatl1v2/pull/968)
("docs(evidence): merged-main (e066ca43) real-ext4 Cobalt v2 before/after benchmark", secondfmaster). The PR adds
5 files (+966 -0): the evidence document and 4 JSON files. The numbers are checked against those 4 JSON files and
against the 4 pinned baseline JSON files they are compared with.

No benchmark was rerun. No node, host, key or wallet was touched. All scripts are stdlib Python or bash and read
committed files. The only write to postfiatl1v2 is one AI-disclosed COMMENT review.

| Pin | Commit / file |
| --- | --- |
| PR head (card pin, reviewed) | `53d416a4fa0d93cac61e2514d16862aac6445642` |
| base (card pin) | `e066ca43528ac9e77a64a7e3576026af0212b0f9` |
| after-run JSON (A) | `benchmarks/cobalt-v2-main-e066ca43-2026-12-31/{off_20tps,full_pruned_50_amend_20tps,full_pruned_100_amend_20tps,fault_max_flood_confirmed_20tps}.json` at head, `commit` field `e066ca43` |
| before-run JSON (B) | the same 4 names in `benchmarks/cobalt-v2-load-2026-12-30/` at base, `commit` field `82ada8a9`, byte-identical at base and head (`logs/01-review-run.log`:52); the PR changes none of them (:53) |
| evidence document | `docs/evidence/cobalt-v2-main-e066ca43-2026-12-31.md`, sha256 `c4a241534f465861f416b96a2ca06e114ac8f2d82624de8f1ceae5c98f034da9` (:85) |
| PR body snapshot | `data/pr968-body.md` (API `.body`, `updated_at` 2026-12-31T13:36:17Z), sha256 `a8ec1dc8265f5ce8c06c247210fc0b1aa6a82d96989e159ee1c8813d94f8e0cf` |
| `MAX_CHECK_BYTES` | `crates/consensus_cobalt/src/v2/wire.rs`:24 at base (:87) |

Head movement: none. The live PR head is the card head (`logs/01-review-run.log`:19). The PR was `OPEN` with 0 reviews
when the run started (:61).

## Results

Claim table: `claims.tsv`, 689 rows, sha256 `414b1ce8e6675fc55def55bb69efc2554642804fbe6a1c1e7aff591035025fd7`
(`logs/01-review-run.log`:170). The recorded run re-derives it byte-identical to the committed file (:182). Counts
from `claims.tsv` column 9 (:171-179):

| Source | Numbers | MATCH | MISMATCH | UNVERIFIABLE |
| --- | ---: | ---: | ---: | ---: |
| evidence document | 592 | 539 | 1 | 52 |
| PR body | 97 | 95 | 0 | 2 |
| all | 689 | 634 | 1 | 54 |

Columns: `id src line scenario item doc derived path cls note`. `doc` is the printed number, `derived` is the JSON value
at the printed precision, and `path` is the JSON leaf (`A:` after, `B:` before) or the code line it came from.

### MISMATCH (`logs/01-review-run.log`:109)

| id | Line | Printed | Re-derived | JSON path |
| --- | --- | --- | --- | --- |
| C585 | doc:82 | "burns `100–225 s` of CPU" | min `101` (101.01 s) | `B:fault_max_flood_confirmed_20tps.validators[0..4].cobalt_cpu_ms` min / 1000 |

The same document prints `101.0–225.1 s` for this range on lines 41 and 55. Both re-derive as MATCH.

### UNVERIFIABLE (54, `logs/01-review-run.log`:111-165)

None of these is in the JSON:
- host facts: 1 thread/core, 30 GiB, kernel, disk sizes, directory mode
- harness parameters: 120 senders, 32 client threads, amendment times t = 15/75 s, 1 amendment/min, 4 CHECKs per burst, "2 minutes ahead"
- the prediction timestamp and the doctor-script result
- the pre-run predictions (doc 29-32), each recorded with its measured outcome in the note, e.g. predicted `off_20tps` blocks ~500–560 vs 400 measured (:126-127), and the 50→100-slot write growth `~2×` vs 1.47× measured (:152)

### Derivation rules

`rederive.py` docstring:
- Honest validators are validator-0..4 when `fault_mode != None`, else all 6. Table ranges are honest min-max.
- Units: MB = 1e6, KiB = 2^10, MiB = 2^20, GB = 1e9; RSS = `rss_kb_total` / 1024 MiB.
- Slowdown = (x - x_off) / x_off × 100 against the same build's `off_20tps`.
- Speed-up range = before min / after max .. before max / after min of honest `cobalt_cpu_ms`.
- New amendments = honest min `cobalt_ratified_slots` - `prepop_pruned_slots`.
- PASS = new = scheduled (2) and listed = 2 and Cobalt blocks = L1 blocks and both slowdowns < 20%; otherwise stalled.
- Numbers printed with `~` may differ by one unit of the last printed digit.

Coverage: every numeric token on every non-code line of both documents must be claimed by a table cell, a catalog
phrase or a not-a-claim entry (13 identifier/unit tokens, :103). Otherwise the run fails.

## Controls (`logs/01-review-run.log`:184-389, 199 CHECK ok, 0 FAIL)

| Control | What it alters | Result |
| --- | --- | --- |
| A | one JSON leaf at a time (x1.37 + 1), one per (source, item, leaf) | 179 single-field controls, each row MATCH -> MISMATCH (:186-364, :385) |
| B | every numeric leaf of all 8 JSON files at once | 568/568 MATCH rows -> MISMATCH (:365) |
| C | each printed MATCH figure +10 last-digit units, written into a copy of its document line and re-parsed | 620/620 -> MISMATCH, no other row changed (:366) |
| E | verdict and < +20% bar edits (50-slot p50 = 1.25 x off, 100-slot validator-2 ratified 101, baseline 50-slot made to keep up, flood p95 = 1.3 x off) | 6 + 2 + 2 + 2 target rows -> MISMATCH (:367-370) |
| F | the MISMATCH row: re-derived figure written into the document copy; flagged validator's field set to the printed value; another validator's field moved | MATCH, MATCH, still MISMATCH (:371-373) |
| D | classifier boundaries, hand-computed | 11/11 (:374-384) |

pytest: 14 passed (:394).

## Review

COMMENT review [6575511817](https://github.com/postfiatorg/postfiatl1v2/pull/968#pullrequestreview-6575511817) on
commit `53d416a4`. It makes one correction (C585) and six wording suggestions: the `~4.3`/`~8.6 MiB` prediction sizes are
baseline end snapshots, write growth is 1.47× rather than linear, the before/after rows change both build and storage,
the flooder's committed wire equals its flood bytes, the `~17×` denominators, and prediction vs outcome. Its body as
fetched anonymously from the API is `data/review-6575511817.md` (metadata and sha256 in `data/review-6575511817.meta`).

## Files

| File | Purpose |
| --- | --- |
| `pins.sh` | live head/main, card pins, diffstat, sha256 of the 8 JSON inputs, baseline untouched, main drift |
| `rederive.py` | `claims` (claim table + coverage) and `controls` (A-F) |
| `review-run.sh` | the recorded run: pins, pinned export with sha256 checks, claims, controls, pytest |
| `fresh-clone.sh` | anonymous clone of this repo at a pin + postfiatl1v2, cloned `review-run.sh`, table hash check, raw URL checks |
| `tests/test_pr968.py` | classifier, templates, coverage, altered-JSON and wrong-figure unit tests |
| `claims.tsv` | the claim table |
| `data/` | PR body snapshot, posted review body, metadata |
| `logs/01-review-run.log` | recorded run, `RESULT fails=0` (:398) |
| `SHA256SUMS` | sha256 of every other file in this folder |

## Reproduce

```bash
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
bash reviews/pr968/review-run.sh l1v2 "$(mktemp -d)"          # stdlib Python 3.10+, pytest, git, gh
bash reviews/pr968/fresh-clone.sh <commit of this folder> 6575511817
```
