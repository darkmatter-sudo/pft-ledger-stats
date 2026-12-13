# delres: AccountDelete eligibility and reserve census

Read-only, Python-stdlib-only census of the Post Fiat testnet at **one pinned validated ledger**: which
accounts could be removed with an `AccountDelete` in the next ledger, which check blocks the others, and
how much PFT sits in reserves (locked) or would go to a destination (recoverable). `state/` reports the
total reserve and `dirgraph/` proves the directory graph; `delres/` applies the node's own deletion rules
to every account and proves those rules against the pinned postfiatd source.

Results: [REPORT.md](REPORT.md).

## Rules (postfiatd 1.0.9, `postfiatorg/postfiatd@0085a1ff885d6a446369cf73a4430f75af22be55`)

Checked in the node's order (`applySteps.cpp:205` checkSign, `:212-213` checkFee, `:221` preclaim). The
class of an account is the first check that fails; `reasons` in `census.csv` lists every failing check.
`rules_delres.py` fetches each cited file at the pinned SHA and fails if a cited range no longer holds
the quoted text.

| class | blocks when | source |
|---|---|---|
| `BLOCKED_NO_SIGNER` | lsfDisableMaster set, no RegularKey and no SignerList (no key can sign); pseudo-accounts once LendingProtocol is on | `Transactor.cpp:845-847`, `:857-859`, `:902-910`, `:718-723`; flag `LedgerFormats.h:131` |
| `BLOCKED_FEE` | Balance < fee; the AccountDelete fee is one reserve increment | `DeleteAccount.cpp:70-72`, `Transactor.cpp:366`, `:426` |
| `BLOCKED_NFT_ISSUED` | MintedNFTokens ≠ BurnedNFTokens | `DeleteAccount.cpp:272-274` |
| `BLOCKED_NFT_OWNED` | the account holds any NFTokenPage | `DeleteAccount.cpp:277-284` |
| `BLOCKED_TOO_SOON` | Sequence + 255 > view seq | `DeleteAccount.cpp:293-295` |
| `BLOCKED_TOO_SOON_NFT` | FirstNFTokenSequence + MintedNFTokens + 255 > view seq (fixNFTokenRemint) | `DeleteAccount.cpp:308-312` |
| `BLOCKED_OBLIGATION` | an owner-directory entry of a type with no deleter (anything except Offer, SignerList, Ticket, DepositPreauth, NFTokenOffer, DID, Oracle, Credential, Delegate) | `DeleteAccount.cpp:205-224`, `:351-352` |
| `BLOCKED_TOO_BIG` | more than 1000 deletable entries before an obligation is reached (walk in page order) | `DeleteAccount.cpp:356-357`, `Protocol.h:69` |
| `ELIGIBLE` | none of the above; Balance − fee goes to the destination | `DeleteAccount.cpp:414-418` |

The NFT checks run only with NonFungibleTokensV1, which is also on when NonFungibleTokensV1_1 is
(`DeleteAccount.cpp:268`, `Rules.cpp:150-154`). Feature switches and reserves come from the snapshot's
own Amendments and FeeSettings objects. "View seq" is the pinned ledger + 1.

## Count definitions

- **accounts**: AccountRoot objects in the snapshot.
- **locked**: min(Balance, reserve base + OwnerCount × reserve increment) per account.
- **recoverable**: Balance − reserve increment for ELIGIBLE accounts, else 0.
- **blocking objects**: owner-directory entries whose type AccountDelete cannot remove, counted once per
  directory they are listed in (a trust line counts in both sides' directories).
- **reconciliations** (each must hold): header total_coins = Σ AccountRoot Balance + Σ Escrow Amount +
  Σ PayChannel (Amount − Balance); every OwnerCount = the reserve units of the objects it owns
  (dirgraph's reserve rules; an object type with no rule fails the check); class totals = all accounts,
  all balances and all locked reserve.

## Files

| file | role |
|---|---|
| `lib_delres.py` | rules, owner-directory walk, classification, census, reconciliation |
| `census_delres.py` | snapshot integrity (manifest sha256, account_hash recomputed = header = public RPC header) + census; writes `census.csv`, `summary.json`; exit 0 iff every CHECK is ok |
| `rules_delres.py` | 23 source citations verified at the pinned SHA (raw.githubusercontent.com or `--src` checkout) |
| `controls_delres.py` | 19 controls on the real snapshot: one per block reason, boundaries one unit on the allowed side, check-order cases, amendment gate, two reconciliation breaks, and the unmutated `pass` |
| `crosscheck_delres.py` | seeded sample of ≥ 50 accounts (every blocked class first) re-read from the public RPC at the pinned hash and re-classified from public data alone; input and class mismatches must both be 0 |
| `mutants_delres.py` | 23 single-line mutants of `lib_delres.py`; every one must be caught by `tests/test_delres.py` |
| `report_delres.py` | renders `REPORT.md` from a run directory |
| `run_delres.sh` | recorded live run, one log per step in `logs/` |
| `fresh_clone.sh` | anonymous fresh clone at a pin, offline: `sha256sum -c`, tests, mutants, census/controls/report re-run and byte-compared |

Snapshot capture reuses `statehash/collect_statehash.py` and `dirgraph/pack_dirgraph.py`; decoding reuses
`dirgraph/lib_dirgraph.py`. Tests: `tests/test_delres.py` (hand-built ledger objects for every rule and
boundary, plus the controls on the committed snapshot).

## Usage

```sh
python3 statehash/collect_statehash.py snapshot --out /tmp/d/raw --rate 1.0   # own node, loopback admin port
python3 dirgraph/pack_dirgraph.py /tmp/d/raw /tmp/d/snapshot
python3 delres/census_delres.py /tmp/d/snapshot --out /tmp/d
python3 delres/controls_delres.py /tmp/d/snapshot [--only too_big]
python3 delres/crosscheck_delres.py /tmp/d/snapshot --census /tmp/d/census.csv --n 50
python3 delres/rules_delres.py
PY=python3 bash delres/run_delres.sh 1          # everything, recorded
PY=python3 bash delres/fresh_clone.sh <sha> 1   # offline re-check of a published run
```

Only read-only RPC is sent: `server_state`, `ledger`, `ledger_data` to the own node through
`docker exec postfiatd curl` to its loopback admin port (1 request/s), and `ledger`, `ledger_entry`,
`account_info`, `account_objects` to `https://rpc.testnet.postfiat.org/` (0.5 request/s). No key is
used, nothing is signed or submitted, and no node configuration or container is changed.

## Assumptions and limits

- Destination checks (`DeleteAccount.cpp` tecNO_DST, lsfRequireDestTag, lsfDepositAuth) depend on the
  destination chosen, not on the deleted account; the census assumes a plain existing destination.
- The account pays its own fee with its own key (no Delegate, Batch or Credentials) and the fee is the
  unscaled minimum; load scaling can only raise it.
- A RegularKey counts as a usable signer even if nobody holds it (a black-holed key cannot be told
  apart from the ledger alone).
- The census is a point-in-time view: `BLOCKED_TOO_SOON` accounts become eligible 255 ledgers after
  their last transaction.
