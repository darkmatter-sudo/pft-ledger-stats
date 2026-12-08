# dirgraph evidence map

Pinned code + run commit **P = `6b20087210578fd9139a3c9bd61aa6f70797c291`** (all file:line refs below are at P).
Recorded live run 1 at validated ledger 8733764 (`7DD6B315DC6A35E926F3052336228CD8A98F1221640889BE490D800A31092B1F`),
fails=0; fresh public clone of P, fails=0. Logs are in `dirgraph/logs/` (`run1-NN-*.log`).

| card clause | code (at P) | evidence (log:line) |
|---|---|---|
| 1. full marker-resumable `ledger_data` snapshot from own node via `docker exec`, ≤ 1 req/s | `run_dirgraph.sh:41` (`collect_statehash.py snapshot --rate 1.0`; resumable pages, docker exec transport from `acctflags/collect_flags.py`) | run1-01 L26 PIN, L27 FULL objects=5601 pages=3, L32 DONE rpc_calls=6 retries=0 |
| 1. pinned ledger, paged and unique counts | `audit_dirgraph.py:63` | run1-01 L51/L57/L63 (2048+2048+1505); run1-03 L3 pin, L4 paged=5601 unique=5601 rows=5601 manifest=5601 |
| 1. account_hash recomputation + public header cross-check | `audit_dirgraph.py:74`, `:79`; `lib_dirgraph.py:431` | run1-03 L6 recomputed == header CA11DFF0…4480, L7 public validated=True same ledger_hash/account_hash; run1-01 L38-42 sha256sum -c OK |
| 2. keylet recomputation | `lib_dirgraph.py:97-117` (account, owner dir, page, NFT dirs, book base), `:228` classify, `:254`, `:265` | run1-03 L13 by_kind book 3 / nft_buys 2 / nft_sells 40 / owner 6, L25 violations=0 |
| 2. doubly-linked page-ring checks | `lib_dirgraph.py:267-315` (walk, ring_cycle :274, prev :283, page_overfull :291, root_prev :301, orphan :315) | run1-03 L25; controls run1-04 L12-16 |
| 2. complete membership + duplicate detection | `lib_dirgraph.py:323` duplicate, `:326` missing, `:348` node_mismatch / not_listed, `:357` unclaimed | run1-03 L25; controls run1-04 L7-11 |
| 2. reserve-aware OwnerCount reconciliation | `lib_dirgraph.py:201-208` (reserve flags), `:383` mismatch, `:393` below-reserve list | run1-03 L16-17 owner_count_total=346 == computed=346; REPORT.md "OwnerCount reconciliation" (5 accounts 10-168 drops below reserve, investigated) |
| 2. counts + every violation row and object | `audit_dirgraph.py` writes `summary.json` + `violations.csv` | `data/live-1/violations.csv` (header only: 0 rows) |
| 3. pytest: live-snapshot vectors + fixture graphs | `tests/test_dirgraph.py:29-86` (live 8733429 vectors), `:208-234` fixture graphs | run1-02 L4 33 passed |
| 3. ≥ 8 mutated-snapshot controls, exact expected reason | `controls_dirgraph.py:238` (16 mutations + baseline), `tests/test_dirgraph.py:104`, `:111` | run1-04 L3-20 controls=17 ok=17; one `--only` detail block per control L21-183 |
| 4. live audit | `audit_dirgraph.py` | run1-03 L3-25 RESULT integrity_fail=0 violations=0 |
| 4. seeded ≥ 50 directories re-fetched from public RPC at the same ledger hash | `crosscheck_dirgraph.py:56` (seeded sample), `:67` (`ledger_entry` binary at pinned hash) | run1-05 L3 SAMPLE n=50 of 51, L54 RESULT sampled=50 matched=50 pages=51 |
| 4. REPORT.md: totals, page distributions, largest, cross-check, violation table | `report_dirgraph.py` | `dirgraph/REPORT.md`; run1-06 L3 |
| 5. README, .gitignore, ruff, shellcheck | `dirgraph/README.md`, `.gitignore` (`dirgraph/data/*/raw/`), `dirgraph/ruff.toml` | run1-02 L7 ruff version; ruff check/format and shellcheck clean before commit (see submission) |
| 5. committed raw logs | `dirgraph/logs/run1-01..07` | — |
| 5. fresh-clone test/control rerun | `fresh_clone.sh` | run1-07 L7 HEAD=P, L10-27 sha256sum -c OK, L34 33 passed, L61-64 cmp summary/violations, L83 controls=17 ok=17, L85-86 cmp controls.json, L87 fails=0 |
| 5. no node configuration or container change | read-only RPC allowlists (`acctflags/collect_flags.py` READ_ONLY; crosscheck `allow={"ledger_entry"}`) | run1-01 L20-23 + run1-06 L6/L24: health HEALTHY and pft-integrity PASS 325 unchanged before and after |
