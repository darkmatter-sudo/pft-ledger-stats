# loadprofile: UTC hour-of-day load and close-interval profile

Inputs: 8 committed per-ledger CSVs (288067 rows), verified against `loadprofile/inputs.tsv` (sha256, row count, ledger and close-time range) before any number is computed. No RPC; the report is rebuilt byte-identically from the committed files.

## Findings

- Hourly load is flat: mean transactions per UTC hour range from 396.2 (14:00) to 423.2 (08:00), a spread of 27.0 tx/h (6.6% of the overall 409.9 tx/h). The same hour of day varies more between days (median min-max range 47 tx/h) than the hourly means differ from each other.
- Close rate is flat too: 1187.2 to 1190.9 ledgers per hour by hour of day.
- The quietest two-hour period is not stable: 6 different periods across 8 windows; the most common (16:00-18:00) occurs in 2. Pooled: 18:00-20:00.
- Hour-of-day rank order does not repeat between windows: Spearman rho over 25 non-overlapping pairs ranges -0.417 to 0.482 (lower median 0.142).
- For planning restarts and upgrades, these windows give no UTC hour that is reliably quieter: choosing the lowest pooled hour (14:00) instead of an average one touches 3.3% fewer transactions, less than the day-to-day variation. Other criteria (operator availability, amendment or release timing) matter more.

## Limits (read first)

- **Descriptive, not a forecast.** The windows are 24.0-72.5 h samples from 2026-10-21 to 2026-11-10. They describe those days only; load on a test network changes with whoever is testing.
- **Small samples.** Each UTC hour of day has at most 9 complete clock hours in the pooled data (column `hours`), and weekday coverage is uneven (table below). Treat differences of a few transactions per hour as noise.
- **Close-interval resolution.** Ledger close times are rounded to `close_time_resolution` (`data/ledgers.csv`: 10 s), so single intervals are quantized. Pooled interval values (s: count): 1: 159286, 7: 21141, 8: 47884, 9: 95 (`intervals.csv`). Use `ledgers_mean` (ledgers closed per hour) for the close rate; interval columns show the recorded quantized values, not the true close cadence.
- **Weighting.** The pooled profile weights every complete clock hour equally, so longer windows (column `complete hours` below) contribute more hours than 24 h ones.
- **Complete hours only.** An hour counts only when one gap-free run covers the whole clock hour; edge hours of each window and intervals across gaps are excluded.
- **Overlaps.** Windows that share ledgers are merged by `ledger_index` for the pooled profile; 0 field conflicts (`ledger_hash`, `close_time`, `txn_count`) were found (`conflicts.csv`); conflicting ledgers would be left out of the pooled data.

## Inputs

| window | file | rows | ledgers | close time (UTC) | gaps | complete hours |
|---|---|---|---|---|---|---|
| root-1021 | `data/ledgers.csv` | 28556 | 7352333-7380888 | 2026-10-21T09:11:50Z - 2026-10-22T09:11:50Z | 0 | 23 |
| nftflow-1030 | `nftflow/data/tx/ledgers.csv` | 29140 | 7599849-7628988 | 2026-10-30T01:11:20Z - 2026-10-31T01:41:21Z | 0 | 23 |
| keyposture-1030 | `keyposture/data/tx/ledgers.csv` | 29130 | 7614112-7643241 | 2026-10-30T13:10:50Z - 2026-10-31T13:41:30Z | 0 | 23 |
| senders-1031 | `senders/data/tx/ledgers.csv` | 86251 | 7634323-7720573 | 2026-10-31T06:10:33Z - 2026-11-03T06:40:33Z | 0 | 71 |
| payflow-1102 | `payflow/data/tx/ledgers.csv` | 28871 | 7685510-7714380 | 2026-11-02T01:12:50Z - 2026-11-03T01:27:51Z | 0 | 23 |
| growth-1104 | `growth/data/tx/ledgers.csv` | 28562 | 7741388-7769949 | 2026-11-04T00:11:02Z - 2026-11-05T00:11:02Z | 0 | 23 |
| txhygiene-1107 | `txhygiene/data/txmix/ledgers.csv` | 28853 | 7829493-7858345 | 2026-11-07T02:14:20Z - 2026-11-08T02:29:13Z | 0 | 23 |
| objlife-1109 | `objlife/data/tx/ledgers.csv` | 28704 | 7907363-7936066 | 2026-11-09T19:41:33Z - 2026-11-10T19:49:32Z | 0 | 23 |

Overlapping pairs: 3 of 28. keyposture-1030 / nftflow-1030: 14877 ledgers (7614112-7628988); keyposture-1030 / senders-1031: 8919 ledgers (7634323-7643241); payflow-1102 / senders-1031: 28871 ledgers (7685510-7714380).

Merged: 235400 distinct ledgers in 5 gap-free runs, 192 complete clock hours, 78710 transactions in those hours.

## Pooled profile by UTC hour

`hours` = complete clock hours in the sample; `tx_mean` = transactions per hour; `ledgers_mean` = ledgers closed per hour; intervals in seconds (quantized, see Limits).

| UTC | hours | tx_mean | tx range | ledgers_mean | ledgers range | tx/ledger | interval mean | interval max |
|---|---|---|---|---|---|---|---|---|
| 00 | 7 | 419.6 | 398-439 | 1188.9 | 1181-1193 | 0.353 | 3.028 | 9 |
| 01 | 8 | 400.9 | 359-429 | 1190.4 | 1188-1193 | 0.337 | 3.024 | 9 |
| 02 | 8 | 416.6 | 385-439 | 1188.1 | 1183-1193 | 0.351 | 3.030 | 9 |
| 03 | 9 | 413.6 | 384-442 | 1189.6 | 1188-1191 | 0.348 | 3.027 | 9 |
| 04 | 9 | 402.2 | 363-429 | 1189.1 | 1187-1193 | 0.338 | 3.027 | 9 |
| 05 | 9 | 415.8 | 393-435 | 1189.9 | 1188-1192 | 0.349 | 3.026 | 9 |
| 06 | 8 | 409.5 | 392-431 | 1189.8 | 1185-1193 | 0.344 | 3.026 | 9 |
| 07 | 8 | 410.6 | 386-433 | 1190.0 | 1188-1192 | 0.345 | 3.025 | 9 |
| 08 | 8 | 423.2 | 393-461 | 1188.8 | 1185-1192 | 0.356 | 3.029 | 9 |
| 09 | 7 | 406.1 | 381-430 | 1189.6 | 1186-1193 | 0.341 | 3.026 | 9 |
| 10 | 8 | 411.4 | 400-422 | 1189.8 | 1185-1193 | 0.346 | 3.026 | 9 |
| 11 | 8 | 413.1 | 385-433 | 1187.2 | 1183-1190 | 0.348 | 3.032 | 9 |
| 12 | 8 | 417.1 | 405-441 | 1189.2 | 1185-1192 | 0.351 | 3.027 | 9 |
| 13 | 8 | 408.4 | 381-440 | 1189.2 | 1184-1193 | 0.343 | 3.027 | 9 |
| 14 | 8 | 396.2 | 373-416 | 1190.1 | 1185-1192 | 0.333 | 3.025 | 9 |
| 15 | 8 | 405.5 | 380-425 | 1190.9 | 1188-1192 | 0.341 | 3.023 | 9 |
| 16 | 8 | 408.9 | 368-438 | 1189.5 | 1186-1192 | 0.344 | 3.026 | 9 |
| 17 | 8 | 409.6 | 389-436 | 1190.1 | 1188-1192 | 0.344 | 3.025 | 9 |
| 18 | 8 | 397.2 | 380-416 | 1189.9 | 1189-1192 | 0.334 | 3.025 | 9 |
| 19 | 7 | 404.1 | 391-426 | 1189.1 | 1188-1191 | 0.340 | 3.027 | 9 |
| 20 | 8 | 412.5 | 388-439 | 1190.8 | 1186-1193 | 0.346 | 3.023 | 9 |
| 21 | 8 | 408.6 | 371-425 | 1190.6 | 1185-1193 | 0.343 | 3.024 | 9 |
| 22 | 8 | 414.8 | 366-439 | 1190.2 | 1187-1193 | 0.348 | 3.024 | 9 |
| 23 | 8 | 412.9 | 392-436 | 1189.9 | 1184-1191 | 0.347 | 3.026 | 9 |

## Weekday coverage (pooled complete hours)

| weekday | complete hours | dates | tx/hour |
|---|---|---|---|
| Mon | 28 | 2026-11-02 2026-11-09 | 408.929 |
| Tue | 25 | 2026-11-03 2026-11-10 | 408.520 |
| Wed | 37 | 2026-10-21 2026-11-04 | 409.757 |
| Thu | 9 | 2026-10-22 | 420.556 |
| Fri | 22 | 2026-10-30 | 413.545 |
| Sat | 45 | 2026-10-31 2026-11-07 | 408.911 |
| Sun | 26 | 2026-11-01 2026-11-08 | 407.769 |

## Quietest contiguous two-hour UTC period

Lowest sum of mean transactions per hour over two adjacent UTC hours (wrapping midnight); ties go to the earliest start. Per window and pooled.

| window | quietest 2 h (UTC) | tx (sum of hour means) | tx/hour | ledgers |
|---|---|---|---|---|
| root-1021 | 17:00-19:00 | 779.000 | 389.500 | 2382.000 |
| nftflow-1030 | 16:00-18:00 | 763.000 | 381.500 | 2379.000 |
| keyposture-1030 | 16:00-18:00 | 763.000 | 381.500 | 2379.000 |
| senders-1031 | 18:00-20:00 | 803.667 | 401.833 | 2378.000 |
| payflow-1102 | 18:00-20:00 | 771.000 | 385.500 | 2378.000 |
| growth-1104 | 14:00-16:00 | 765.000 | 382.500 | 2379.000 |
| txhygiene-1107 | 13:00-15:00 | 769.000 | 384.500 | 2369.000 |
| objlife-1109 | 22:00-00:00 | 758.000 | 379.000 | 2381.000 |
| pooled | 18:00-20:00 | 801.393 | 400.696 | 2379.018 |

## Stability: Spearman correlation between non-overlapping windows

Rank correlation of `tx_mean` by hour of day over the hours both windows cover (at least 12, else `-`). Pairs that share ledgers are skipped.

| window A | window B | common hours | rho |
|---|---|---|---|
| root-1021 | nftflow-1030 | 22 | 0.482 |
| root-1021 | keyposture-1030 | 22 | 0.168 |
| root-1021 | senders-1031 | 23 | 0.204 |
| root-1021 | payflow-1102 | 22 | 0.279 |
| root-1021 | growth-1104 | 22 | 0.161 |
| root-1021 | txhygiene-1107 | 22 | 0.208 |
| root-1021 | objlife-1109 | 22 | -0.260 |
| nftflow-1030 | senders-1031 | 23 | 0.160 |
| nftflow-1030 | payflow-1102 | 23 | 0.257 |
| nftflow-1030 | growth-1104 | 22 | 0.205 |
| nftflow-1030 | txhygiene-1107 | 22 | 0.393 |
| nftflow-1030 | objlife-1109 | 22 | -0.417 |
| keyposture-1030 | payflow-1102 | 22 | 0.097 |
| keyposture-1030 | growth-1104 | 22 | -0.059 |
| keyposture-1030 | txhygiene-1107 | 22 | 0.448 |
| keyposture-1030 | objlife-1109 | 22 | -0.416 |
| senders-1031 | growth-1104 | 23 | -0.262 |
| senders-1031 | txhygiene-1107 | 23 | -0.028 |
| senders-1031 | objlife-1109 | 23 | -0.185 |
| payflow-1102 | growth-1104 | 22 | -0.131 |
| payflow-1102 | txhygiene-1107 | 22 | 0.337 |
| payflow-1102 | objlife-1109 | 22 | 0.139 |
| growth-1104 | txhygiene-1107 | 22 | 0.125 |
| growth-1104 | objlife-1109 | 22 | 0.142 |
| txhygiene-1107 | objlife-1109 | 22 | 0.010 |

25 pairs with rho, 17 positive.

## Files

`windows.csv`, `overlaps.csv`, `conflicts.csv`, `hourly_pooled.csv`, `hourly_by_window.csv`, `weekday_coverage.csv`, `quiet_windows.csv`, `spearman.csv`, `intervals.csv` (same folder).
