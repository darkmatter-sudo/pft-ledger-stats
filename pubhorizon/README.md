# pubhorizon — which ledger analyses can a reader still recheck through public RPC?

Every report in this repository cites ledger indexes. A reader can recheck such a claim against the
network only while the public RPC endpoint still holds those ledgers. Testnet nodes keep a limited,
rotating history, so an analysis that was publicly recheckable when it was published may later be
recheckable only against the data committed next to it. pubhorizon measures the public history horizon
over 24 hours, probes its edges, and classifies every committed report by how much of it is still
inside that horizon.

Results of the 24 h window 2026-12-30T01:20Z .. 2026-12-31T01:20Z, the edge/gap probes and the per-folder map:
[REPORT.md](REPORT.md).

All scripts are read-only and use the Python 3 standard library only. They send `server_info` and
`ledger` requests to the public endpoint (default `https://rpc.testnet.postfiat.org`) one at a time,
and `server_info` to your own node. They submit nothing and change nothing on any node.

| script | role |
|---|---|
| `collect_horizon.py` | 24 h window: one public `server_info` every 10 min (fixed slots, retry/backoff 2/4/8/16 s, every failed attempt kept) plus one parallel `server_info` to your own node; JSONL with parsed segments, floor, tip, build, state |
| `probe_edges.py` | for each distinct public floor F: `ledger` F-1 / F / F+1, the first transaction-bearing ledger at or above F (fetched with transactions), and a seeded random sample of the advertised range for gaps; an `lgrNotFound` at or above F is re-asked up to `--reask` (default 2) times, every answer kept as its own row |
| `map_reports.py` | finds the ledger references in every committed report (documented regexes + `overrides.json`), classifies each folder, and hash-spot-checks up to 3 ledgers per recheckable folder; `--offline` re-derives everything from the stored spot-check file |
| `summarize_horizon.py` | deterministic per-endpoint summary of the window (floors, floor changes, segments, tips, close rate, retries, own vs public tip and hash agreement) |
| `mutants.sh` | five named mutants (M1-M5), each must be killed by a named unit test; the unmutated copy must pass |
| `reproduce.sh` | offline: unit tests, then rebuilds `report/horizon-summary.*` and `report/map.*` and compares them byte-for-byte with the committed files |

## Reading the classification

`report/map.md` gives one row per folder. A range counts as public only if every ledger in it lies
inside one advertised segment of the last successful public sample.

| class | meaning for a reader |
|---|---|
| `PUBLIC_RECHECKABLE` | every cited ledger is still served by public RPC: fetch it and compare |
| `PARTIAL` | some cited ledgers are still public; the rest can only be rechecked against the folder's committed data |
| `COMMITTED_DATA_ONLY` | none of the cited ledgers is public any more: use the folder's committed data and its `reproduce.sh` / offline mode |
| `NO_LEDGER_REFS` | the report cites no ledger index (endpoint, domain, memory or exit studies); the horizon does not affect it |

The classification is a snapshot of the horizon at the time of the last sample. The public floor moves,
so a `PUBLIC_RECHECKABLE` folder becomes `PARTIAL` and then `COMMITTED_DATA_ONLY` as its ledgers age out.
Re-run `map_reports.py` (online) to get the current state. Hash spot-checks report `MATCH`, `MISMATCH`
or the RPC error for the lowest, middle and highest ledger that a folder pairs with a ledger hash in its
committed JSON/JSONL sources.

Regex limits: numbers below 1,000,000 next to "ledger(s)" are treated as counts or dates and dropped
(counted as `small`). Every bare 7-digit number that no regex attributed is listed per folder as
`bare` in `map.json`; genuine misses are added in `overrides.json` with the source line they come from.

## Run it

```bash
cd pft-ledger-stats

# 24 h window (145 slots, 0 h .. 24 h; the collector exits after the last slot); run it as a transient
# unit with Restart=on-failure so a crash resumes at the next unrecorded slot
sudo systemd-run --unit pubhorizon-window -p User="$(id -un)" -p Restart=on-failure \
  python3 -u -I "$PWD/pubhorizon/collect_horizon.py" \
  --out "$PWD/pubhorizon/data/horizon.jsonl" --start 2026-12-30T01:20:00Z
#   --own URL      your node's admin JSON-RPC (default http://127.0.0.1:5005/)
#   --public URL   public endpoint (default https://rpc.testnet.postfiat.org)

# edge and gap probes (one request per second)
python3 -u pubhorizon/probe_edges.py --horizon pubhorizon/data/horizon.jsonl \
  --out pubhorizon/data/probes.jsonl --seed 20261230

# summary and report map (online writes the spot-check file; --offline re-derives from it)
python3 -I pubhorizon/summarize_horizon.py --horizon pubhorizon/data/horizon.jsonl --out pubhorizon/report
python3 -u pubhorizon/map_reports.py --horizon pubhorizon/data/horizon.jsonl \
  --spot-file pubhorizon/data/spotchecks.jsonl --out pubhorizon/report

# tests, mutants, lint, offline reproduction (no network)
python3 -I -m unittest discover -s pubhorizon/tests
bash pubhorizon/mutants.sh
shellcheck pubhorizon/*.sh
bash pubhorizon/reproduce.sh
```

`reproduce.sh` and `mutants.sh` print one `CHECK` line per step and end with `RESULT fails=N`; they
exit 0 only when N is 0, and 2 when an input file or tool is missing.
