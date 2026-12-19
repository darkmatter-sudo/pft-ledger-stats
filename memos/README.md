# memos: how much of the Post Fiat testnet ledger is transaction memos?

Any transaction can carry `Memos` (MemoType / MemoData / MemoFormat blobs), and every byte of them
is stored by every full-history node forever. Node operators sizing disks, and anyone deciding whether
memo-heavy traffic (task pointers, reward notes, application payloads) needs a fee or size policy, need
to know how common memos are, who sends them, what kinds there are and what share of transaction bytes
they take. No folder in this repo measured that: `rewardflow/` reads reward memos only, `txhygiene/`
counts memos per transaction without sizes or kinds.

`memos/` is a read-only census over a pinned, closed window of 20,000 consecutive validated ledgers. It
stores **no memo content**: MemoData is reduced to its length, MemoType / MemoFormat to a short label or
a class (rules below). Python 3 stdlib only.

## Result (window 9009501-9029500, 20,000 ledgers, 2026-12-18T10:17:42Z to 2026-12-19T03:06:13Z)

From `report/REPORT.md` (lines 21-26), every number computed by `analyze_memos.py` from the committed data:

- 4749 transactions in 3753 of 20000 ledgers, from 42 senders.
- **77 transactions (1.6214%) carry a memo**, one memo each, 0 malformed, all sent by **one** account.
- All 77 memos are `MemoType=pf.ptr`, `MemoFormat=v4`; MemoData is 95-102 bytes (p0-p100).
- Serialized `Memos` fields are 8904 B = **1.0094% of all transaction bytes** (`tx_blob`, 882129 B), or
  0.2991% of transaction + metadata bytes. Only `Payment` transactions carry memos (77 of 4184).
- Per 1000 ledgers the memo-transaction share ranges from 0.0% to 9.0253% (`report/series.csv`).

So on this testnet window memos are a small, single-purpose stream (`pf.ptr` pointers), about 1% of
transaction bytes; nothing suggests memo traffic currently drives ledger storage.

## Claim map (card step / verification clause -> evidence)

| claim | evidence |
|---|---|
| main pinned, bounds inside `complete_ledgers` | `logs/01-collect.log` L4 (PREFLIGHT ... inside=True closed=True), `data/window.json` (`pin`, `complete_ledgers`) |
| headers tied to the own node | `logs/01-collect.log` L5 (ANCHOR match=True), `logs/02-run.log` L66-67 (chain 19999 links, anchor ok) |
| expanded transactions, logged backoff retries | `collect_memos.py` + `lib_memos.py` `Rpc`; tests `test_rpc_retries_logged_then_succeeds`, `test_rpc_gives_up_after_retries`; this window needed none: `logs/01-collect.log` L27 (`retries=0`), so `data/retries.jsonl` is empty |
| JSONL has only lengths and labels | `lib_memos.py` `tx_row`; `logs/02-run.log` L72 (no_memodata ok); test `test_tx_row_has_no_memo_content`, `test_memodata_field_rejected` |
| REPORT.md + CSVs (adoption, types, labels, byte percentiles, storage share, top senders, per-1000-ledger series) | `report/REPORT.md`, `report/{by_type,labels,bytes,senders,series}.csv`, `report/summary.json` |
| 50 seeded transactions vs a second endpoint | `logs/02-run.log` L10 (SELECT seed=20261219 n=50, 25 memo + 25 no memo), L11 (second endpoint), L12-61 (50 `ok`), L62 (`checked=50 diffs=0`), L73 (offline re-compare ok) |
| every header tx count reconciled, 0 mismatches | `logs/02-run.log` L69 (`ledgers=20000 tx_rows=4749 header_tx_total=4749 mismatches=0`) |
| byte-identical offline rebuild under `unshare -rn` | `logs/02-run.log` L81 (only `lo`), L82 (network probe rc=6), L83 (offline-rebuild-ok), L88 + empty `diff -r` |
| pytest negative controls | `tests/test_memos.py`: labels L47/L51, missing/malformed memos L91/L98/L115, percentile boundaries L142/L151, reconciliation failures L291/L297/L304/L311; `logs/02-run.log` L93 (56 passed) |
| fresh public clone | `logs/03-fresh-clone.log` (committed in the commit after the pinned one; hashes, pytest, empty offline diff, MemoData scan) |
| deviations | (1) the "second endpoint" is the public WebSocket API `wss://ws.testnet.postfiat.org`; it reports the same `hostid` (MUFF) as the JSON-RPC endpoint (`logs/02-run.log` L11), so it is a second API and transport, not an independent server. The own node cannot serve the window (it keeps ~512-1024 ledgers), so the independent tie is the own-node anchor of the last ledger plus the parent-hash chain over all 20,000 headers. (2) `data/retries.jsonl` was created empty after the collection: the collector only appends on a failed attempt and there were none (L27). |

## Files

| file | what it does |
|---|---|
| `lib_memos.py` | privacy-safe row builder (`tx_row`, `label`, `parse_memos`), exact size of the serialized `Memos` field, nearest-rank `percentile`, persistent-connection JSON-RPC client with logged exponential backoff |
| `collect_memos.py` | the collector (module docstring has the full contract): preflight (window inside `complete_ledgers` and closed; own-node anchor of the last ledger), then per ledger a JSON `ledger` read (+ a binary read when the ledger has transactions) with `hash_ok`/`root_ok`/`ids_ok` checks and per-transaction `memos_in_blob`; resumable, fsynced, retries in `data/retries.jsonl` and `RETRY` log lines |
| `crosscheck_memos.py` | 50 seeded transactions (25 with memos, 25 without) re-read from a second endpoint (`wss://ws.testnet.postfiat.org`, stdlib WebSocket client, JSON + binary `tx`) and rebuilt with the same code; every field must match |
| `analyze_memos.py` | offline: integrity checks (coverage, parent-hash chain, anchor, header flags, per-ledger reconciliation, unique tx, memos-in-blob, no MemoData keys, cross-check re-comparison), then `REPORT.md`, `summary.json` and the CSVs; deterministic output |
| `run_collect.sh` | the recorded collection (prints code commit + clean-tree check, then the collector) |
| `run_memos.sh` | the recorded post-collection run: cross-check -> analysis -> offline rebuild inside `unshare -rn` + `diff -r` -> pytest -> ruff -> shellcheck -> `SHA256SUMS`; ends `RESULT fails=N` |
| `fresh_clone.sh` | anonymous clone of a published commit: `sha256sum -c`, pytest, offline rebuild in `unshare -rn` + `diff -r`, MemoData key scan of the committed data, headline lines of `REPORT.md` with line numbers; ends `CLONE_RESULT fails=N` |
| `data/` | `window.json` (window, pins, preflight, anchor), `ledgers.jsonl` (one row per ledger), `tx.jsonl` (one row per transaction), `crosscheck.jsonl`, `retries.jsonl` |
| `report/` | `REPORT.md`, `summary.json`, `by_type.csv`, `labels.csv`, `bytes.csv`, `senders.csv`, `series.csv` |
| `logs/` | `01-collect.log`, `02-run.log`, `03-fresh-clone.log` |

Tests: `tests/test_memos.py` (56 tests: label decoding incl. free text never returned, missing and malformed
memos in 7 shapes, exact Memos serialization incl. 2-byte length prefix, nearest-rank percentile boundaries
and out-of-range, a synthetic ledger chain with real tx-tree roots end to end, negative controls for every
analyzer check (missing tx row, header count mismatch, tx-ID digest, orphan row, duplicate tx, missing and
duplicate ledger, chain break, anchor mismatch, header flag, memo not in blob, a MemoData key), resume
after a torn line, RPC retry/backoff/fatal/give-up, seeded selection, cross-check re-comparison ignoring the
file's own `equal` flag).

## Fields

`tx.jsonl`: `ledger_index`, `tx_index`, `hash`, `type`, `result`, `account` (token), `fee` (drops),
`memo_count`, `memos` = list of `{type_label, type_len, format_label, format_len, data_len}` (bytes; `null`
when the field is absent or not hex), `memo_malformed`, `blob_len` / `meta_len` (bytes of the
serialized transaction / metadata), `memos_ser_len` (bytes of the serialized `Memos` field) and
`memos_in_blob` (that exact serialization occurs in the transaction's `tx_blob`; `null` without memos).

`ledgers.jsonl`: `ledger_index`, `ledger_hash`, `parent_hash`, `close_time`, `tx_count` (JSON answer),
`tree_count` (transactions in the tx tree rebuilt from the binary answer, whose root equals the header's
`transaction_hash`), `hash_ok`, `root_ok`, `ids_ok`, `binary_fetched`, `txids_sha256`.

## Privacy rules

- MemoData: length only. No memo value is written to any file or log.
- MemoType / MemoFormat: kept as the label only when the decoded bytes are an identifier
  (`[A-Za-z0-9][A-Za-z0-9._+/:=-]{0,47}`, e.g. `pf.ptr`, `text/plain`); otherwise a class:
  `other:text` (printable, <= 48 bytes), `other:long-text`, `other:binary`, `empty`, `missing`, `malformed`.
- Accounts: `sha256("memos-v1|" + address)[:12]`. Not a secret (the ledger is public and anyone can
  compute the token of a known address); it keeps address lists out of the published files.
- The analyzer's `no_memodata` check fails on any row key outside the documented ones, and the
  fresh-clone script counts `MemoData` in every committed data file (must be 0).

## Method

- Window: ledgers 9009501-9029500, chosen at preflight inside the public RPC's `complete_ledgers`
  (8950054-9029672) and below its validated ledger (9029672), against main `d1ff20001be2`.
- Collection: public JSON-RPC `https://rpc.testnet.postfiat.org/`, one request at a time, >= 0.5 s apart.
- Every header of the window is tied to the own node: the own node's validated hash of ledger 9029500
  equalled the public one at preflight (`window.json` `anchor`), and the analyzer checks the parent-hash
  chain over all 20,000 ledgers. Each header's `transaction_hash` is rebuilt from the transaction blobs, so
  `tree_count` is the number of transactions the header commits to; the JSON rows must match it per ledger.
- Storage share = serialized `Memos` bytes / serialized transaction bytes (`tx_blob`), also against
  `tx_blob` + metadata. Memo bytes inside the `Memos` field include field headers and length prefixes.
- Percentiles: nearest rank (`p0` = min, `p100` = max).

## Limits

- One window of about 17 hours; memo usage on a testnet changes with whatever applications are active.
- Accounts are tokens, not addresses; one sender made every memo, which this census does not name.
- Storage share counts transaction bytes, not node database overhead (SHAMap nodes, indexes, history
  shards), so it is the memo share of the transaction payload, not of disk use.

## Reproduce

```bash
PY=python3 bash memos/run_collect.sh 9009501 9029500 d1ff20001be299396390ededff333efee6a04943 | tee collect.log
PY=.venv/bin/python bash memos/run_memos.sh | tee run.log
PY=.venv/bin/python bash memos/fresh_clone.sh <published-sha> | tee clone.log
```

The public RPC keeps about 3 days of history, so the collection can only be repeated while the window is
inside its `complete_ledgers`. The analysis, the offline rebuild and the fresh-clone check need no network.
