# burntrend: two months of native-PFT fee burn and ledger cadence from committed headers

Every transaction fee on the Post Fiat testnet is destroyed, so the ledger header field `total_coins`
only ever goes down, and the drop between two ledgers is exactly the fees burned between them. The
public RPC keeps only about 2.5 days of history (`complete_ledgers` 8950054-9012906 on 2026-12-18), so
nobody can ask it how the burn rate or the ledger cadence changed over weeks.

This repo already holds many validated-ledger headers inside its committed datasets (state snapshots,
hash-chain checks, per-ledger collections, 2026-10-21 to 2026-12-13). `burntrend/` collects them into
one series at a pinned commit, adds one fresh header read from the own node and the public RPC, and
turns the series into burn and cadence tables. It is read-only and Python-stdlib-only (the chart needs
matplotlib).

## Result (recorded run 01, [`logs/01-run.log`](logs/01-run.log))

- **32,034 distinct ledgers** (32,033 from 41 committed files at pin `e9edded3` + 1 fresh), **0
  conflicts** between sources, spanning **58.18 days** (ledger 7352333 at 2026-10-21T09:11:50Z to
  9013312 at 2026-12-18T13:30:11Z) (L67-69, L96, L150-153).
- **5,560,538 drops (5.560538 PFT) burned** in that span, **95,575.7 drops/day** on average; mean ledger
  interval **3.026 s** over 1,660,979 ledgers (L97). `total_coins` never rose between any two consecutive
  points (L152).
- Every day and gap row that ends by 2026-12-08 lies between 94,979.3 drops/day (2026-11-09, only 4.35 h
  covered) and 101,617.4 drops/day (a 1.05 h gap on 2026-10-30) ([`report/REPORT.md`](report/REPORT.md)).
  After that the rate falls: **87,673.6 drops/day** for 2026-12-08 to 12-13 and **78,759.7 drops/day**
  for 2026-12-13 to 12-18 (L131-132), about 20% below the November level. The mean ledger interval of
  those two rows is 3.027 s and 3.028 s, inside the 3.023-3.038 s range of all rows, so the fall comes
  from fewer transactions or lower fees, not slower ledgers. Both rows are 5-day averages between
  sampled points; this data cannot say which days inside them were quiet.
- Two committed 24 h windows with exact per-transaction fees reconcile **to the drop**: acctchurn 98,456
  = 98,456 and payflow 100,124 = 100,124 (L88, L91).
- Largest single-ledger burn: 50 drops; 235 of 30,785 single-ledger intervals tie at that value (L138).

![burn](report/burn.png)

## Files

| file | what it does |
|---|---|
| `extract_points.py` | reads git blobs at a pinned commit (never the working tree): every tracked `*.json`, `*.jsonl`, `*.csv` (+ `.gz`) outside `reviews/`, `burntrend/`, `tests/`; skips paths naming a negative control, mutant or tamper drill (listed as `SKIP control`). A JSON object with scalar `total_coins` + `ledger_index`/`seq` + `close_time`/`close_time_iso` is a point; a 118-byte `header_hex` is decoded and its recomputed ledger hash, index and close time must equal the stated ones. Dedupes by ledger_index; sources that disagree on total_coins, close_time or ledger_hash are a `CONFLICT` (with both paths and blob SHAs) |
| `fresh_point.py` | one `ledger validated` call to the own node (`docker exec postfiatd curl`, loopback admin port) and the same index from the public RPC (at most 5 calls); prints both raw objects; CHECKs index, hash, total_coins and close_time equal, both validated, and the ledger hash recomputed from the header fields equal on both sides |
| `consistency_burntrend.py` | for each committed window with exact per-transaction fees: every ledger S+1..T present once, sum(fee_drops) == total_coins(S) - total_coins(T); prints every input |
| `analyze_burntrend.py` | intervals between consecutive points (burn, dt, dl, drops/day, mean ledger interval), daily and ISO-weekly tables over dense intervals, gap rows, top-5 lists, monotonicity check, `REPORT.md`, `analysis.json`, `intervals.csv`, `burn.png` |
| `run_burntrend.sh` | the recorded run: extract -> fresh point -> consistency -> analysis -> pytest -> ruff -> shellcheck -> `SHA256SUMS`, ends `RESULT fails=N` |
| `fresh_clone.sh` | anonymous clone of a published commit, `sha256sum -c`, tests, then re-extraction at the pin from the clone's own git objects, consistency and analysis offline (committed fresh point), `cmp` of points.json, REPORT.md, analysis.json and intervals.csv; ends `CLONE_RESULT fails=N` |
| `data/points.json`, `data/fresh_point.json` | the extracted series (with source path + blob SHA per point) and the fresh point with both raw headers |
| `report/` | `REPORT.md`, `analysis.json`, `intervals.csv` (every interval with its inputs), `burn.png` |
| `logs/` | `01-run.log` (recorded run), `02-fresh-clone.log` (fresh anonymous clone check) |

Tests: `tests/test_burntrend_extract.py`, `tests/test_burntrend_analyze.py` (known-answer header vector
from delres, header encoder round trip, every recognition/rejection rule, dedupe and one conflict per
field, a throwaway git repo end to end where an untracked edit is ignored and an altered committed
`total_coins` gives `CONFLICT` and exit 1; interval/day/week math, dense boundary, non-monotonic flag on
one altered value, minimum checks, fresh-point disagreement, consistency negatives: missing fee, missing
ledger, duplicate ledger, altered total_coins, endpoint not a point).

## Method

- An interval is a pair of consecutive distinct points: burn = total_coins(a) - total_coins(b),
  dt = close_time(b) - close_time(a), dl = ledger_index(b) - ledger_index(a).
- Intervals of at most 3600 s are *dense* and are bucketed by the UTC day / ISO week of their start.
  Day and week rates are burn * 86400 / covered seconds, with the covered hours shown. Longer intervals
  are *gaps* and are listed one by one with their average rate; nothing is spread over days.
- Close times are rounded to the 10 s `close_time_resolution`, so single-ledger rates mean nothing; the
  top-interval list only ranks intervals of at least 1 h (rounding error under 0.3%).
- All totals are exact integers. `total_coins` is above 2^53, so a double-based tool such as `jq`
  prints it rounded (99999999964567894 shows as ...890). Read it with Python or as a string.

## Limits

- The series is only as dense as the datasets other analyses happened to commit: 6.14 days of dense
  coverage and 20 gap intervals (the longest: 298 h, 2026-11-10 to 11-23). Gap rows are exact averages
  over the gap; they hide any variation inside it.
- Only one window in December (the delres and dirgraph snapshot headers, 2026-12-08 and 12-13) plus
  the fresh point. The December fall is measured, but how it is spread over those days is not.
- The fresh point is a single ledger. Own node and public RPC agreed on it, and the hash recomputed from
  its fields matched on both sides; nothing more is claimed about the live network.
- Burn is fees only. If an amendment ever made `total_coins` rise or fall for another reason, the
  monotonicity check and the consistency windows would show it, but they cover only the sampled ranges.

## Reproduce

```bash
PY=.venv/bin/python bash burntrend/run_burntrend.sh e9edded30079fbe300affacbf6b0bdf073c37a46 | tee run.log
PY=.venv/bin/python bash burntrend/fresh_clone.sh <published-sha> e9edded30079fbe300affacbf6b0bdf073c37a46
```

The fresh-clone check needs no node and no network beyond the clone itself.
