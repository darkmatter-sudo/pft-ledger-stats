# txsig: transaction signature, authorization and tx-ID verification

Run `window-1` over **500 consecutive validated ledgers** 8724544–8725043 of the Post Fiat testnet, read from our own node.

- First ledger 8724544: hash `8D812F2B2B9B4F78CA831FC1DFF8F8AD40390E4FBE453DF588FF4F4602CA31E6`
- Last ledger 8725043: hash `51EC68AF1D425C21B4735C3477D2FE4E6B837A10639D3FCBDCB5C5D28F3864CF`
- Consecutive: True; ledgers with transactions: 106; reported-vs-recomputed tx-ID set mismatches: 0
- RPC calls: 1689, retries: 0
- Parent-state objects our node could not serve (`internal` = pruned state node) and read from the public RPC at the same parent ledger hash: 0 (ledgers: none; public calls: 0)
- `RequireFullyCanonicalSig` enabled at the parent ledger (recorded Amendments object): 500 of 500 ledgers

## Totals

| measure | value |
|---|---:|
| transactions | 189 |
| passed (signature + authorization + tx ID) | 189 |
| failed | 0 |
| signatures verified (single = 1, multi = one per signer) | 189 |
| secp256k1 signatures with low S | 0 |
| non-canonical (high-S) secp256k1 signatures | 0 |
| **fails** | **0** |

### By signing class

| class | count |
|---|---:|
| single | 189 |

### By key type

| key type | count |
|---|---:|
| ed25519 | 189 |

### Authorization (parent-ledger state)

| authorized by | count |
|---|---:|
| master | 189 |

| state read from | count |
|---|---:|
| parent | 183 |
| intra_ledger | 6 |

### Transaction types

| type | count |
|---|---:|
| Payment | 152 |
| NFTokenBurn | 21 |
| NFTokenMint | 16 |

## Failures

None: every transaction in the window passed every check (fails=0).

## Negative controls

Real recorded transactions/state mutated one way at a time, plus postfiatd-signed transactions that its own authorization would refuse (standalone fixtures). Each must fail with exactly the expected reasons.

| control | expected | got | result |
|---|---|---|---|
| standalone:ed25519:signature_altered | bad_signature,hash_mismatch | bad_signature,hash_mismatch | ok |
| standalone:ed25519:body_altered_fee | bad_signature,hash_mismatch | bad_signature,hash_mismatch | ok |
| standalone:ed25519:key_altered | bad_signature,hash_mismatch,key_not_authorized | bad_signature,hash_mismatch,key_not_authorized | ok |
| standalone:ed25519:account_altered | bad_signature,hash_mismatch,key_not_authorized | bad_signature,hash_mismatch,key_not_authorized | ok |
| standalone:ed25519:truncated_blob | hash_mismatch,parse_error | hash_mismatch,parse_error | ok |
| standalone:ed25519:state_master_disabled | master_disabled | master_disabled | ok |
| standalone:secp256k1:signature_altered | bad_signature,hash_mismatch | bad_signature,hash_mismatch | ok |
| standalone:secp256k1:body_altered_fee | bad_signature,hash_mismatch | bad_signature,hash_mismatch | ok |
| standalone:secp256k1:key_altered | bad_signature,hash_mismatch,key_not_authorized | bad_signature,hash_mismatch,key_not_authorized | ok |
| standalone:secp256k1:truncated_blob | hash_mismatch,parse_error | hash_mismatch,parse_error | ok |
| standalone:secp256k1:state_master_disabled | master_disabled | master_disabled | ok |
| standalone:secp256k1:high_s_same_signature | hash_mismatch,noncanonical_sig | hash_mismatch,noncanonical_sig | ok |
| standalone:multi:signer_signature_altered | bad_signature,hash_mismatch | bad_signature,hash_mismatch | ok |
| standalone:multi:signer_weight_lowered | quorum_not_met | quorum_not_met | ok |
| standalone:multi:quorum_raised | quorum_not_met | quorum_not_met | ok |
| window1:ed25519:signature_altered | bad_signature,hash_mismatch | bad_signature,hash_mismatch | ok |
| window1:ed25519:body_altered_fee | bad_signature,hash_mismatch | bad_signature,hash_mismatch | ok |
| window1:ed25519:key_altered | bad_signature,hash_mismatch,key_not_authorized | bad_signature,hash_mismatch,key_not_authorized | ok |
| window1:ed25519:truncated_blob | hash_mismatch,parse_error | hash_mismatch,parse_error | ok |
| window1:ed25519:state_master_disabled | master_disabled | master_disabled | ok |
| unsubmitted:listed signer, rotated-out regular key | quorum_not_met,signer_key_not_authorized | quorum_not_met,signer_key_not_authorized | ok |
| unsubmitted:signed by another account's master key | key_not_authorized | key_not_authorized | ok |
| unsubmitted:signed by a disabled master key | master_disabled | master_disabled | ok |
| unsubmitted:neither master nor regular key | key_not_authorized | key_not_authorized | ok |
| unsubmitted:multisign weight 2 < quorum 3 | quorum_not_met | quorum_not_met | ok |
| unsubmitted:multisign with an unlisted signer | quorum_not_met,signer_not_in_list | quorum_not_met,signer_not_in_list | ok |
| unsubmitted:multisign on an account without a SignerList | no_signer_list | no_signer_list | ok |

`CONTROLS n=27 ok=27 fails=0`

## Files of this run

`txsig/data/window-1/SHA256SUMS`:

```
bd13b332a5289a5feb3ef30a1508e59a3e2bb8626cc28fd61bd88bfb8ed788df  record.jsonl.gz
890311d6e5464dad307e6b5564c82f8197b2b76913eacd8ed41907494b10f0b0  txsig.csv
a0ddd092062042da3eb3684d8b268c17f07f8aaa5fe326dcefa5f4d1374a23cd  ledgers.csv
6c568a59898f87ae4735dcc9bdedbf8a3eb385dafa6d8aa051e3b92f48452ef3  summary.json
83107b564904a04a97d3e04479b174c6f2774ab8a457ea7dc3e4df8163abc688  controls.txt
```
