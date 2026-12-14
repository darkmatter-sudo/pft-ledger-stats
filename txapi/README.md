# txapi: account-history API audit (account_tx paging and tx lookups)

Read-only, Python-stdlib-only check of whether the account-history APIs that explorers, wallets and
indexers depend on return exactly what the validated ledgers contain: `account_tx` with `marker` paging
(limits 1, 7 and 200, forward and backward, bounded by `ledger_index_min`/`ledger_index_max`) and `tx`
lookups, on two servers: the operator's own Post Fiat testnet node and the public testnet RPC. Several
reports in this repo read `account_tx`; this gives them a measured correctness baseline.

Results: [REPORT.md](REPORT.md).

## Runs

- `live-1` (code `3ccc897`, data and logs in `data/live-1/`, `logs/run1-*.log`): account_tx clean except
  RANGE, but 48 of 240 own-node `tx` lookups were reported as META `differs: tx`. Cause: a harness defect.
  Under load the own node adds `"warning": "load"` to the `tx` result, which is flat, so the key sat next to
  the transaction fields and was hashed into `tx_sha`. `metaproof_live1.py` re-fetched each of the 48
  transactions from the public RPC and showed that public == truth and public + `warning: "load"` == the
  recorded own-node `tx_sha` for 48/48, with every meta equal (`logs/live1-metaproof.log`). `warning` is now a
  server key (excluded from `tx_sha`, recorded per lookup and per account_tx page, counted in REPORT.md),
  with a unit test.
- `live-2` (code `87ecd56`, data and logs in `data/live-2/`, `logs/run2-*.log`, fails=0): window
  8901903-8903902, 56 accounts, 759 expected pairs; account_tx 0 MISSING/EXTRA/DUPLICATE/ORDER/MARKER/META
  on both servers at limits 1/7/200 in both directions, 240+240 `tx` lookups 0 MISSING/META (39 own-node
  responses carried `warning`, counted), RANGE 2922 (ledger_index_min not applied, below). REPORT.md is
  generated from this run.

## Method

1. **Plan** (`collect_txapi.py plan`): read the own node's `server_definitions` (AccountID field names)
   and `complete_ledgers`; choose a window of 2000 consecutive ledgers starting just after the current
   validated ledger, cut into 8 segments of 250; pick the sample with a published seed
   (`random.Random(seed)`): accounts affected in the 400 ledgers before the window ("active-before")
   plus accounts from one `ledger_data type=account` page with no transaction there ("quiet", controls
   for EXTRA rows). Everything is written to `plan.json` before any history query runs.
2. **Ground truth** (`collect_txapi.py run`): a forward scan of every ledger in the window on the own
   node (`ledger`, transactions + expand), checked ledger by ledger: `validated` is true and each
   `parent_hash` equals the previous `ledger_hash`. For each transaction the accounts `account_tx` must
   list it under are derived the way postfiatd indexes them, `TxMeta::getAffectedAccounts`
   (`src/libxrpl/protocol/TxMeta.cpp:142-210` at `postfiatorg/postfiatd@0085a1ff885d6a446369cf73a4430f75af22be55`):
   every AccountID field of each affected node's NewFields (CreatedNode) or FinalFields (Modified/Deleted),
   the issuer of LowLimit/HighLimit/TakerPays/TakerGets and the issuer inside an MPTokenIssuanceID.
3. **Collection**: as soon as a segment's last ledger is scanned, every sampled account is paged over
   that segment with limits 1, 7, 200, forward and backward, sending `ledger_index_min`/`ledger_index_max`
   = the segment bounds and following `marker`, and 30 seeded transactions of the segment are looked up
   with `tx`, first on the own node, then on the public RPC. Before the first query of a segment on a
   server, `complete_ledgers` is read and recorded (`segments.jsonl`); a segment outside it stops the run.
   Because postfiatd does not apply `ledger_index_min` (next section), a run is shaped so it never pages
   through an account's whole history:
   - **backward**: pages down from `ledger_index_max` and stops after the first page that holds a row below
     the segment (`stop below_min`, a client-side cut);
   - **forward**: the plain first page starts at the account's oldest retained row. If it holds rows below
     the segment it is kept as a probe (evidence for RANGE, not part of the sequence) and the run restarts
     with `marker` = the account's first truth row in the segment, then follows markers to the end
     (`stop end`). A marker must name an existing (ledger, TransactionIndex) row of the account: the node
     skips rows until it meets it (`Node.cpp:1137-1146`), so a window-edge marker cannot be made up.
     Accounts with no truth row in the segment keep only the probe (`stop no_truth_rows`).
4. **Reconciliation** (`reconcile_txapi.py`): each paging run is compared with the truth rows of that
   account and range.

| class | meaning |
|---|---|
| `MISSING` | a truth transaction of the account in [min, max] that the paged result never returned (or `tx` returned an error) |
| `EXTRA` | a returned row that is not a truth transaction of that account and range |
| `DUPLICATE` | the same hash returned more than once across the pages of one run |
| `ORDER` | rows not in (ledger_index, TransactionIndex) ascending (forward) / descending (backward) order |
| `MARKER` | a page longer than its limit, a repeated marker, a marker that is not the next returned row's (ledger, TransactionIndex), a short page that still carries a marker, an error page, or a run left with an open marker by the page guard (`stop guard`) |
| `META` | signed tx fields, the whole meta, ledger_index, TransactionIndex or `validated` differ from the truth |
| `RANGE` | rows outside the requested [ledger_index_min, ledger_index_max] (one finding per run and side, with the count), or echoed bounds that differ from the request |

"Signed tx fields" = the transaction JSON without the keys the server adds (`hash`, `ctid`, `date`,
`inLedger`, `ledger_index`, `meta`/`metaData`, `validated`, `status`); both it and the meta are compared
as sha256 of canonical JSON (`lib_txapi.py`, `tx_sha`/`meta_sha`). The meta comparison leaves out the
synthetic keys that `tx` and `account_tx` add and `ledger` does not: `nftoken_id`, `nftoken_ids`, `offer_id`
(`insertNFTSyntheticInJson`) and `mpt_issuance_id` (`insertMPTokenIssuanceID`), called at `Tx.cpp:273-274`
and `AccountTx.cpp:351-352`. `delivered_amount` is added by all three handlers and is compared.

`--negative` plants three defects into copies of one real limit-1 forward run (a dropped row, a row
repeated at a page boundary, two swapped rows) and fails unless each is reported as MISSING, DUPLICATE
and ORDER and the unplanted run is clean.

## ledger_index_min is not applied by postfiatd

`src/xrpld/rpc/handlers/AccountTx.cpp:233` at the pinned SHA passes `/*result.ledgerRange.min*/ 1` as the
lower bound of the database page query (`postfiatorg/postfiatd` commit
`25b5b453fdd441e45f060922455cc41f0d810ac1`, "force all account tx retrieval"); the response still echoes
the requested `ledger_index_min`. A client that trusts the echoed bounds gets rows from before its range,
and a forward page starts at the account's oldest retained transaction instead of at the range. The audit
counts these rows as RANGE (one finding per run, with the row count and the lowest ledger) and does all
other checks on the rows inside the requested range. `ledger_index_max` is applied as documented.

## Why segments

The own node runs the light image with `[node_db] online_delete=512`: it keeps only ~512-1024 ledgers
(25-50 minutes), so 2000 consecutive ledgers are never inside its `complete_ledgers` at one time. The
window is therefore read segment by segment while each segment is inside both servers' history; both
servers get identical per-segment bounds, so their tables are directly comparable. Own-node work has
priority over public work (one request at a time) so a segment is read long before it is pruned.

## Limits and load

| server | rate | hard cap (all HTTP requests incl. retries) |
|---|---|---|
| own node (loopback, public methods) | 5 req/s | 30000 |
| public testnet RPC | 1 req/s | 9000 |

Retries (tooBusy, slowDown, internal, network errors) back off 2, 4, 8, 16, 32 s and are logged as
`RETRY` lines and counted per method in `requests.json`. Only public read methods are used: `server_info`,
`server_definitions`, `ledger`, `ledger_data`, `account_tx`, `tx`. Nothing is signed or submitted.

## Rerun

```sh
# live run (needs a synced own node on 127.0.0.1:5005; ~2 h for 2000 ledgers):
PY=.venv/bin/python bash txapi/run_txapi.sh <run-number> [seed]
# short rehearsal of the same wrapper (not a recorded result): PLAN_ARGS overrides the plan defaults
PLAN_ARGS="--length 60 --seg 30 --accounts 10 --quiet 2" PY=.venv/bin/python bash txapi/run_txapi.sh dry1
# offline re-check of committed data from a fresh public clone:
PY=python3 bash txapi/fresh_clone.sh <commit-sha> <run-number>
# pieces:
python3 txapi/collect_txapi.py plan --out DIR --seed S [--length 2000 --seg 250 --accounts 56]
python3 txapi/collect_txapi.py run DIR            # resumable: re-run the same command after a stop
python3 txapi/reconcile_txapi.py DIR --json DIR/reconcile.json
python3 txapi/reconcile_txapi.py DIR --negative
python3 txapi/report_txapi.py DIR --out txapi/REPORT.md --name live-N
python3 -m pytest -q tests/test_txapi.py
```

Collection files are append-only JSONL, flushed and fsync'd per record; a torn last line from a crash is
dropped on restart and the interrupted paging run is redone as a new `attempt` (only the attempt with a
`done` record is reconciled). The request cap covers every invocation of a run (`requests.json`).

## Files

| file | content |
|---|---|
| `lib_txapi.py` | RPC client (rate, cap, retries, counts), JSONL, affected-accounts rule, per-run reconciliation |
| `collect_txapi.py` | `plan` and `run` (truth scan, paging, lookups) |
| `reconcile_txapi.py` | findings, tables, input-integrity checks, `--negative` |
| `report_txapi.py` | REPORT.md (deterministic) |
| `run_txapi.sh` / `fresh_clone.sh` | recorded live run / offline fresh-clone check |
| `data/live-N/` | `plan.json`, `truth.jsonl`, `pages.jsonl`, `lookups.jsonl`, `segments.jsonl`, `requests.json`, `reconcile.json`, `SHA256SUMS` |
| `logs/` | recorded run and fresh-clone logs (UTC) |
| `../tests/test_txapi.py` | offline unit tests (one control per class) |
