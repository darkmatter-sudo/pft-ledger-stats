# memattr: what is postfiatd's memory growth made of?

The validator's postfiatd grows by roughly 150-185 MiB/day of cgroup memory between restarts
(seen by `pft-memtrend` and the `PFTMemoryGrowthToLimit` alert in postfiat-validator-installer).
memattr decides, per restart-bounded uptime epoch and per host (validator, sentry), whether that
growth is

- **TRACKED**: node state the server itself counts (`get_counts` object counts, exported as
  `pft_internals_objects`) grows enough to explain it,
- **FILE/KERNEL**: page cache or kernel memory charged to the container, not the process heap, or
- **UNTRACKED-HEAP**: anonymous memory grows and the counted objects cannot explain it (allocator
  retention/fragmentation or state that `get_counts` does not count),

and compares the validator with the sentry. It is strictly read-only toward postfiatd: no change,
stop, restart, config/image change and no `docker exec` on either host. Inputs are the loopback
Prometheus API and host-side reads of the container's cgroup files and of the postfiatd process'
`/proc/<pid>/smaps_rollup` and `/proc/<pid>/status`. Guidance in the report is recommendation-only;
memattr applies nothing to the hosts.

## Pre-declared rules (fixed before any analysis code or result exists)

Everything in this section is committed before `analyze_memattr.py` is written; the git history
of this file is the evidence. The analysis must apply these numbers unchanged.

### Inputs

| source | series | resolution |
|---|---|---|
| history (`data/history/`, `export_history.py`) | `pft_resources_memory_current_bytes`, `pft_resources_memory_stat_bytes{item=anon,file,kernel_stack,shmem,sock}`, `pft_internals_node_uptime_seconds`, `pft_internals_objects{type}`, `pft_internals_cache_size{cache}`, `pft_internals_db_bytes{db}`, `pft_statewatch_peers`, memory max | 300 s, earliest retained sample .. export time |
| live window (`data/live/run-N/`, `sample_live.sh`) | cgroup `memory.current`, `memory.max`, full `memory.stat`; `/proc/<pid>/smaps_rollup`; `/proc/<pid>/status` (Vm*/Rss*/Threads) | 300 s, 6 h, both hosts at the same time |

### Epochs

- A restart instant is `ts - uptime` of an uptime sample. Consecutive uptime samples whose restart
  instants differ by more than 600 s belong to different epochs.
- Where no uptime sample exists (before the internals exporter's first sample), a drop of
  `memory.current` by more than 30 % between consecutive samples also starts a new epoch.
- The first **6 h** after an epoch start are warm-up (ledger acquisition, cache fill) and are excluded
  from every fit. Samples whose epoch start is unknown (history begins inside an epoch) are used
  from the first sample on and the epoch is marked `start unknown`.
- The live window is one segment; if a host restarts during it, the window is split the same way and
  the report says so.

### Statistics

- Slopes are **Theil-Sen** (median of all pairwise slopes), in MiB/day. Above 400 points the fit
  uses every k-th sample, `k = ceil(n / 400)`, starting with the first, so the cost is bounded.
- Association is **Spearman's rho** (average ranks for ties) between the two aligned series
  (same timestamps only).

### Classification of one epoch (or live segment) of one host

Let `n` be the number of post-warm-up samples with `memory.current`.

1. `n < 144` (history; 12 h) or `n < 60` (live; 5 h) -> **INSUFFICIENT-DATA**.
2. `G` = slope of `memory.current`. `G < 24 MiB/day` (1 MiB/h) -> **NO-GROWTH**.
3. `FK` = slope of the file + kernel part: history `file + kernel_stack + sock`; live
   `file + kernel_stack + pagetables + slab + percpu + sock` (cgroup v2 `shmem` is already inside
   `file`). `FK >= 0.5 * G` -> **FILE/KERNEL**.
4. Otherwise the growth is anonymous. `A` = slope of `anon`. `T_hi(t)` = sum over object types of
   `count(t) * upper bound` (table below); `S_hi` = slope of `T_hi`; `rho` = Spearman(`anon`,
   `T_hi`). `S_hi >= 0.5 * A` **and** `rho >= 0.6` -> **TRACKED**.
5. Otherwise -> **UNTRACKED-HEAP**.

`S_lo` (same with lower bounds) and the per-type share of `S_hi` are reported, not used for the
class. Because every type is costed at its upper bound, a TRACKED verdict is the generous reading;
UNTRACKED-HEAP means even generous object sizes explain less than half of the anon slope or do not
move with it.

Validator vs sentry: the report states, for the latest epoch with a class other than
INSUFFICIENT-DATA on each host and for the live window, whether both hosts have the same class and
the ratio of their `A` slopes. Same class on both -> "not validator-specific"; different classes ->
"role-specific", naming each.

### Per-object byte bounds (bytes per counted object, allocator overhead included)

| type | lower | upper |
|---|---:|---:|
| `SHAMapInnerNode` | 200 | 1100 |
| `SHAMapAccountStateLeafNode`, `SHAMapTxLeafNode`, `SHAMapTxPlusMetaLeafNode` | 64 | 256 |
| `SHAMapItem` | 64 | 2048 |
| `STLedgerEntry`, `STTx`, `STObject` | 64 | 1024 |
| `STValidation` | 128 | 1024 |
| `Transaction` | 128 | 2048 |
| `AcceptedLedgerTx` | 256 | 4096 |
| `AcceptedLedger` | 256 | 16384 |
| `Ledger`, `InboundLedger` | 1024 | 65536 |
| `HashRouter::Entry` | 64 | 256 |
| `STAmount`, `STAccount`, `STBlob`, `STArray`, `STBitString<256>`, `STInteger<...>` | 16 | 128 |
| `Job` | 64 | 512 |
| `SHAMapNodeID` | 32 | 64 |
| any other type | 16 | 4096 |

A type that is absent from a sample (the exporter drops zero counts) counts as 0 in that sample.
`pft_internals_cache_size` entries are the same objects (tree nodes, ledgers) and are **not** added
again; they are reported as correlates only.

### Process vs cgroup (live window)

`smaps_rollup` `Anonymous` of the postfiatd process divided by cgroup `anon` is reported per sample
(min/median/max). Below 0.9 the report flags that other processes in the container hold anon memory.

## Files

| file | what |
|---|---|
| `export_history.py` | loopback Prometheus `query_range` export (5-min step, 1-day chunks), earliest retained sample .. export time, both containers; gzip CSV (`ts,container,label,value`, mtime 0) + `RANGE.json` + `SHA256SUMS`; instance/job labels dropped |
| `sample_live.sh` | one host's live window: every 300 s, `docker inspect` (Id, StartedAt, Pid; no exec), cgroup `memory.current`/`memory.max`/`memory.stat`, `/proc/<pid>/smaps_rollup` (without its address-range header line) and selected `/proc/<pid>/status` lines, appended raw to `samples.txt` as the data dir's owner (`setpriv`) |
| `run_window.sh` | two-host window: `start N HOURS [INTERVAL]` (containers before, root-owned `git archive` deploy to `/var/lib/pft-memattr/run-N/code` on both hosts, runguard static + live, sandboxed root transient units `memattr-window-N`, `systemctl show` sandbox lines, `pft-privesc audit` PASS PE-EXEC-OK while active) and `finish N` (raw samples copied with sha256 on both ends, containers after == before, every operator ntfy topic read back since the window start) |
| `analyze_memattr.py` | the rules above -> `REPORT.md` + `results.json` (deterministic) |
| `checks.sh` | recorded `tests` (pytest, ruff check/format on named .py files, shellcheck, mutants), `report N` (window object-count export, report, offline `unshare -rn` replay + `cmp`), `fresh SHA N` (anonymous public clone, offline pytest + report, `cmp` against the committed files) |
| `mutants_memattr.py` | 18 one-line mutants of the statistics, epoch, threshold, bound and parsing code; each must make `tests/test_memattr.py` fail |
| `data/history/` | the full-retention export (log 01) |
| `data/live/run-N/` | raw samples, collect logs, container IDs before/after, deploy sha256, `prom/` (object counts over the window) |
| `logs/` | recorded runs, numbered in order |

Test fixtures (`tests/fixtures/memattr/`): `history/` is `data/history/` cut to
2026-11-24T08:00Z..2026-11-26T08:00Z (same CSV format); `live/` is a real 3-sample, 60 s dry-run capture
of `sample_live.sh` on both hosts (2026-12-01T06:13Z).

## Run

```sh
# history export (needs the loopback Prometheus):
python3 -I memattr/export_history.py --out memattr/data/history
# two-host live window, 6 h at 300 s, then collect:
bash memattr/run_window.sh start 01 6 300
bash memattr/run_window.sh finish 01
# report + offline replay; tests; fresh public clone:
bash memattr/checks.sh report 01
bash memattr/checks.sh tests
bash memattr/checks.sh fresh <commit> 01
# report only, offline, from committed inputs:
python3 -I memattr/analyze_memattr.py --history memattr/data/history --live memattr/data/live/run-01 \
  --report memattr/REPORT.md --json memattr/results.json
```
