# roundtime: measured consensus-round timing, two hosts

Generated offline by `roundtime/analyze_roundtime.py` from the two records below.

## Inputs

| host | record | sha256 |
|---|---|---|
| validator | validator.ndjson.gz | 436ce477a0df6054cd3a61da2d175e9a9efc8bf7693118e2de8800e811a51d27 |
| sentry | sentry.ndjson.gz | 78fdd6935e6efd5ef1376951c34b6d149f73a1c8b384618d54e7427296f8ee0d |

## Coverage

- validator: ledgers 298 (8513093..8513390, 2026-12-01T00:55:16Z..2026-12-01T01:10:12Z), missing inside range 0, sessions 1, connections 1, disconnects 0, duplicates dropped 0, close_time_resolution [10]
- validator gaps: none
- sentry: ledgers 298 (8513093..8513390, 2026-12-01T00:55:15Z..2026-12-01T01:10:12Z), missing inside range 0, sessions 1, connections 1, disconnects 0, duplicates dropped 0, close_time_resolution [10]
- sentry gaps: none
- overlap 8513093..8513390: 298 ledgers
- both hosts: 298; only validator: 0; only sentry: 0
- inside the overlap: only validator 0, only sentry 0, neither 0

## Round time (arrival interval, monotonic clock) vs close_time interval

| series | n | min | p50 | p90 | p95 | p99 | max | mean |
|---|---|---|---|---|---|---|---|---|
| validator arrival dm (s) | 297 | 1.235 | 3.017 | 3.394 | 3.545 | 4.489 | 5.045 | 3.017 |
| validator close_time dct (s) | 297 | 1.000 | 1.000 | 8.000 | 8.000 | 8.000 | 8.000 | 3.027 |
| sentry arrival dm (s) | 297 | 2.009 | 3.010 | 3.204 | 3.385 | 3.710 | 3.982 | 3.018 |
| sentry close_time dct (s) | 297 | 1.000 | 1.000 | 8.000 | 8.000 | 8.000 | 8.000 | 3.027 |

## Mean-span check (per run: |span arrival - span close_time| <= resolution + 2 s)

| host | run | intervals | mean dm | mean dct | diff (s) | tol (s) | ok |
|---|---|---|---|---|---|---|---|
| validator | 8513093..8513390 | 297 | 3.0166 | 3.0269 | -3.058 | 12.000 | yes |
| sentry | 8513093..8513390 | 297 | 3.0183 | 3.0269 | -2.578 | 12.000 | yes |

## Slow rounds (dm >= 1.5 x host median)

- validator: threshold 4.525 s, slow rounds 2; >= 4 s: 3, >= 6 s: 0, >= 10 s: 0
- sentry: threshold 4.514 s, slow rounds 0; >= 4 s: 0, >= 6 s: 0, >= 10 s: 0
- same ledger slow on both: 0; slow only on validator: 2; only on sentry: 0 (ledgers both hosts timed)

Slowest 2 on validator:

| ledger | dm (s) | dct (s) | txn | converge_time (s) | proposers |
|---|---|---|---|---|---|
| 8513188 | 5.045 | 1 | 1 | 2.163 | 24 |
| 8513267 | 4.935 | 7 | 0 | 2.030 | 24 |

Slowest 0 on sentry:

| ledger | dm (s) | dct (s) | txn | converge_time (s) | proposers |
|---|---|---|---|---|---|

## last_close samples and correlations (associated samples only)

| series | n | min | p50 | p90 | p95 | p99 | max | mean |
|---|---|---|---|---|---|---|---|---|
| validator converge_time (s) | 296 | 1.961 | 2.006 | 2.113 | 2.209 | 2.324 | 2.743 | 2.037 |
| validator proposers | 296 | 24 | 24 | 24 | 24 | 24 | 24 | 24 |
| sentry converge_time (s) | 297 | 1.957 | 2.005 | 2.063 | 2.107 | 2.267 | 3.004 | 2.024 |
| sentry proposers | 297 | 23 | 24 | 24 | 24 | 24 | 24 | 23.9966 |

- validator: samples 298, associated 297, skipped 0; r(dm, converge_time) 0.0753, r(dm, txn) -0.0087, r(converge_time, proposers) -
- validator: slow rounds mean converge_time 2.096 s vs other 2.036 s; mean txn 0.500 vs 0.357
- validator: validation_quorum values {"17": 297}
- sentry: samples 298, associated 298, skipped 0; r(dm, converge_time) 0.2168, r(dm, txn) 0.0333, r(converge_time, proposers) -0.0713
- sentry: slow rounds mean converge_time - s vs other 2.024 s; mean txn - vs 0.357
- sentry: validation_quorum values {"17": 298}

## Cross-host arrival delta (sentry UTC arrival - validator UTC arrival, same ledger)

| series | n | min | p50 | p90 | p95 | p99 | max | mean |
|---|---|---|---|---|---|---|---|---|
| delta (s) | 298 | -2.003 | -0.073 | 0.229 | 0.444 | 0.841 | 0.918 | -0.126 |
| abs delta (s) | 298 | 0.001 | 0.175 | 0.644 | 0.749 | 1.400 | 2.003 | 0.257 |

## Hash agreement

- ledgers compared: 298; hash disagreements: 0

## Result

- RESULT: PASS (no hash disagreement, every run within the mean-span tolerance)
