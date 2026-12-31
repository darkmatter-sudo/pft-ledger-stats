# pubhorizon report: public history horizon 2026-12-30T01:20Z .. 2026-12-31T01:20Z

Which ledger analyses in this repository can a reader still recheck through public RPC
(`https://rpc.testnet.postfiat.org`)? Measured over 24 hours, read-only, Python stdlib only. Every number below
is printed by a committed script from committed data; `bash pubhorizon/reproduce.sh` rebuilds the summary and the
map offline and compares them byte-for-byte. How to read the classes: [README.md](README.md).

## Results

| | value | source |
|---|---|---|
| samples (10-min slots, 0 h .. 24 h) | 145 of 145, 0 missed, 0 failed, 0 retries (public and own node) | `report/horizon-summary.md` |
| public advertised history | always 1 segment; floor changed once: 9250054 (43 samples, to 08:20Z) -> 9300054 (102 samples, from 08:30Z) | `report/horizon-summary.md` |
| public history depth | 50041 .. 99841 ledgers (about 42 .. 84 h at 19.85 ledgers/min) | `report/horizon-summary.md` |
| own node history | 517 .. 1022 ledgers, floor moved in steps of 512 (56 floor changes) | `report/horizon-summary.md` |
| own vs public tip | 0 in 84 slots, own 1 behind in 61 slots; same validated_seq in 85 slots, hash agrees in 85, disagrees in 0 | `report/horizon-summary.md` |
| build / state | 1.0.9 and `full` in all 145 samples of both endpoints | `report/horizon-summary.md` |
| horizon used for the map | last public sample (slot 144, 2026-12-31T01:20:00Z): `9300054-9370144` | `report/map.md` |
| report folders | 39: PUBLIC_RECHECKABLE 0, PARTIAL 1, COMMITTED_DATA_ONLY 34, NO_LEDGER_REFS 4 | `report/map.md` |
| hash spot-checks | 3 of 3 MATCH (pubhorizon ledgers 9341565, 9355057, 9370144) | `data/spotchecks.jsonl` |

What this means for a reader:

- **Every earlier ledger analysis in this repository (34 folders) can now only be rechecked against its committed
  data.** Their highest cited ledger is 9029500, about 270,000 ledgers below the public floor 9300054. Use each
  folder's committed data and its `reproduce.sh` / offline mode; `reprocheck/` re-runs those offline.
- The public endpoint keeps about 42 to 84 hours of history. It drops it in large steps (one step of 50,000
  ledgers in these 24 h), not ledger by ledger, so a ledger cited today stays publicly recheckable for roughly
  42 to 84 hours and then disappears together with the 50,000 ledgers around it.
- An ordinary full node such as ours keeps only 512-1022 ledgers (about 25-50 minutes); it is no substitute for the
  public endpoint when rechecking history.
- `pubhorizon` itself is PARTIAL: 263 of its 264 distinct cited ledgers are public, the one that is not is the old
  public floor 9250054 that the early samples cite. Its references are 290 `validated_seq` values (JSON regex) and
  290 lower bounds of `complete_ledgers` (SINGLE regex) from 145 samples x 2 endpoints. The other numbers in the
  samples (tips, `floor`, `tip`, `segments`) are listed as `bare` in `map.json` (265 for this folder), as documented
  in the README.

## Edge and gap probes

| pass | code | when | result | file |
|---|---|---|---|---|
| mid-window | `d3e702d7` | 2026-12-30T13:09Z | old floor 9250054: F-1, F, F+1 and all 20 scanned ledgers `lgrNotFound` (already pruned, about 4.7 h after the floor moved between the 08:20Z and 08:30Z samples); new floor 9300054: F-1, F **and F+1** `lgrNotFound`, while the scan of 9300054/9300055 at 13:09:54-56Z and the tx-bearing ledger 9300055 were `present`; 50/50 random gap samples present | `data/probes-mid.jsonl` |
| re-probe of 9300054 | `d3e702d7` | 13:11-13:12Z (3 passes) | F-1 `lgrNotFound` x3; F, F+1 `present` x3 each; same ledger hashes | `data/probes-reprobe.jsonl` |
| final (after window) | `333b6fde` | 2026-12-31T01:20-01:27Z | old floor 9250054: F-1, F, F+1 and 20 scanned ledgers `lgrNotFound`, every in-range miss re-asked 2 more times, all `lgrNotFound`; floor 9300054: F-1 `lgrNotFound`, F and F+1 `present`, first tx-bearing ledger at or above F = 9300055 (1 tx); 50/50 gap samples in `[9300054, 9370144]` present | `data/probes.jsonl` |

Findings:

1. The advertised floor is exact: F-1 is `lgrNotFound` and F is served, in every pass after 13:09Z.
2. An advertised in-range ledger can answer `lgrNotFound` transiently (9300054 and 9300055 at 13:09:50-52Z, served
   at 13:09:54-56Z with the same hashes as in every later pass). A recheck script must therefore re-ask an in-range `lgrNotFound` before calling a ledger missing.
   `probe_edges.py` does this since `692c7d6` (bounded re-asks, every answer kept as its own row; test and mutant M5).
3. No gaps: 100 of 100 random samples of the advertised range were served (50 mid-window, 50 final).
4. A floor that has moved is gone completely: nothing between the old and the new floor is served.

## Method (short)

- `collect_horizon.py` ran as the transient unit `pubhorizon-window` (`Restart=on-failure`) from
  2026-12-30T01:20:00Z to 2026-12-31T01:20:00Z: one public `server_info` per 10-minute slot (retry/backoff
  2/4/8/16 s, every failed attempt kept) and one parallel `server_info` to our own node.
- `probe_edges.py` sends one `ledger` request per second; `map_reports.py` pauses 1 s between spot-check requests.
  The whole bundle sent 145 public `server_info` and 123 + 79 + 18 + 3 public `ledger` requests (probe files and
  spot-checks). Nothing was submitted and no node was changed.
- `map_reports.py` reads every report listed in `reprocheck/manifest.tsv` plus this folder, applies the documented
  regexes and `overrides.json`, and classifies each folder against the last public sample.

## History

The mid-window probe (13:09Z) used `d3e702d7`, before in-range re-asks existed; its transient `lgrNotFound` on
the new floor led to the re-probe (13:11Z) and to the re-ask change in `692c7d6`. The final probe and all
committed reports use `333b6fde`. The collector code that ran the window (`a7edcf0c`) is byte-identical to the
collector at `333b6fde` (sha256 in `logs/07-results.log` and `logs/01-window.log`).

## Logs

| log | what |
|---|---|
| `logs/01-window.log` | the 24 h collector run: one line per slot (145), start/end lines |
| `logs/03-probe-mid.log` | mid-window probe pass (`data/probes-mid.jsonl`) |
| `logs/04-reprobe.log` | three re-probes of floor 9300054 (`data/probes-reprobe.jsonl`) |
| `logs/06-probe-final.log` | final probe pass after the window (`data/probes.jsonl`) |
| `logs/07-results.log` | data copied into the repo, summary, online map with the 3 hash spot-checks |
| `logs/09-verify.log` | unit tests (29), `mutants.sh` (M1-M5 killed, control passes), shellcheck, `reproduce.sh` (byte-identical), unit journal, count checks |

`SHA256SUMS` covers every file of this folder except itself. The first verification run (log 08, not published)
ended `fails=1` only because its own count check also counted the class-summary row of `map.md` (35 instead of
34 folder rows); the check was fixed and the otherwise unchanged run was repeated as log 09.
