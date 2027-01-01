# loadprofile: when is the network quiet?

Node operators plan restarts and upgrades for a quiet hour. This folder checks whether Post Fiat testnet
load has a usable hour-of-day pattern, using only per-ledger CSVs that other analyzers in this repo already
committed. It makes **no RPC calls**: every number is rebuilt offline from pinned files.

Result (see [`report/REPORT.md`](report/REPORT.md)): over 8 windows from 2026-10-21 to 2026-11-10,
load is flat by UTC hour (the hourly means differ by less than the same hour varies from day to day), the
quietest two-hour period changes from window to window, and hour-of-day rank order does not repeat between
non-overlapping windows. These windows show no reliably quiet UTC hour. The results describe those days only
and are not a forecast.

## Files

| file | what it is |
|---|---|
| `analyze_loadprofile.py` | stdlib-only analyzer: `manifest` writes `inputs.tsv`, `analyze` verifies the inputs and writes `report/` |
| `inputs.tsv` | input manifest: label, path, sha256, row count, first/last ledger, first/last close time (UTC) of each input |
| `report/REPORT.md` | findings, limits, input table, pooled hourly profile, weekday coverage, quietest 2 h periods, Spearman table |
| `report/windows.csv` | per input: rows, ledger and close-time range, gap-free runs, gaps, complete hours, tx in those hours |
| `report/overlaps.csv`, `report/conflicts.csv` | ledgers shared by each pair of inputs; field disagreements on shared ledgers (none) |
| `report/hourly_pooled.csv`, `report/hourly_by_window.csv` | per UTC hour: complete hours, tx and ledger count mean/min/max, tx per ledger, close-interval mean/p50/p90/max |
| `report/weekday_coverage.csv` | complete hours, dates and tx per hour for each weekday |
| `report/quiet_windows.csv` | quietest contiguous two-hour UTC period per input and pooled |
| `report/spearman.csv` | Spearman rho of hourly tx means for every pair of inputs that share no ledger |
| `report/intervals.csv` | pooled close-interval values (seconds) and their counts |
| `../tests/test_loadprofile.py` | unit and end-to-end tests on synthetic CSVs |
| `record.sh` | recorded evidence runs: `analysis`, `tests`, `reprocheck`, `fresh-clone PIN` (each ends `RESULT fails=N`) |
| `logs/` | recorded runs: `01-analysis.log`, `02-tests.log`, `03-reprocheck.log`, `04-fresh-clone.log` |

## Inputs

Base commit `4744dba9f2eed24da9f40298a9a8e61a34b59d40`. The 8 inputs are the gap-free per-ledger CSVs in this
repo that carry `ledger_index`, `ledger_hash`, `close_time` and `txn_count`:
`data/ledgers.csv`, `nftflow/data/tx/ledgers.csv`, `keyposture/data/tx/ledgers.csv`,
`senders/data/tx/ledgers.csv`, `payflow/data/tx/ledgers.csv`, `growth/data/tx/ledgers.csv`,
`txhygiene/data/txmix/ledgers.csv`, `objlife/data/tx/ledgers.csv`. Their hashes, row counts and ranges are
in `inputs.tsv`; `analyze` stops with exit 1 if any of them differs.

## Method

1. **Verify.** Each input's sha256, row count, first/last ledger and first/last close time must equal its
   `inputs.tsv` row. Every row must have integer `ledger_index`, `close_time` (Ripple epoch) and `txn_count`
   and a 64-hex `ledger_hash`.
2. **Merge.** Inputs are merged by `ledger_index`. Shared ledgers are compared on `ledger_hash`, `close_time`
   and `txn_count`; a disagreement goes to `conflicts.csv` and that ledger is left out of the pooled data.
   3 pairs of inputs overlap and there are 0 conflicts.
3. **Gap-free runs and complete hours.** A UTC clock hour counts only when one gap-free run of consecutive
   ledgers has a ledger closing before the hour and one closing at or after its end, so every ledger closed
   in that hour is present. A close interval is the close time minus the previous ledger's close time in the
   same run, booked to the later ledger's hour; no interval spans a gap. Edge hours of each input are dropped.
4. **Profiles.** Per input (each on its own) and pooled (merged union): for each UTC hour of day, the
   number of complete hours and the mean/min/max of transactions and of ledgers closed per hour.
5. **Quietest two hours.** The two adjacent UTC hours (wrapping midnight) with the lowest summed mean
   transactions per hour; both hours must have data; ties go to the earliest start.
6. **Stability.** Spearman rank correlation (average ranks for ties) of the hourly tx means of each pair of
   inputs that share no ledger, over the hours both cover (at least 12).

## Limits

- **Descriptive, not a forecast.** The windows are 24-72 h samples; testnet load changes with whoever is
  testing. Rebuild with new windows before relying on it.
- **Small samples.** At most 9 complete hours per hour of day pooled; Thursday and Friday have one date each.
- **Quantized intervals.** Close times are rounded to `close_time_resolution` (10 s in `data/ledgers.csv`), so
  single intervals come out as 1, 7, 8 or 9 s. Use ledgers closed per hour for the close rate.
- **Weighting.** Pooled statistics weight each complete clock hour equally, so the 72 h `senders` window
  contributes about three times the hours of a 24 h one.

## Reproduce

From the repo root (Python 3.10+, stdlib only):

```sh
python3 -I loadprofile/analyze_loadprofile.py analyze --manifest loadprofile/inputs.tsv --out loadprofile/report
git status --short loadprofile/report        # empty: byte-identical rebuild
python3 -m pytest -q tests/test_loadprofile.py
ruff check --config loadprofile/ruff.toml loadprofile tests/test_loadprofile.py
python3 -I reprocheck/check_repro.py --python python3 --only loadprofile/report/REPORT.md
```

The manifest was written with:

```sh
python3 -I loadprofile/analyze_loadprofile.py manifest --out loadprofile/inputs.tsv \
  data/ledgers.csv=root-1021 nftflow/data/tx/ledgers.csv=nftflow-1030 \
  keyposture/data/tx/ledgers.csv=keyposture-1030 senders/data/tx/ledgers.csv=senders-1031 \
  payflow/data/tx/ledgers.csv=payflow-1102 growth/data/tx/ledgers.csv=growth-1104 \
  txhygiene/data/txmix/ledgers.csv=txhygiene-1107 objlife/data/tx/ledgers.csv=objlife-1109
```

`reprocheck` runs the same `analyze` command in a network-less sandbox that holds only tracked code and the
pinned inputs (class A), requires `REPORT.md` to be byte-identical and `cmp`s all nine CSVs.
Exit codes: 0 ok, 1 an input failed verification (nothing is written), 2 usage error.

## Recorded evidence

`record.sh` runs each check and prints `CHECK ok|FAIL` lines and `RESULT fails=N` (exit 0 only when N=0).
Home directory, user and host names are replaced with `<home>`, `<user>`, `<host>` in its output.

```sh
bash loadprofile/record.sh analysis      # in-place rebuild, git status empty, sha256 of outputs, tampered-manifest control (exit 1, nothing written)
bash loadprofile/record.sh tests         # loadprofile tests, full pytest suite, ruff check + format, shellcheck
bash loadprofile/record.sh reprocheck    # class-A reprocheck of report/REPORT.md
bash loadprofile/record.sh fresh-clone <40-hex commit>   # anonymous clone, rebuild in a temp dir, cmp REPORT.md + 9 CSVs, tests, reprocheck
```
