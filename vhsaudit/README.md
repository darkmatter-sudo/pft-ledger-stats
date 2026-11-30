# vhsaudit: independent recomputation of the public VHS `agreement_1h` scores

The Post Fiat testnet Validator History Service (VHS) publishes, for every validator it knows,
an hourly agreement score (`agreement_1h`: `missed`, `total`, `score`), a `unl` flag, the current
`signing_key` and the last ledger it saw the validator validate (`current_index`, `ledger_hash`) at
`https://vhs.testnet.postfiat.org/v1/network/validators`. `vhsaudit/` checks those numbers against
what **your own node** saw: it records the node's validation and ledger streams for one window, polls
VHS every 10 minutes, and classifies every (poll, validator) row as `match`, `within-tolerance`,
`mismatch` or `not-observed`.

Read-only, Python 3 stdlib only (matplotlib only for the optional chart). No postfiatd, configuration
or Docker change and no `docker exec`: the recorder connects to the node's **public** WebSocket port
on loopback (`wss://127.0.0.1:6005/`, self-signed certificate, loopback IP literals only, see
`wsclient.py`) and sends only `subscribe` (`ledger`, `validations`, `manifests` streams),
`server_info` and `manifest` (`ALLOWED_COMMANDS` in `collect_vhsaudit.py`), at most one request per
second. VHS gets at most 73 GETs per window (one every 600 s, never retried); the published VL
mirror is fetched three times (first, middle and last poll).

## Files

| file | what |
|---|---|
| `collect_vhsaudit.py` | recorder: streams + VHS/VL bodies (byte for byte, SHA-256) -> resumable `record.ndjson`; `verify-bodies` re-checks every stored body |
| `wsclient.py` | minimal ws/wss client (same as `roundwatch/wsclient.py` in postfiat-validator-installer, line-wrapped) |
| `run_host.sh` | re-enters the recorder after a failure (resumes the record, keeps the schedule) |
| `run_window.sh` | `start N` (container ID/StartedAt + clock, root-owned deploy of `git archive HEAD`, transient unit as `nobody`), `status N`, `finish N` (pack data, SHA256SUMS, container unchanged) |
| `lib_vhsaudit.py` | pure functions: record loading, coverage, blind intervals, VHS-style bucket, calculation-time ranges, alignment, classification |
| `analyze_vhsaudit.py` | record + bodies -> `REPORT.md`, `rows.csv`, `validators.csv`, `results.json`, chart; offline and deterministic |
| `report_vhsaudit.py` | report text, results JSON, verdict, chart |
| `rederive_vhsaudit.py` | independent brute-force recount of the five hand-derivation rows from the raw record |
| `measure_allowance.py` | per poll, the smallest calculation-time widening that gives a bucket of exactly the VHS `total` (derives the allowance) |
| `allowance_table.py` | the same search as a per-poll table: VHS `total`, our bucket size(s) at 0 s, widening needed and the matching piece |
| `data/run-N/` | published window: `record.ndjson.gz`, `vhs/poll-NNN.json`, `vl/vl-NNN.json`, `collect.log`, `SHA256SUMS`, container/deploy snapshots |
| `report/` | `REPORT.md`, CSVs, `results.json`, `chart.png` of the published window |
| `logs/` | raw logs of the recorded run, tests, lint, analysis and re-derivation |

Tests: `tests/test_vhsaudit_collect.py` (collector) and `tests/test_vhsaudit_lib.py` (synthetic
window math, classification, end-to-end CLI, byte-identical rerun, independent recount).

## Record

One JSON object per line; event types and fields are listed at the top of `collect_vhsaudit.py`.
Per validation: key id (mapped to the signing and master key by a `key` line of the same session),
ledger index, first 16 hex characters of the ledger hash, `full`, receipt time `t` (UTC unix
seconds, read when the frame was complete). Per validated ledger: index, full hash, close time,
`validated_ledgers`, receipt time. Gaps in the ledger stream are logged as `gap` lines
(`stream_skip` on the same connection, `reconnect`, `restart` after the collector was down); a missed
poll is a `vhs_skip` line. A killed collector loses at most its torn last line, cut on restart.

The stream recording starts 130 minutes before poll 0: the bucket a poll reports can have been
calculated up to an hour before the poll and covers the hour before that.

## How VHS computes `agreement_1h`

From postfiatorg/validator-history-service at `d301c4ce78e109f1771d4429e17876a97e2654f3`:

- `src/connection-manager/agreement.ts:30` `AGREEMENT_INTERVAL = 60 * 60 * 1000`: one calculation per hour.
- `agreement.ts:257` stores each validation by signing key and ledger hash with its receipt time.
- `chains.ts:110-112`: at a calculation, a ledger hash enters the bucket when it is more than 10 s
  old (first seen) and has validations from more than one signing key; older hashes are dropped
  either way, so each hash is considered once. `chains.ts:218` keeps one hash per ledger index.
- `chains.ts:141` clears the bucket after each calculation; `agreement.ts:229` `reported_at`.
- `agreement.ts:339` `missed = bucket hashes the signing key has not validated`; validators absent
  from every chain get `missed = total` (`agreement.ts:224`).
- `src/api/routes/v1/utils.ts:17-25`: `total = missed + validated`, `score = validated / total` (5 decimals).

So the bucket reported after a calculation at time C is: hashes first seen in
(C - 3610 s, C - 10 s] with more than one signing key, one per index, and a validator's `missed` is
the number of those hashes for which its validation had not been received by C.

## Recomputation and tolerance

1. **Bucket candidates.** From our record: every validated hash with validations from more than one
   signing key, first-seen time = our earliest receipt of any validation for it, one hash per index
   (earliest seen), exactly as above.
2. **Calculation time.** VHS does not publish C. Between two polls whose answers differ, one
   calculation happened: C is in (request time of the earlier poll, answer time of the later one].
   All such brackets must share one phase modulo 3600 s (checked and reported); their intersection
   narrows every bracket. The bucket already present at poll 0 is the one calculated 3600 s before
   the first observed change.
3. **Alignment by bucket size only.** Inside the bracket, the feasible times are those at which our
   bucket has exactly the VHS `total` ledgers. This uses the one number all validators share and no
   per-validator value, so it cannot tune a validator's result. The chosen C is the median feasible
   time; `match` = our (`total`, `missed`) equal VHS's there.
4. **Tolerance.** VHS's node connections see a validation a little earlier or later than ours, which
   can move a ledger across the 10 s age cut or move a late validation across C. The tolerance family
   is every bucket piece from the first to the last feasible time widened by an allowance of 2 s on
   each side, keeping pieces whose size is within +-1 of the VHS `total`; `within-tolerance` = VHS
   `missed` lies in [min, max] of our `missed` over that family. The same allowance widens a poll's
   calculation-time range when no time inside it gives a bucket of exactly the VHS `total`.
   The report shows the counts for 0, 2 and 5 s so the choice is visible.

   **Deriving the allowance.** The range a poll gives for C is about 1.05 s wide after the phase
   intersection (step 2), and the edge of a bucket moves whenever a ledger's first-seen time crosses
   C - 10 s or C - 3610 s. If VHS saw a ledger's first validation d seconds before or after our node,
   its bucket edge sits d seconds from ours, so the allowance must cover the largest first-seen offset
   between the two observers. `measure_allowance.py` measures the offset the data actually needs: per
   poll, the smallest widening of the range for which our bucket size equals the VHS `total` (bucket
   size only, no per-validator value). In run-01, 68 of 73 polls need none and 5 polls (26-30, one
   bucket) need 0.119 s (`logs/05-allowance.log`). 2 s is the allowance used: about 17 times the
   largest measured need and below the 3.03 s mean ledger interval of run-01 (16914 validated
   ledgers received over 51176 s), so the tolerance family moves a bucket edge by about one ledger on
   each side (and only pieces within +-1 of the VHS `total` are kept).
5. **not-observed.** The poll failed or was skipped, or the bucket window (earliest feasible time
   - 3610 s to the latest) overlaps a blind interval of our recorder (disconnect, restart,
   stream skip) or lies outside the recording.

Every (poll, validator) row gets exactly one class; the report checks that the class counts sum to
the number of polls times listed validators (a failed poll counts the previous poll's list).

Cross-checks: `unl` flag vs the master keys in the VL mirror; `signing_key` vs the node's `manifest`
answer and vs the master -> signing key pairs in the validation stream; `current_index` +
`ledger_hash` vs our record of that validation and our validated hash at that index.

## Run

```sh
# from the repo root, work tree clean
bash vhsaudit/run_window.sh start 01 2>&1 | tee vhsaudit/logs/01-window-start.log
bash vhsaudit/run_window.sh status 01             # any time
# ~14 h 13 min later (130 min lead-in + 72 x 10 min + 3 min)
bash vhsaudit/run_window.sh finish 01 2>&1 | tee vhsaudit/logs/01-window-finish.log
.venv/bin/python -I vhsaudit/analyze_vhsaudit.py --data vhsaudit/data/run-01 \
  --report vhsaudit/report/REPORT.md --out vhsaudit/report --chart vhsaudit/report/chart.png
python3 -I vhsaudit/rederive_vhsaudit.py --data vhsaudit/data/run-01 --results vhsaudit/report/results.json
python3 -I vhsaudit/measure_allowance.py vhsaudit/data/run-01
python3 -I vhsaudit/allowance_table.py vhsaudit/data/run-01 26 27 28 29 30
```

Tests and lint: `.venv/bin/python -m pytest -q tests/test_vhsaudit_collect.py tests/test_vhsaudit_lib.py`,
`.venv/bin/python -m ruff check vhsaudit tests/test_vhsaudit_*.py`, `shellcheck vhsaudit/*.sh`.
