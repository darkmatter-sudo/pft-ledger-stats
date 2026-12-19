# memos: transaction Memo usage census, Post Fiat testnet (postfiatd)

Window: ledgers **9009501-9029500** (20000 validated ledgers, 2026-12-18T10:17:42Z to 2026-12-19T03:06:13Z), collected from the public RPC, every header chained to ledger 9029500 = `ED20E93B81088867FE05F53665195475F8DA42384D428463CB3C1924885D9528` as reported by the own node. Repo pin: `d1ff20001be299396390ededff333efee6a04943`. Built by `analyze_memos.py` from the committed `data/` files only; no MemoData is stored anywhere.

## Integrity checks

| check | result | detail |
|---|---|---|
| coverage | ok | ledgers=20000 expected=20000 missing=0 duplicate=0 outside=0 first_missing=[] first_dup=[] |
| chain | ok | links=19999 breaks=0 first=[] |
| anchor | ok | ledger=9029500 own=ED20E93B81088867FE05F53665195475F8DA42384D428463CB3C1924885D9528 collected=ED20E93B81088867FE05F53665195475F8DA42384D428463CB3C1924885D9528 preflight_match=True |
| headers | ok | ledgers_failing=0 first=[] |
| reconcile | ok | ledgers=20000 tx_rows=4749 header_tx_total=4749 mismatches=0 orphan_ledgers=0 first=[] |
| unique_tx | ok | duplicates=0 |
| memo_blob | ok | memo_txs_wellformed=77 not_in_blob=0 first=[] |
| no_memodata | ok | rows_with_extra_fields=0 first=[] |
| crosscheck | ok | rows=50 expected=50 memo=25 no_memo=25 seed=[20261219] second_differs=0 collected_not_in_tx_jsonl=0 first=[] |

## Headline numbers

- transactions: **4749** in 3753 of 20000 ledgers; senders: 42
- transactions with at least one memo: **77** (1.6214%), memos: 77, malformed: 0, memo senders: 1
- memo bytes: MemoData 7518 B, MemoType+MemoData+MemoFormat 8134 B, serialized Memos fields 8904 B
- storage share: serialized Memos = **1.0094%** of all tx_blob bytes (8904 / 882129), 0.2991% of tx_blob+meta bytes; memo-bearing transactions are 2.6417% of tx_blob bytes
- top memo sender: 100.0% of memo transactions
- per-1000-ledger memo-transaction share: 0.0% to 9.0253% over 20 buckets (`series.csv`)

## Transaction types (`by_type.csv`)

| type | txs | memo txs | memo share % | memos | Memos bytes | tx_blob bytes |
|---|---|---|---|---|---|---|
| Payment | 4184 | 77 | 1.8403 | 77 | 8904 | 770777 |
| NFTokenBurn | 301 | 0 | 0.0 | 0 | 0 | 55384 |
| NFTokenMint | 264 | 0 | 0.0 | 0 | 0 | 55968 |

## MemoType / MemoFormat labels (`labels.csv`)

A label is the decoded value when it is a short identifier; anything else is a class (`other:text`, `other:long-text`, `other:binary`, `empty`, `missing`, `malformed`).

| MemoType | MemoFormat | memos | share % | MemoData bytes | senders |
|---|---|---|---|---|---|
| pf.ptr | v4 | 77 | 100.0 | 7518 | 1 |

## Byte percentiles, nearest rank (`bytes.csv`)

| metric | n | p0 | p50 | p90 | p99 | p100 |
|---|---|---|---|---|---|---|
| memo_data_len_per_memo | 77 | 95 | 95 | 102 | 102 | 102 |
| memo_field_bytes_per_memo_tx | 77 | 103 | 103 | 110 | 110 | 110 |
| memos_ser_len_per_memo_tx | 77 | 113 | 113 | 120 | 120 | 120 |
| blob_len_memo_txs | 77 | 300 | 300 | 307 | 307 | 307 |
| blob_len_no_memo_txs | 4672 | 182 | 182 | 184 | 212 | 212 |

## Top 10 memo senders (`senders.csv`)

Account tokens are `sha256("memos-v1|" + address)[:12]`, recomputable for any known address.

| rank | account token | txs | memo txs | share of memo txs % | MemoData bytes | Memos bytes |
|---|---|---|---|---|---|---|
| 1 | 6adbbcc824d4 | 77 | 77 | 100.0 | 7518 | 8904 |
