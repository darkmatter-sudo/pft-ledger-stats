# roundtime: measured consensus-round timing, two hosts

Generated offline by `roundtime/analyze_roundtime.py` from the two records below.

## Inputs

| host | record | sha256 |
|---|---|---|
| validator | validator.ndjson.gz | e239c335a545bbf3213440e5e52b7f6dc7f4591e824c3f305d834e5ba0b88f9b |
| sentry | sentry.ndjson.gz | c36fd1c79cc7da287d88cbe8fc02eb613dc7f47dd23af5602a848bec8f39bced |

## Coverage

- validator: ledgers 7137 (8463377..8470513, 2026-11-29T07:07:25Z..2026-11-29T13:07:21Z), missing inside range 0, sessions 2, connections 2, disconnects 0, duplicates dropped 0, close_time_resolution [10]
- validator gaps: none
- sentry: ledgers 7137 (8463378..8470514, 2026-11-29T07:07:27Z..2026-11-29T13:07:24Z), missing inside range 0, sessions 1, connections 1, disconnects 0, duplicates dropped 0, close_time_resolution [10]
- sentry gaps: none
- overlap 8463378..8470513: 7136 ledgers
- both hosts: 7136; only validator: 1; only sentry: 1
- inside the overlap: only validator 0, only sentry 0, neither 0

## Round time (arrival interval, monotonic clock) vs close_time interval

| series | n | min | p50 | p90 | p95 | p99 | max | mean |
|---|---|---|---|---|---|---|---|---|
| validator arrival dm (s) | 7135 | 0.005 | 3.011 | 3.317 | 3.529 | 3.907 | 5.366 | 3.026 |
| validator close_time dct (s) | 7135 | 1.000 | 1.000 | 8.000 | 8.000 | 8.000 | 9.000 | 3.027 |
| sentry arrival dm (s) | 7136 | 0.720 | 3.014 | 3.325 | 3.514 | 3.888 | 5.428 | 3.026 |
| sentry close_time dct (s) | 7136 | 1.000 | 1.000 | 8.000 | 8.000 | 8.000 | 9.000 | 3.026 |

## Mean-span check (per run: |span arrival - span close_time| <= resolution + 2 s)

| host | run | intervals | mean dm | mean dct | diff (s) | tol (s) | ok |
|---|---|---|---|---|---|---|---|
| validator | 8463377..8464031 | 654 | 3.0231 | 3.0260 | -1.923 | 12.000 | yes |
| validator | 8464032..8470513 | 6481 | 3.0267 | 3.0272 | -2.898 | 12.000 | yes |
| sentry | 8463378..8470514 | 7136 | 3.0265 | 3.0258 | 4.865 | 12.000 | yes |

## Slow rounds (dm >= 1.5 x host median)

- validator: threshold 4.517 s, slow rounds 5; >= 4 s: 39, >= 6 s: 0, >= 10 s: 0
- sentry: threshold 4.521 s, slow rounds 4; >= 4 s: 34, >= 6 s: 0, >= 10 s: 0
- same ledger slow on both: 0; slow only on validator: 5; only on sentry: 4 (ledgers both hosts timed)

Slowest 5 on validator:

| ledger | dm (s) | dct (s) | txn | converge_time (s) | proposers |
|---|---|---|---|---|---|
| 8470369 | 5.366 | 1 | 0 | 2.338 | 24 |
| 8469518 | 5.252 | 1 | 0 | 2.022 | 24 |
| 8467713 | 5.195 | 1 | 0 | 2.128 | 24 |
| 8469776 | 4.620 | 1 | 0 | 2.636 | 24 |
| 8467001 | 4.561 | 1 | 0 | 2.889 | 24 |

Slowest 4 on sentry:

| ledger | dm (s) | dct (s) | txn | converge_time (s) | proposers |
|---|---|---|---|---|---|
| 8464501 | 5.428 | 1 | 0 | 4.372 | 24 |
| 8469379 | 4.919 | 1 | 0 | 2.552 | 24 |
| 8463626 | 4.613 | 7 | 0 | 2.749 | 24 |
| 8466129 | 4.526 | 1 | 4 | 2.555 | 24 |

## last_close samples and correlations (associated samples only)

| series | n | min | p50 | p90 | p95 | p99 | max | mean |
|---|---|---|---|---|---|---|---|---|
| validator converge_time (s) | 7123 | 1.951 | 2.005 | 2.083 | 2.170 | 3.002 | 3.899 | 2.041 |
| validator proposers | 7123 | 23 | 24 | 24 | 24 | 24 | 24 | 23.9996 |
| sentry converge_time (s) | 7131 | 1.951 | 2.007 | 2.101 | 2.181 | 2.916 | 4.372 | 2.045 |
| sentry proposers | 7131 | 23 | 24 | 24 | 24 | 24 | 24 | 23.9996 |

- validator: samples 7137, associated 7125, skipped 0; r(dm, converge_time) 0.2594, r(dm, txn) 0.1190, r(converge_time, proposers) 0.0042
- validator: slow rounds mean converge_time 2.403 s vs other 2.041 s; mean txn 0.000 vs 0.342
- validator: validation_quorum values {"17": 7125}
- sentry: samples 7137, associated 7132, skipped 0; r(dm, converge_time) 0.2531, r(dm, txn) 0.1351, r(converge_time, proposers) 0.0065
- sentry: slow rounds mean converge_time 3.057 s vs other 2.045 s; mean txn 1.000 vs 0.342
- sentry: validation_quorum values {"17": 7132}

## Cross-host arrival delta (sentry UTC arrival - validator UTC arrival, same ledger)

| series | n | min | p50 | p90 | p95 | p99 | max | mean |
|---|---|---|---|---|---|---|---|---|
| delta (s) | 7136 | -3.167 | 0.010 | 0.424 | 0.567 | 0.886 | 2.286 | 0.014 |
| abs delta (s) | 7136 | 0.000 | 0.167 | 0.564 | 0.714 | 1.029 | 3.167 | 0.241 |

## Hash agreement

- ledgers compared: 7136; hash disagreements: 0

## Result

- RESULT: PASS (no hash disagreement, every run within the mean-span tolerance)
