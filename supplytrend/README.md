# supplytrend: native-PFT distribution trend from verified full-state snapshots

This repo already holds about twenty full state snapshots of the Post Fiat testnet (every ledger object
at one validated ledger), each taken by a different tool between 2026-10-24 and 2026-12-15. The public
RPC keeps only a few days of history, so these snapshots are the only way to see how native PFT is
spread across accounts over two months. `supplytrend/` collects them at a pinned commit, adds one
fresh snapshot from the own node, **verifies each one before use**, and turns the verified ones into a
supply and distribution time series.

It is read-only and Python-stdlib-only (the chart needs matplotlib). The only network access was the
one-off fresh snapshot ([`logs/01-fresh-snapshot.log`](logs/01-fresh-snapshot.log): 6 read-only calls to
the own node, 1 `ledger` call to the public RPC). Everything else reads committed files and git blobs
and is rebuilt byte-identically offline.

## Results (recorded run 02, [`logs/02-run.log`](logs/02-run.log), report [`report/REPORT.md`](report/REPORT.md))

- **21 snapshots found** at base pin `b838c1da` (20 committed + 1 fresh), 0 duplicates, 0 conflicts, 0
  skipped by rule (L32). **20 verified, 1 excluded** (L205): 7741387
  (`growth/data/snapA/`) has no second committed header record at the pin, so its header cannot be
  confirmed and it is left out (L102-103). Its supply still reconciles; the rule is applied anyway.
- **Supply reconciles to the drop in all 21 snapshots** (21 `supply ok ... diff=0` CHECK lines); all
  6 binary snapshots rebuild their SHAMap root to the header's account_hash (e.g. fresh 9234234,
  L198, L201). No snapshot holds native PFT in Escrow or PayChannel objects (escrow=0, paychan=0 in
  every row), so total_coins equals the sum of account balances.
- Span **2026-10-24 to 2026-12-26** (ledger 7429722 -> 9234234, L208, L227): accounts **4,331 ->
  5,281** (+950 created, 0 deleted, summed from the delta rows); **5.795012 PFT burned** (sum of the
  19 delta_burned values = first minus last total_coins); reserve-locked PFT **44,009.999768 ->
  53,471.999780**, all accounts at the same reserve settings (10 PFT base, 2 PFT per owned object).
- Concentration barely moves: one account holds **97.0%** of all native PFT in every snapshot, top-10
  share 0.994839 -> 0.994832, Gini 0.999685 -> 0.999741, HHI 9409.842 at both ends. The new accounts
  land almost all in the 10-100 PFT band (3,996 -> 4,942 accounts), which is why Gini rises slightly
  while the top shares stay flat.
- Cross-tool check: the 7570042 -> 7598607 delta burns **98,456 drops** (L210), the same value
  acctchurn reconciled from per-transaction fees in that 24 h window (see `burntrend/README.md`).

## How a snapshot is verified

| check | rule | applies to |
|---|---|---|
| decode | every object parses; row count equals the collector's own count (`objects_paged`, or MANIFEST rows + sha256 of state.jsonl) | all |
| supply | header `total_coins` == sum(AccountRoot.Balance) + native Escrow.Amount + sum(PayChannel.Amount - Balance), **to the drop** | all |
| header_hash | SHA-512Half("LWR\0" + 118-byte header) == ledger_hash | binary |
| header_fields | the binary header carries the stated ledger index, total_coins and account_hash | binary |
| shamap_root | the state SHAMap rebuilt from the rows (statehash/lib_statehash.py) == account_hash | binary |
| header | every other committed record of the same ledger at the pin agrees on ledger_hash (and total_coins / close_time when present), plus the public-RPC header recorded at capture for binary snapshots; needs >= 1 agreeing record and 0 disagreeing | all |

A snapshot that fails any check is **EXCLUDED**: it is listed with the failing check in REPORT.md and
`data/verify.json` and never enters the trend. Header records are searched in every tracked
`*.json`, `*.jsonl`, `*.csv` (+ `.gz`) at the pin outside `burntrend/` (built from these same
snapshots), `supplytrend/`, `reviews/` and the snapshot's own files; paths naming a negative control,
mutant or tamper drill are skipped by rule.

Copies of one ledger index are grouped by the inventory: copies that agree on header and decoded
content are duplicates (one kept: binary before json, then first path); copies that disagree are a
conflict and every copy of that index is excluded.

## Metrics (per verified snapshot, `report/trend.csv`)

| column | meaning |
|---|---|
| total_coins | header value (equal to the reconciled sum) |
| accounts, account_held | AccountRoot objects and the sum of their balances |
| escrow_held, paychan_held | drops held by native Escrow and by PayChannel (Amount - Balance) |
| reserve_base, reserve_inc, reserve_locked | reserve settings from the snapshot's own FeeSettings object; sum over accounts of min(Balance, base + inc x OwnerCount) |
| circulating | account_held - reserve_locked (spendable balances) |
| gini, hhi | over account balances; HHI on percent shares (0..10000) |
| top1/top10/top100_share | share of account_held held by the N largest accounts |
| median_balance | median account balance (drops) |
| band_LO_HI_accounts / _drops | accounts and drops with LO <= balance < HI whole PFT |
| delta_* | change from the previous verified snapshot: burned drops, accounts created / deleted (by address) and their balances, changed accounts, sum of absolute balance changes, Gini and top-10 change |

All amounts are exact integers in drops (total_coins is above 2^53, so nothing passes through a
float before the final ratios).

## Files

| file | what it does |
|---|---|
| `lib_supplytrend.py` | decodes both snapshot formats into one holdings record (binary blobs via `statehash/lib_statehash.py` + the node's definitions.json), base58 addresses, metrics, deltas |
| `inventory_supplytrend.py` | finds and hashes every committed snapshot in git blobs at the pin, adds the fresh one, groups by ledger index (duplicates / conflicts) -> `data/inventory.json` |
| `verify_supplytrend.py` | the checks above -> `data/verify.json` (VERIFIED / EXCLUDED with reason) |
| `analyze_supplytrend.py` | metrics and deltas over the verified snapshots -> `report/trend.csv`, `report/metrics.json`, `report/REPORT.md`, `report/trend.png` |
| `mutants_supplytrend.py` | 13 single-site mutants, each must be caught by `tests/test_supplytrend.py` |
| `run_supplytrend.sh` | recorded offline run: inventory -> verify -> analyze -> tests, ruff, shellcheck -> mutants -> SHA256SUMS |
| `fresh_clone.sh` | anonymous clone at a pin, `sha256sum -c`, tests, ruff, then an offline rebuild of every artifact inside `unshare -cn` and `cmp` against the committed files |
| `data/fresh-9234234/` | the fresh binary snapshot (statehash format: header.json, public-header.json, MANIFEST.json, state.jsonl.gz) |

## Reproduce

```sh
git clone https://github.com/darkmatter-sudo/pft-ledger-stats && cd pft-ledger-stats
PY=python3 bash supplytrend/run_supplytrend.sh b838c1da6f3eaf78600fd0e1a5395d87409483df   # PY needs pytest + matplotlib
PY=python3 bash supplytrend/fresh_clone.sh <commit> b838c1da6f3eaf78600fd0e1a5395d87409483df
```

The fresh snapshot was taken once with the existing collector at the base commit:
`python3 statehash/collect_statehash.py snapshot --out <dir>` (read-only `server_state`, `ledger` and
`ledger_data` on the own node, one public `ledger` call).

## Tests

`tests/test_supplytrend.py`: known-answer metrics (hand-computed Gini 0.25, HHI 3000, reserve-locked
46 PFT, band edges), address and native-amount decoding, the real binary fixture
`tests/fixtures/dirgraph/8733429` (supply and root), and tamper negative controls for every check:
one drop added to a balance, a channel balance changed, a disagreeing ledger_hash or total_coins
record, no second record, a flipped byte in a binary object (root fails, supply still ok), a changed
binary header byte, a disagreeing public header, a dropped row against MANIFEST, plus inventory
duplicate / conflict / control-path rules and a byte-identical analyzer rebuild.
