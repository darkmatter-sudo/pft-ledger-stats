# roundtime: measured consensus-round timing on two hosts

Ledger `close_time` is rounded to the network's `close_time_resolution` (10 s on the Post Fiat
testnet) and bumped by 1 s when two ledgers round to the same value, so close_time intervals of
consecutive ledgers come out as 1, 1, 1, 7, 1, 1, 8 ... seconds even when every round takes ~3 s.
`roundtime/` replaces them with **measured** round times: the gap between two `ledgerClosed`
stream messages on the node's own loopback WebSocket, taken from the collector's monotonic clock,
recorded at the same time on a validator and its sentry.

Read-only and Python 3 stdlib only. The collector sends only the public commands
`subscribe` (ledger stream), `server_info`, `ledger_closed` and `ledger` (an allowlist,
`ALLOWED_COMMANDS` in `collect_roundtime.py`), at most one request per second per host
(`Limiter`, `MIN_GAP_S = 1.0`, counted send to send, the subscribe included: two requests per
~3 s ledger in practice). No postfiatd, configuration or Docker change: `run-collector.sh` enters
only the node container's network namespace (`nsenter -n`, then drops to an unprivileged user),
because the WebSocket port listens on the container's own loopback; nothing runs inside the
container (no `docker exec`). The root transient units run code deployed root-owned under
`/var/lib/pft-roundtime/run-N/code` on both hosts and `start` refuses to launch them unless
`runguard/check_runguard.py` passes (static + live, see [`../runguard/README.md`](../runguard/README.md)).

## Files

| file | what |
|---|---|
| `collect_roundtime.py` | recorder: ledger stream + `last_close` samples -> resumable NDJSON (`record.ndjson`) |
| `run-collector.sh` | runs the recorder in the container's network namespace as an unprivileged user |
| `run_host.sh` | one host's window: re-enters the recorder after a failure (resumes, keeps the window end) |
| `run_window.sh` | two-host window: `start N HOURS` / `finish N` (container IDs + StartedAt before/after, deploy of `git archive`, records, report, offline replay + `cmp`) |
| `lib_roundtime.py` | pure analysis functions (intervals, percentiles, slow rounds, correlations, mean-span check, cross-host) |
| `analyze_roundtime.py` | two records -> `REPORT.md` + `results.json`, offline, deterministic |
| `mutants_roundtime.py` | named mutation check of `tests/test_roundtime.py` |
| `REPORT.md`, `data/run-N/` | published window: both records (`*.ndjson.gz`), `results.json`, collector logs, container and deploy snapshots |
| `logs/` | raw recorded runs (window start/finish, tests + mutants, fresh clone) |

## Record

One JSON object per line; the event types and fields are listed at the top of
`collect_roundtime.py`. Per ledger: `li`, `lh` (hash), `ct` (close_time), `txn`, `fb`/`rb`
(fee/reserve base), `t` (UTC unix seconds) and `m` (`time.monotonic()`), both read when the frame
was complete, plus session `s` and connection `c`. After each ledger, one `lc` sample:
`server_info` (`last_close.converge_time_s`, `proposers`, `validation_quorum`, `server_state`,
validated seq), then `ledger_closed`.

**Association rule.** `last_close` describes the round that produced the node's last closed ledger.
A sample is used for ledger N only when `ledger_closed` *after* `server_info` still returns N
(`assoc` = `lcl == after`; the analysis re-checks the indices, not just the flag). The node can
validate N from other validators' validations before its own last closed ledger is N; those samples
are counted but not used (2 of 60 in the test fixture).

Gaps are logged as `gap` lines: `stream_skip` (same connection), `reconnect` (new connection),
`restart` (collector was down; the next session resumes the record and keeps the first window
end). A killed collector loses at most its torn last line, which is cut on restart.

## Analysis (REPORT.md)

- **Intervals** only between ledgers li-1 and li seen by the same session *and* connection
  (`dm` = monotonic arrival gap, `dct` = close_time gap). A missing ledger splits a run.
- **Percentiles**: nearest rank (`k = ceil(p * n / 100)`), so every value is an observed one.
- **Slow rounds**: `dm >= 1.5 x` that host's median; counts at 4 / 6 / 10 s too; slowest 10 per
  host with txn count and the associated converge_time / proposers; same-ledger agreement between
  hosts.
- **Correlations** (associated samples only): Pearson r of dm vs converge_time, dm vs txn count,
  converge_time vs proposers ("-" when a series is constant), and mean converge_time / txn of slow
  vs other rounds.
- **Mean-span check** per run: `|span(arrival) - span(close_time)| <= close_time_resolution + 2 s`
  (resolution read once per connection). Rounding moves each end by at most half the resolution,
  so the long-run mean of the rounded intervals must still match the measured mean; a run outside
  the tolerance fails the report.
- **Coverage**: ledgers per host, both / only one / neither inside the overlap, gaps by reason.
- **Cross-host**: arrival delta = sentry UTC arrival - validator UTC arrival for the same ledger.
  It includes the two hosts' clock offsets, which `run_window.sh` records (`chronyc tracking`,
  before and after) next to it. Hash disagreements on the same ledger fail the report.

`analyze_roundtime.py` has no network code; it names inputs by basename and prints no wall-clock
values, so the same records give byte-identical `REPORT.md` and `results.json`.

## Run

```sh
# both hosts, from the repo root on the validator (sentry = `ssh relay`), work tree clean:
bash roundtime/run_window.sh start 01 6 2>&1 | tee roundtime/logs/01-window-start.log
# ... six hours later
bash roundtime/run_window.sh finish 01 2>&1 | tee roundtime/logs/02-window-finish.log

# reproduce the report offline from the published records:
unshare -rn python3 -I roundtime/analyze_roundtime.py --a roundtime/data/run-01/validator.ndjson.gz \
  --b roundtime/data/run-01/sentry.ndjson.gz --report /tmp/REPORT.md --json /tmp/results.json
cmp roundtime/REPORT.md /tmp/REPORT.md

# tests, lint and mutants (recorded: bash roundtime/run_window.sh tests 01), or step by step:
python3 -m pytest -q tests/test_roundtime.py
ruff check roundtime tests/test_roundtime.py && shellcheck roundtime/*.sh
python3 roundtime/mutants_roundtime.py
```

The test fixtures (`tests/fixtures/roundtime/`) are a real simultaneous 3-minute capture of both
hosts (ledgers 8462991..8463050); negative cases remove or change single lines of them.
