# exitattr: attributing brief full -> not full -> full drops

`PFTNodeBriefFullExit` pages when `pft_statewatch_full_exits_total` (from
[statewatch](https://github.com/darkmatter-sudo/postfiat-validator-installer/tree/main/statewatch): full
transitions minus 1 while full) rises while the node is back in `full` within 10 minutes. `exitattr` explains every
such increment on a validator + sentry pair over the Prometheus retention window. It is read-only. It changes
nothing on either node, so container `StartedAt` and `pft-integrity` stay as they were before the run.

Result: [REPORT.md](REPORT.md).

## Files

| File | What it does |
|---|---|
| `collect_exitattr.py` | Collector. Prometheus queries are limited to an allowlist of 14 metric names (`METRICS`) and the two container names. Node logs come from `docker logs --timestamps --since --until` (the sentry's through `ssh relay`), filtered to state/warning lines and redacted (IPs, node/validator keys, account addresses). Windows that start before the oldest retained log line are written as `log_missing`, with the reason. |
| `lib_exitattr.py` | Counter samples -> runs (split on a value change or a gap over 60 s) -> exit events. Reset-aware: after a restart the counter starts at 0 again. Also does the counter-to-event reconciliation and picks the seeded control windows. |
| `analyze_exitattr.py` | Per-window features and the threshold classifier (see below). Re-derives `windows.json` from `counter_runs.csv` and requires the two to match. |
| `report_exitattr.py` | Writes `data/results.json`, `REPORT.md`, `charts/*.svg` and the shuffled-time baseline. Output is deterministic, so a rebuild is byte-identical. |
| `run_exitattr.sh` | Recorded runs. Host checks (StartedAt, integrity on both hosts, count of operator ntfy messages) + collector + checksums + redaction grep. Writes `logs/NN-*.log`. |
| `checks.sh` | Offline: `sha256sum -c`, ruff, shellcheck, pytest (unit tests, synthetic I/O-stall control, shuffled-time control, committed-data reconciliation), and a byte-identical rebuild diff. |
| `fresh_clone.sh` | Clones the public repo at a given commit and runs `checks.sh`. |
| `data/raw/` | Committed redacted inputs: `meta.json`, `counter_runs.csv`, `windows.json`, `slices.jsonl`, `logs.jsonl`. Checksums are in `data/SHA256SUMS`. |

## Method

- **Events.** Each increment of the counter between two consecutive runs is one exit. A counter that drops (process
  restart) adds the new value. The exit happened between the two statewatch runs that bracket the first scrape
  that shows it (`lo`, `hi`, about 60 s apart). Raw scrape times are rounded to whole seconds, so the scrape at `t`
  is read at the next 15 s step.
- **Controls.** Ten per exit, seeded (`exitattr-v1:<event id>`). Each one is on the same node, at least 30 min from
  any exit, reset or scrape gap on either node, at least 15 min from every other control, and has its whole metric
  slice inside one constant counter run. Controls go through the same feature and rule code as the exits.
- **Features.**
  - Not-full seconds in the bracket.
  - Peers drop against the 10-min median, and peer disconnects in the 5 min before the exit.
  - Maximum `io_latency_ms`.
  - Container PSI (I/O full, CPU some) as a share of the resources bracket, plus CPU cores used and CFS throttling.
  - Cross-host distance to the other node's nearest exit.
  - From the log: the `STATE->` exit time and how long until `STATE->full` again; the longest `LoadMonitor` job
    run/wait in the 60 s before the exit; the slowest SQLite `checkoutDb` / `getLedgerByHash` line; and
    `switchedLedger`.
- **Rules**, evaluated in order; the first one that fires is the class:
  1. network-wide
  2. io-stall
  3. cpu-pressure
  4. peer-loss
  5. otherwise unattributed, with each value against its threshold and the log signature.

  A threshold is `max(fixed floor, p95 of that node's controls)`. The floors are in `FLOOR` in
  `analyze_exitattr.py`. The network-wide rule has no control rate (controls sit away from every exit), so its
  baseline is a shuffled-time control: 1000 seeded circular shifts of the sentry's exits.

## Run

```bash
# recorded collection (validator host: Prometheus on 127.0.0.1:9090, `ssh relay` to the sentry, sudo docker)
bash exitattr/run_exitattr.sh collect 01 2026-11-24T00:00:00Z 2026-12-09T16:45:00Z
# offline: analysis, report and charts from the committed inputs
python3 exitattr/report_exitattr.py --data exitattr/data --out exitattr
# offline checks (byte-identical rebuild) and the fresh public clone
bash exitattr/checks.sh
bash exitattr/fresh_clone.sh <commit>
```

## Limits

- Prometheus keeps 15 days, so the window is the retention window at collection time. The inputs are committed
  because older exits fall out of retention afterwards.
- The node logs are `json-file` with 10 x 100 MB rotation, which covers about 2 days on the validator. Older exits
  have no log features, and their class rests on metrics alone.
- The statewatch, resources and PSI samples are 1 per minute. A stall of a few seconds inside a minute only shows
  up in PSI if the container's tasks were actually waiting on CPU, I/O or memory.
