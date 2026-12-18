# burntrend: native-PFT fee burn and ledger cadence, Post Fiat testnet

Generated offline by `burntrend/analyze_burntrend.py` from header points extracted at repo commit `e9edded30079fbe300affacbf6b0bdf073c37a46` (`extract_points.py`) plus one fresh point (`fresh_point.json`).
All amounts are exact integers in drops (1 PFT = 1,000,000 drops). Rates use only the stated inputs.

## Summary

| quantity | value | inputs |
|---|---:|---|
| points (distinct ledgers) | 32034 | 41 committed files + 1 fresh |
| conflicts between sources | 0 | extract_points.py |
| span | 58.18 d | 7352333 @ 2026-10-21T09:11:50Z -> 9013312 @ 2026-12-18T13:30:11Z (5026701 s) |
| total burn | 5560538 drops (5.560538 PFT) | 99999999969737342 - 99999999964176804 |
| average burn rate | 95575.7 drops/day | 5560538 * 86400 / 5026701 |
| average ledger interval | 3.026 s | 5026701 s / 1660979 ledgers |
| dense coverage (intervals <= 3600 s) | 32013 intervals, 6.14 d, 604100 drops | rate 98345.9 drops/day |
| gap intervals (> 3600 s) | 20, 4956438 drops | listed below |
| non-monotonic intervals (total_coins rose) | 0 | every interval checked |

## Weekly (dense intervals only, bucketed by ISO week of interval start)

| week | covered h | ledgers | burn drops | burn drops/day | mean ledger interval s |
|---|---:|---:|---:|---:|---:|
| 2026-W43 | 24.0 | 28555 | 98660 | 98660.0 | 3.026 |
| 2026-W45 | 48.21 | 57362 | 198644 | 98892.2 | 3.026 |
| 2026-W46 | 24.01 | 28555 | 97272 | 97238.2 | 3.027 |
| 2026-W48 | 51.21 | 60907 | 209524 | 98203.7 | 3.027 |

## Daily (dense intervals only, bucketed by UTC day of interval start)

| day | covered h | ledgers | burn drops | burn drops/day | mean ledger interval s |
|---|---:|---:|---:|---:|---:|
| 2026-10-21 | 14.8 | 17609 | 60020 | 97311.5 | 3.026 |
| 2026-10-22 | 9.2 | 10946 | 38640 | 100830.4 | 3.025 |
| 2026-11-04 | 16.58 | 19727 | 68534 | 99216.5 | 3.025 |
| 2026-11-05 | 23.94 | 28478 | 98646 | 98897.8 | 3.026 |
| 2026-11-06 | 7.69 | 9157 | 31464 | 98175.9 | 3.024 |
| 2026-11-09 | 4.35 | 5183 | 17226 | 94979.3 | 3.023 |
| 2026-11-10 | 19.66 | 23372 | 80046 | 97738.5 | 3.028 |
| 2026-11-27 | 22.17 | 26368 | 90678 | 98154.3 | 3.027 |
| 2026-11-28 | 23.89 | 28416 | 97994 | 98450.9 | 3.026 |
| 2026-11-29 | 5.14 | 6123 | 20852 | 97268.8 | 3.025 |

## Gap intervals (between sampled windows; average rate only)

| from ledger | to ledger | from | to | hours | ledgers | burn drops | drops/day | mean ledger interval s |
|---:|---:|---|---|---:|---:|---:|---:|---:|
| 7380888 | 7429722 | 2026-10-22T09:11:50Z | 2026-10-24T02:14:20Z | 41.04 | 48834 | 169794 | 99290.7 | 3.026 |
| 7429722 | 7570042 | 2026-10-24T02:14:20Z | 2026-10-29T00:08:11Z | 117.9 | 140320 | 480338 | 97780.8 | 3.025 |
| 7570042 | 7598607 | 2026-10-29T00:08:11Z | 2026-10-30T00:08:22Z | 24.0 | 28565 | 98456 | 98443.5 | 3.025 |
| 7598607 | 7599848 | 2026-10-30T00:08:22Z | 2026-10-30T01:11:12Z | 1.05 | 1241 | 4434 | 101617.4 | 3.038 |
| 7599848 | 7614111 | 2026-10-30T01:11:12Z | 2026-10-30T13:10:43Z | 11.99 | 14263 | 50596 | 101260.0 | 3.027 |
| 7614111 | 7628391 | 2026-10-30T13:10:43Z | 2026-10-31T01:11:20Z | 12.01 | 14280 | 48856 | 97628.4 | 3.028 |
| 7628391 | 7643241 | 2026-10-31T01:11:20Z | 2026-10-31T13:41:30Z | 12.5 | 14850 | 50744 | 97406.8 | 3.031 |
| 7643241 | 7685509 | 2026-10-31T13:41:30Z | 2026-11-02T01:12:42Z | 35.52 | 42268 | 145282 | 98163.5 | 3.025 |
| 7685509 | 7714380 | 2026-11-02T01:12:42Z | 2026-11-03T01:27:51Z | 24.25 | 28871 | 100124 | 99081.6 | 3.024 |
| 7714380 | 7741387 | 2026-11-03T01:27:51Z | 2026-11-04T00:11:01Z | 22.72 | 27007 | 93256 | 98512.3 | 3.028 |
| 7741387 | 7750154 | 2026-11-04T00:11:01Z | 2026-11-04T07:33:00Z | 7.37 | 8767 | 30716 | 100074.0 | 3.025 |
| 7807516 | 7874004 | 2026-11-06T07:45:31Z | 2026-11-08T15:38:40Z | 55.89 | 66488 | 228734 | 98229.1 | 3.026 |
| 7874004 | 7902546 | 2026-11-08T15:38:40Z | 2026-11-09T15:38:50Z | 24.0 | 28542 | 98998 | 98986.5 | 3.027 |
| 7902546 | 7907362 | 2026-11-09T15:38:50Z | 2026-11-09T19:41:32Z | 4.04 | 4816 | 16444 | 97566.4 | 3.024 |
| 7935917 | 8290390 | 2026-11-10T19:42:02Z | 2026-11-23T05:42:41Z | 298.01 | 354473 | 1224510 | 98614.7 | 3.027 |
| 8290390 | 8319190 | 2026-11-23T05:42:41Z | 2026-11-24T05:55:31Z | 24.21 | 28800 | 97964 | 97098.7 | 3.027 |
| 8319190 | 8400128 | 2026-11-24T05:55:31Z | 2026-11-27T01:56:52Z | 68.02 | 80938 | 280736 | 99050.5 | 3.026 |
| 8461035 | 8733764 | 2026-11-29T05:09:12Z | 2026-12-08T18:26:00Z | 229.28 | 272729 | 921994 | 96510.2 | 3.026 |
| 8733764 | 8871608 | 2026-12-08T18:26:00Z | 2026-12-13T14:19:42Z | 115.89 | 137844 | 423372 | 87673.6 | 3.027 |
| 8871608 | 9013312 | 2026-12-13T14:19:42Z | 2026-12-18T13:30:11Z | 119.17 | 141704 | 391090 | 78759.7 | 3.028 |

## Top 5 intervals by burn rate (intervals of at least 3600 s)

| from ledger | to ledger | from | hours | burn drops | drops/day | total_coins from -> to |
|---:|---:|---|---:|---:|---:|---|
| 7598607 | 7599848 | 2026-10-30T00:08:22Z | 1.05 | 4434 | 101617.4 | 99999999968890094 -> 99999999968885660 |
| 7599848 | 7614111 | 2026-10-30T01:11:12Z | 11.99 | 50596 | 101260.0 | 99999999968885660 -> 99999999968835064 |
| 7741387 | 7750154 | 2026-11-04T00:11:01Z | 7.37 | 30716 | 100074.0 | 99999999968396802 -> 99999999968366086 |
| 7380888 | 7429722 | 2026-10-22T09:11:50Z | 41.04 | 169794 | 99290.7 | 99999999969638682 -> 99999999969468888 |
| 7685509 | 7714380 | 2026-11-02T01:12:42Z | 24.25 | 100124 | 99081.6 | 99999999968590182 -> 99999999968490058 |

## Top 5 single ledgers by burn (consecutive points, 1 ledger apart)

30785 single-ledger intervals; 235 of them tie at the maximum 50 drops, so this list shows the first 5 of the ties by ledger index.

| ledger | close time | burn drops | total_coins before -> after |
|---:|---|---:|---|
| 7352375 | 2026-10-21T09:13:52Z | 50 | 99999999969737212 -> 99999999969737162 |
| 7352708 | 2026-10-21T09:30:40Z | 50 | 99999999969736140 -> 99999999969736090 |
| 7352741 | 2026-10-21T09:32:20Z | 50 | 99999999969736010 -> 99999999969735960 |
| 7352858 | 2026-10-21T09:38:10Z | 50 | 99999999969735630 -> 99999999969735580 |
| 7352863 | 2026-10-21T09:38:22Z | 50 | 99999999969735580 -> 99999999969735530 |

## Top 5 days by burn rate (days with >= 6 h dense coverage)

| day | covered h | burn drops | burn drops/day |
|---|---:|---:|---:|
| 2026-10-22 | 9.2 | 38640 | 100830.4 |
| 2026-11-04 | 16.58 | 68534 | 99216.5 |
| 2026-11-05 | 23.94 | 98646 | 98897.8 |
| 2026-11-28 | 23.89 | 97994 | 98450.9 |
| 2026-11-06 | 7.69 | 31464 | 98175.9 |

## Non-monotonic intervals

None: total_coins never increased between any two consecutive points.

## Sources

| file | blob | points |
|---|---|---:|
| `acctchurn/data/diff.json` | `bd70fd45f4c6` | 2 |
| `acctchurn/data/snapshot-7570042.jsonl.gz` | `d4230808fd83` | 1 |
| `acctchurn/data/snapshot-7598607.jsonl.gz` | `82cb30d8f3d9` | 1 |
| `data/ledgers.csv` | `5565ef71a014` | 28556 |
| `data/state/snapshot-7429722.jsonl.gz` | `ebbac0942cb9` | 1 |
| `delres/data/live-1/snapshot/header.json` | `47b74bc66594` | 1 |
| `dirgraph/data/live-1/snapshot/header.json` | `d3381ade6174` | 1 |
| `dormancy/data/A/snapshot-7874004.jsonl.gz` | `21d780e0575b` | 1 |
| `dormancy/data/A/state.json` | `26ea0624a8b9` | 1 |
| `dormancy/data/B/snapshot-7902546.jsonl.gz` | `3cedc6275878` | 1 |
| `dormancy/data/B/state.json` | `ba7f388ab1f2` | 1 |
| `growth/data/snapA/snapshot-7741387.jsonl.gz` | `6f8457bf0998` | 1 |
| `growth/data/snapB/snapshot-7769949.jsonl.gz` | `23fa4b05484f` | 1 |
| `hashverify/data/headers-3/headers.jsonl.gz` | `5b8f0490c4a4` | 1990 |
| `hashverify/data/local-5/txtree.jsonl.gz` | `5af5396fb26e` | 987 |
| `hashverify/data/public-4/txtree.jsonl.gz` | `b7304d8c7822` | 2001 |
| `keyposture/data/snapA-state.json` | `1ef84afff474` | 1 |
| `keyposture/data/snapB-state.json` | `c8a86bb91e08` | 1 |
| `keyposture/data/snapshot-7614111.jsonl.gz` | `9a01e78c340b` | 1 |
| `keyposture/data/snapshot-7643241.jsonl.gz` | `e5b49249030d` | 1 |
| `nftflow/data/snapA-state.json` | `362631970277` | 1 |
| `nftflow/data/snapB-state.json` | `77370d4452fc` | 1 |
| `nftflow/data/snapshot-7599848.jsonl.gz` | `7de0e393616b` | 1 |
| `nftflow/data/snapshot-7628391.jsonl.gz` | `9d0fa2497000` | 1 |
| `objlife/data/A/crosscheck-A.jsonl` | `5b816fd007ce` | 9 |
| `objlife/data/A/objlife-7907362.jsonl` | `73b1469d8005` | 1 |
| `objlife/data/A/snapshot-7907362.jsonl.gz` | `c743ee40b7a5` | 1 |
| `objlife/data/A/state.json` | `97d271f9408a` | 1 |
| `objlife/data/B/crosscheck-B.jsonl` | `a4d883d49319` | 9 |
| `objlife/data/B/objlife-7935917.jsonl` | `790130f79f98` | 1 |
| `objlife/data/B/snapshot-7935917.jsonl.gz` | `714333ac06e1` | 1 |
| `objlife/data/B/state.json` | `66fe72253d67` | 1 |
| `objlife/data/crosscheck-window.jsonl` | `45a4ce3468bf` | 200 |
| `payflow/data/snapA/snapshot-7685509.jsonl.gz` | `7abc3876f00e` | 1 |
| `payflow/data/snapA/state.json` | `40b07cc1988a` | 1 |
| `payflow/data/snapB/snapshot-7714380.jsonl.gz` | `069592823c0e` | 1 |
| `payflow/data/snapB/state.json` | `50e9613a7c31` | 1 |
| `skiplist/data/run-01/record.jsonl.gz` | `13ed215534a0` | 1554 |
| `state/report/report.json` | `e0a5feb0ab56` | 1 |
| `statehash/data/A/header.json` | `44c530a436bc` | 1 |
| `statehash/data/B/header.json` | `3f66b66d7607` | 1 |
| fresh point (own node == public RPC, 2026-12-18T13:30:12Z) | ledger 9013312 | 1 |
