# dirgraph: ledger directory graph integrity audit

Read-only, Python-stdlib-only audit of the Post Fiat testnet **directory graph** at one pinned validated
ledger. `statehash/` proves a state snapshot hashes to the ledger's `account_hash`; `objlife/` counts
objects. `dirgraph/` checks the structure that links them: directory keylets, page rings, membership
in both directions, and every account's `OwnerCount`.

## What is checked

| area | rule | violation reasons |
|---|---|---|
| keylets | AccountRoot index = SHA-512Half(0x0061 ‖ AccountID); owner dir root = SHA-512Half(0x004F ‖ Owner); book dir root = first 24 bytes of SHA-512Half(0x0042 ‖ pays cur ‖ gets cur ‖ pays issuer ‖ gets issuer [‖ DomainID]) + 8-byte ExchangeRate; NFT offer dir = SHA-512Half(0x0068/0x0069 ‖ NFTokenID); page n>0 = SHA-512Half(0x0064 ‖ root ‖ n) | `account_keylet_mismatch`, `dir_keylet_mismatch`, `dir_kind_unknown` |
| page ring | follow IndexNext from the root back to 0; each page exists, names the root, has IndexPrevious = previous page, ≤ 32 entries; root IndexPrevious = last page; no repeats; every non-root page reached | `page_missing`, `page_root_mismatch`, `prev_mismatch`, `root_prev_mismatch`, `ring_cycle`, `page_overfull`, `orphan_page`, `root_missing` |
| membership | every entry exists, once per directory; every back-pointer (OwnerNode, BookNode, LowNode, HighNode, DestinationNode, NFTokenOfferNode) names a page listing the object; every listed entry is claimed | `member_missing`, `duplicate_member`, `not_listed`, `node_mismatch`, `member_unclaimed`, `no_member_rule` |
| OwnerCount | OwnerCount = offers + NFT offers + NFT pages + reserve-flagged trust line sides (lsfLowReserve / lsfHighReserve) + one-unit owned objects; accounts below base + OwnerCount × increment are listed (informational) | `owner_count_mismatch`, `owner_count_unreconciled`, `owner_missing` |

Snapshot integrity (printed as `CHECK` lines): paged objects = unique objects = manifest count,
`state.jsonl` sha256 = manifest, account_hash recomputed from every object = pinned header = the public
RPC's header for the same index.

## Files

| file | role |
|---|---|
| `lib_dirgraph.py` | decoding (statehash codec + the node's `definitions.json`), keylets, the audit |
| `pack_dirgraph.py` | packs a `statehash/collect_statehash.py snapshot` into a committable, reproducible snapshot (gz with mtime 0, `pages.json`, `SHA256SUMS`) |
| `audit_dirgraph.py` | integrity checks + audit, writes `summary.json` and `violations.csv`; exit 0 iff clean |
| `controls_dirgraph.py` | 16 mutated-snapshot negative controls + an unmutated baseline; `--only NAME` prints target, object before/after, every violation row and both roots |
| `crosscheck_dirgraph.py` | re-fetches a seeded sample of ≥ 50 directories (every page) from the public RPC with `ledger_entry` at the pinned ledger hash, byte-compares |
| `report_dirgraph.py` | renders `REPORT.md` from the run files |
| `run_dirgraph.sh` | recorded live run, one log per step in `logs/` |
| `fresh_clone.sh` | anonymous fresh clone at a pin: `sha256sum -c`, tests, offline audit + controls re-run, byte-compare with the committed outputs |

Tests: `tests/test_dirgraph.py` (live-snapshot vectors from ledger 8733429 in
`tests/fixtures/dirgraph/`, hand-built fixture graphs, every control).

## Usage

```sh
python3 statehash/collect_statehash.py snapshot --out /tmp/s/raw --rate 1.0   # own node via docker exec
python3 dirgraph/pack_dirgraph.py /tmp/s/raw /tmp/s/snapshot
python3 dirgraph/audit_dirgraph.py /tmp/s/snapshot --out /tmp/s
python3 dirgraph/controls_dirgraph.py /tmp/s/snapshot [--only node_mismatch]
python3 dirgraph/crosscheck_dirgraph.py /tmp/s/snapshot --summary /tmp/s/summary.json --n 50
PY=python3 bash dirgraph/run_dirgraph.sh 1          # everything, recorded
```

Only read-only RPC is sent: `server_state`, `ledger`, `ledger_data` to the own node (1 request/s) and
`ledger`, `ledger_entry` to `https://rpc.testnet.postfiat.org/` (0.5 request/s). Nothing is signed or
submitted and no node configuration or container is changed.

## Limits

- Membership rules cover the object types present on testnet today plus the common owned types
  (Escrow, PayChannel, Check, Ticket, ...). An owned type without a rule is reported as
  `no_member_rule` / `owner_count_unreconciled`, never silently passed.
- Legacy multi-unit SignerList (2 + N) and Oracle reserve rules are not modelled (none exist on testnet).
- Page entry order (sorted owner pages) is not checked.
