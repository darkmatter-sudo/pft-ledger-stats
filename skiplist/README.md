# skiplist: verify the LedgerHashes skip lists against recomputed ledger hashes

Every validated Post Fiat (rippled-family) ledger carries, in its state tree, LedgerHashes objects
that list the hashes of earlier ledgers:

| object | keylet (object ID) | content in ledger N |
|---|---|---|
| recent list | `SHA-512Half(0x0073)` = `B4979A36…2AB0D66B` | hashes of ledgers N-len .. N-1, oldest first, len = min(256, N-1); `LastLedgerSequence` = N-1 |
| long page B | `SHA-512Half(0x0073 ‖ u32 B)`, B = seq >> 16 | one hash per flag ledger F (F % 256 = 0, F > 0, F >> 16 = B), oldest first; `LastLedgerSequence` = newest such F < N |

Nodes, `ledger_entry` clients and `LastLedgerSequence`-style lookups trust these lists. `hashverify/`
proves the header hash chain; `skiplist/` proves that the skip lists stored in the state agree
with it. For every entry the tool works out which ledger it must belong to, fetches that ledger's
header from the **same source**, recomputes the ledger hash from the header fields
(`hashverify/lib_hashverify.py`, nothing reported is trusted) and compares. It reads the same
objects from your own node and from the public RPC and compares them too.

Read-only: only `server_info`, `ledger_entry` and `ledger` are sent (allowlist in the code, tested).
Nothing is signed, submitted, restarted or reconfigured. At most 2 requests/s across both sources
together (`--gap 0.5`, smaller values are refused). Python 3 stdlib only.

## Findings and counts

| name | meaning |
|---|---|
| `OK` | entry = recomputed hash of its ledger on that source |
| `HASH_MISMATCH` | entry != recomputed hash, or that header's reported `ledger_hash` != its recomputed hash |
| `SEQ_RULE` | `LastLedgerSequence` / entry count break the rules in the table above, a long page is missing, or an OUT_OF_HISTORY entry lies inside the source's history |
| `DISAGREE` | the same object differs between the two sources (per differing entry) |
| `KEYLET` | the answer's object index != the derived keylet, wrong `LedgerEntryType`, or the answer is for another ledger |
| `OUT_OF_HISTORY` | not a finding: the entry's ledger is older than the source keeps. *Bounded*: every such ledger must lie below the source's history floor + 10 |

Exit 0 = no finding, 1 = any finding, 2 = RPC or usage error.

## Run it against any node

```sh
# from the repo root; LOCAL = your node's admin/public JSON-RPC, PUBLIC = a second, independent source
python3 skiplist/pft_skiplist.py recent --data skiplist/data/run-1 \
    --local http://127.0.0.1:5005 --public https://rpc.testnet.postfiat.org
python3 skiplist/pft_skiplist.py long --data skiplist/data/run-1      # same pin, reuses the record
python3 skiplist/pft_skiplist.py report --data skiplist/data/run-1 --out skiplist/REPORT.md
```

- `recent`: pins T = the newest ledger validated on both sources, then reads the recent list at 50
  ledgers sampled (seed `--seed`, default 20261129) from the two sources' history overlap plus at T.
- `long`: reads every long page 0 .. (T-1) >> 16 at T on both sources; each entry inside a source's
  history is checked against that source's header, the rest are counted as OUT_OF_HISTORY. A node
  with a short history (online_delete) checks few long-page entries; a full-history node checks all.
- `--data DIR/record.jsonl` is a resumable cache: re-run the same command after an interruption and
  it continues. Only two numbers per source are kept from `server_info` (history floor, validated
  ledger), so the record holds no host details.
- A ledger pruned by the node during the run (`lgrNotFound` and now below the floor) is recorded as
  pruned, counted as OUT_OF_HISTORY and shown in the report's *pruned during run* column.
- `--offline REC` answers everything from a record (`record.jsonl` or the committed `.gz`), with
  no network; `--tamper SPEC` (offline only) breaks one recorded answer first. These are the
  negative controls: `hash:SRC:OBJ`, `seq:SRC:OBJ`, `index:SRC:OBJ`, `disagree:SRC:OBJ`
  (OBJ = `recent:N` or `page:B`) and `header:SRC:SEQ`.

`run_skiplist.sh` wraps the stages used for the published run (`live N`, `tests`, `tamper N`,
`replay N`, `report N`).

## Files

| file | what |
|---|---|
| `pft_skiplist.py` | CLI: `recent`, `long`, `report`, `--offline`, `--tamper`; keylets, rules, checks, rate limiter, record |
| `report_skiplist.py` | REPORT.md from `recent.json` + `long.json` (deterministic) |
| `make_fixture_skiplist.py` | cuts `tests/fixtures/skiplist/record.jsonl` (real answers) out of a record |
| `mutants_skiplist.py` | mutation check: `tests/test_skiplist.py` must fail against each one-line mutant |
| `run_skiplist.sh` | recorded stages (prints every command) |
| `data/run-N/` | `record.jsonl.gz` (every answer, gzip -n), `recent.json`, `long.json` |
| `REPORT.md` | the published report; `replay N` must reproduce it byte for byte |
| `logs/` | raw logs of the published run (redacted, pubscan-clean) |
