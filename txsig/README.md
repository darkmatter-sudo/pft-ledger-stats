# txsig: transaction signature, authorization and tx-ID verifier

`hashverify/` proves that the transaction IDs in a ledger hash up to its `transaction_hash`, and
`valsig/` proves which validators signed each ledger. Neither looks inside a transaction: nothing
in this repo checked that a validated transaction is actually signed, or signed by a key the
account allowed. `txsig/` does that, independently of the server:

1. **parse** every `tx_blob` with its own binary codec (all serialized types postfiatd 1.0.9 uses,
   strict canonical field order, no trailing bytes);
2. **recompute the tx ID** `SHA-512Half("TXN\0" || tx_blob)` and require the server's hash list
   for the ledger to be exactly the recomputed multiset;
3. **rebuild the signing data** and **verify every signature**: single-signed
   `"STX\0" || tx without notSigning fields`, multi-signed per signer
   `"SMT\0" || same || signer AccountID`; Ed25519 (RFC 8032) and ECDSA secp256k1 over
   SHA-512-Half, pure Python (reused from `dunl/lib_dunl.py`);
4. **low-S**: every secp256k1 signature is classified low/high-S; high-S fails when
   `RequireFullyCanonicalSig` is enabled at the parent ledger (read from the recorded Amendments
   object) or the tx sets `tfFullyCanonicalSig`;
5. **authorization against the parent ledger**: derive the signer's AccountID
   (`RIPEMD-160(SHA-256(pubkey))`, own RIPEMD-160 because OpenSSL 3 dropped it) and compare it with
   the account's master key (`lsfDisableMaster`) or `RegularKey`; for multi-signed transactions,
   walk the account's `SignerList`: every signer listed, signers sorted and unique, each signer's
   key its master (or a phantom account) or its regular key, and the sum of weights >= quorum.
   `sfDelegate` is honoured as the authorizing account. State comes from the **parent** ledger
   (pinned by hash), overlaid in `TransactionIndex` order with the AccountRoot/SignerList changes
   of the transactions applied earlier in the same ledger, as postfiatd applies them.

It is read-only: the window recorder calls only `server_info`, `ledger` and `ledger_entry`.

## Files

| file | what |
|---|---|
| `lib_txsig.py` | codec, RIPEMD-160, addresses/keylets, signing data, signature + low-S checks, `AuthState` (parent state + intra-ledger overlay), `verify_tx` |
| `verify_txsig.py` | `--source URL --range A-B --record R.jsonl.gz` collects and verifies; `--offline R.jsonl.gz` re-verifies a record with no RPC; writes `txsig.csv`, `ledgers.csv`, `summary.json`, prints `FAIL ...` lines and `SUMMARY ... fails=N` |
| `controls.py` | negative controls on real records (see below); `CONTROLS n=.. ok=.. fails=0` |
| `report_txsig.py` | `REPORT.md` from one run directory (no typed numbers) |
| `run_txsig.sh` | stages `fixtures`, `window N`, `report N`, `checks` (prints every command) |
| `fresh_clone.sh` | anonymous clone at a pinned SHA: `sha256sum -c`, offline tests, offline re-verify of the committed record (byte-identical CSVs), controls |
| `standalone/` | throwaway standalone postfiatd (`standalone.sh up/down`, private ledger, RPC on 127.0.0.1 only) and `make_fixtures.py` |
| `data/window-N/` | a published window: `record.jsonl.gz`, `txsig.csv`, `ledgers.csv`, `summary.json`, `controls.txt`, `SHA256SUMS` |
| `logs/` | raw logs of the published runs |
| `../tests/test_txsig.py`, `../tests/fixtures/txsig/` | offline tests and fixtures |

## Fixtures: why a standalone ledger

On the testnet every account is master-key only: no regular keys, no SignerLists (see
`keyposture/`), and recent windows carry Ed25519 signatures only. Those paths still need real
signatures, so `standalone/make_fixtures.py` lets **postfiatd itself** build them on a private
standalone ledger (same image as the node, `-a`, no peers): it funds throwaway accounts from the
standalone genesis, sets regular keys and a SignerList (quorum 3, weights 1/2/1/1 incl. a phantom
signer), and submits Ed25519 and secp256k1 transactions signed by master keys, regular keys and
multi-signer sets, including a regular key and a SignerList set **earlier in the same ledger** and
a master-disabled account. Every signature is made by postfiatd (`submit`, `sign_for`, `sign`);
throwaway seeds stay in memory and are never written. The closed ledgers are recorded with the
same `verify_txsig.py --source` path as the testnet window. `manifest.json` lists the public keys,
addresses and the expected class/key type/authorization of each tx; the tests check them.

`unsubmitted.jsonl` holds 7 transactions that postfiatd signed but its own authorization would
refuse, each with the reasons txsig must give: another account's master key, a disabled master,
neither master nor regular key, multi-sign weight 2 < quorum 3, an unlisted signer, a listed
signer whose regular key was rotated out after signing, and multi-sign on an account without a
SignerList.

## Negative controls

`controls.py` first re-verifies every record clean (must pass), then mutates one thing at a time
and requires **exactly** the expected reason set:

| control | mutation | expected reasons |
|---|---|---|
| signature_altered (Ed25519, secp256k1, multi-signer) | one byte of a signature | `bad_signature`, `hash_mismatch` |
| body_altered_fee | Fee + 1 drop | `bad_signature`, `hash_mismatch` |
| key_altered | SigningPubKey = another account's real key | `bad_signature`, `hash_mismatch`, `key_not_authorized` |
| account_altered | Account = another recorded account | `bad_signature`, `hash_mismatch`, `key_not_authorized` |
| truncated_blob | last 5 bytes cut | `parse_error`, `hash_mismatch` |
| state_master_disabled | parent AccountRoot gets `lsfDisableMaster` | `master_disabled` |
| high_s_same_signature | secp256k1 `s -> n - s` (still a valid ECDSA signature) | `noncanonical_sig`, `hash_mismatch` |
| signer_weight_lowered | parent SignerList: one signer weight - 1 | `quorum_not_met` |
| quorum_raised | parent SignerList quorum + 10 | `quorum_not_met` |

It runs on the standalone fixtures and on the published testnet window record, plus the 7
unsubmitted transactions above.

## Run it

```bash
# from the repo root
bash txsig/run_txsig.sh checks          # pytest + ruff + shellcheck
bash txsig/run_txsig.sh window 1        # 500 validated ledgers ending 2 below the validated tip
bash txsig/run_txsig.sh report 1        # txsig/REPORT.md
bash txsig/run_txsig.sh fixtures        # rebuild the standalone fixtures (docker, sudo)

# offline re-verify of a published record, and the controls
python3 txsig/verify_txsig.py --offline txsig/data/window-1/record.jsonl.gz --out /tmp/txsig
python3 txsig/controls.py --standalone tests/fixtures/txsig/standalone.jsonl.gz \
    --unsubmitted tests/fixtures/txsig/unsubmitted.jsonl --window txsig/data/window-1/record.jsonl.gz
```

Exit codes of `verify_txsig.py`: 0 = every tx passed, 1 = any failure, 2 = RPC failure, 3 = bad
input. Failure reasons: `parse_error`, `hash_mismatch`, `bad_signature`, `missing_signature`,
`unknown_key_type`, `noncanonical_sig`, `account_missing`, `master_disabled`, `key_not_authorized`,
`signers_not_sorted`, `signer_is_account`, `no_signer_list`, `signer_not_in_list`,
`signer_key_not_authorized`, `signer_master_disabled`, `quorum_not_met`, `state_not_recorded`,
`meta_parse_error`; a ledger whose reported tx-hash list differs from the recomputed IDs is a
`check=tx_set` failure.

### Pruned state on a light node

A node with `online_delete` can list a ledger in `complete_ledgers` and still miss an old state
node for it: `ledger_entry` at that ledger answers `internal` and postfiatd logs
`NodeFamily:ERR Missing node in <seq>`. This happens for objects last modified before the node's
last rotation (the current ledger still has them). `--fallback URL` reads exactly those objects
from a second server **at the same parent ledger hash**; they are listed per ledger
(`state_fallback` in the record, `fallback` in `ledgers.csv`) and counted in the report. The
transactions themselves always come from the `--source` node.

## Published run

[`REPORT.md`](REPORT.md): window 1, 500 consecutive validated ledgers 8724544-8725043 from our own
node, 189 transactions, fails=0, 27/27 controls. Raw logs in [`logs/`](logs/):
`01-fixtures.log` (standalone fixtures rebuilt, all 27 submitted txs applied), `02-checks.log`
(pytest, ruff, shellcheck), `03-window.log` (record, verify, byte-identical offline re-verify,
controls, SHA256SUMS), `04-report.log`; the fresh public clone transcript is `05-fresh-clone.log`.

## Limits

* Authorization follows postfiatd's `checkSingleSign` (with `fixMasterKeyAsRegularKey`) and
  `checkMultiSign`. It does not evaluate `DelegateSet` permissions (none on the testnet), Batch
  inner-transaction authorization (reported as class `batch_inner`) or pseudo-transactions (class
  `pseudo`, must be unsigned).
* The signing rules were read from postfiatorg/postfiatd at 758fc05 (`sfields.macro`,
  `HashPrefix.h`, `Sign.h`, `STTx.cpp`, `Transactor.cpp`); the node runs 1.0.9.
