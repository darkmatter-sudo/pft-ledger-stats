"""AccountDelete eligibility and reserve census of one ledger state snapshot (Python 3 stdlib only).

Every AccountRoot in the snapshot is classified as if it sent an AccountDelete in the ledger after the
pin (view seq = pinned ledger_index + 1), with a plain destination (an existing account with no
lsfRequireDestTag and no lsfDepositAuth) and its own key paying its own fee. The checks are the ones
postfiatd runs, in the same order (source pinned in RULES_SHA; every rule names file:line):

  BLOCKED_NO_SIGNER       applySteps.cpp:205 checkSign before checkFee (212-213); Transactor.cpp:845-847
                          (RegularKey signs), 857-859 (disabled master): master key disabled, no RegularKey,
                          no SignerList (multi-sign needs keylet::signers, Transactor.cpp:902-910); also
                          pseudo-accounts once LendingProtocol is on (Transactor.cpp:718-723)
  BLOCKED_FEE             DeleteAccount.cpp:70-72 fee = one owner reserve increment (Transactor.cpp:366);
                          Transactor.cpp:426 balance < fee -> terINSUF_FEE_B / tecINSUFF_FEE
  BLOCKED_NFT_ISSUED      DeleteAccount.cpp:272-274 MintedNFTokens != BurnedNFTokens
  BLOCKED_NFT_OWNED       DeleteAccount.cpp:277-284 any NFTokenPage between nftpage_min and nftpage_max
                          (both only when NonFungibleTokensV1 is on, DeleteAccount.cpp:268; Rules.cpp:150-154
                          also turns it on with NonFungibleTokensV1_1)
  BLOCKED_TOO_SOON        DeleteAccount.cpp:293-295 Sequence + 255 > view seq
  BLOCKED_TOO_SOON_NFT    DeleteAccount.cpp:308-312 (fixNFTokenRemint) FirstNFTokenSequence +
                          MintedNFTokens + 255 > view seq
  BLOCKED_OBLIGATION      DeleteAccount.cpp:351-352 an owner-directory entry whose type has no
                          nonObligationDeleter (DeleteAccount.cpp:205-224)
  BLOCKED_TOO_BIG         DeleteAccount.cpp:356-357 more than maxDeletableDirEntries (Protocol.h:69 = 1000)
                          deletable entries before an obligation is met (directory walked in page order)
  ELIGIBLE                none of the above: DeleteAccount.cpp:414-418 delivers Balance - fee to the
                          destination and erases the account (its reserve is released)

`reason` is the first failing check in that order (what the node would return); `reasons` lists every
failing check, so per-reason totals are not hidden behind the first one.
"""

import hashlib
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dirgraph"))
import lib_dirgraph as ld  # noqa: E402

RULES_SHA = "0085a1ff885d6a446369cf73a4430f75af22be55"  # postfiatorg/postfiatd main, version 1.0.9
SEQ_DELTA = 255  # DeleteAccount.cpp:293
MAX_DELETABLE_DIR_ENTRIES = 1000  # Protocol.h:69
LSF_DISABLE_MASTER = 0x00100000  # LedgerFormats.h:131
# DeleteAccount.cpp:205-224 nonObligationDeleter: the owner-directory types an AccountDelete removes
DELETABLE = frozenset(
    {"Offer", "SignerList", "Ticket", "DepositPreauth", "NFTokenOffer", "DID", "Oracle", "Credential", "Delegate"}
)
PSEUDO_FIELDS = ("AMMID", "VaultID", "LoanBrokerID")  # pseudo-account markers (cannot sign)
CLASSES = (
    "ELIGIBLE",
    "BLOCKED_NO_SIGNER",
    "BLOCKED_FEE",
    "BLOCKED_NFT_ISSUED",
    "BLOCKED_NFT_OWNED",
    "BLOCKED_TOO_SOON",
    "BLOCKED_TOO_SOON_NFT",
    "BLOCKED_OBLIGATION",
    "BLOCKED_TOO_BIG",
)


def amendment_id(name):
    return hashlib.sha512(name.encode()).digest()[:32]


def drops(amount):
    """Native amount bytes -> signed drops (bit 63 clear = native, bit 62 = positive)."""
    if isinstance(amount, int):
        return amount
    v = int.from_bytes(amount, "big")
    if v & (1 << 63):
        raise ValueError("not a native amount")
    n = v & ((1 << 62) - 1)
    return n if v & (1 << 62) else -n


def enabled_set(snap):
    out = set()
    for o in snap.of_type("Amendments").values():
        out.update(o.get("Amendments", []))
    return out


def rules_of(snap):
    """Feature switches the checks read, from the snapshot's Amendments object."""
    en = enabled_set(snap)
    return {
        "DeletableAccounts": amendment_id("DeletableAccounts") in en,
        # Rules.cpp:150-154: NonFungibleTokensV1 is also on when NonFungibleTokensV1_1 is
        "NonFungibleTokensV1": amendment_id("NonFungibleTokensV1") in en or amendment_id("NonFungibleTokensV1_1") in en,
        "fixNFTokenRemint": amendment_id("fixNFTokenRemint") in en,
        "LendingProtocol": amendment_id("LendingProtocol") in en,
    }


def owner_entries(snap, acct):
    """Owner-directory entries of acct in page order (root, IndexNext, ...); None if no directory."""
    root = ld.k_owner_dir(acct)
    page, n, seen, out = snap.objs.get(root), 0, set(), []
    if page is None:
        return None
    while page is not None and n not in seen:
        seen.add(n)
        out.extend(page.get("Indexes", []))
        n = page.get("IndexNext", 0)
        if n == 0:
            break
        page = snap.objs.get(ld.k_page(root, n))
    return out


def nft_pages_of(snap):
    """{AccountID: NFTokenPage count}; pages of an owner sit in [owner || 0^12, owner || 1^12]."""
    c = Counter()
    for k in snap.of_type("NFTokenPage"):
        c[k[:20]] += 1
    return c


def has_signer_list(snap, acct, entries):
    for k in entries or ():
        o = snap.objs.get(k)
        if o is not None and o["type"] == "SignerList":
            return True
    return False


def classify(acct_obj, entry_types, nft_pages, has_signers, rules, fees, view_seq):
    """(class, reasons, detail) for one account. entry_types: owner-directory entry types in page order
    (None = missing object). nft_pages: NFTokenPage count. fees: (base, increment)."""
    o, reasons = acct_obj, []
    flags = o.get("Flags", 0)
    pseudo = rules.get("LendingProtocol") and any(f in o for f in PSEUDO_FIELDS)
    if pseudo or (flags & LSF_DISABLE_MASTER and "RegularKey" not in o and not has_signers):
        reasons.append("BLOCKED_NO_SIGNER")
    bal = drops(o["Balance"])
    if bal < fees[1]:
        reasons.append("BLOCKED_FEE")
    minted, burned = o.get("MintedNFTokens", 0), o.get("BurnedNFTokens", 0)
    if rules["NonFungibleTokensV1"]:
        if minted != burned:
            reasons.append("BLOCKED_NFT_ISSUED")
        if nft_pages:
            reasons.append("BLOCKED_NFT_OWNED")
    if o["Sequence"] + SEQ_DELTA > view_seq:
        reasons.append("BLOCKED_TOO_SOON")
    if rules["fixNFTokenRemint"] and o.get("FirstNFTokenSequence", 0) + minted + SEQ_DELTA > view_seq:
        reasons.append("BLOCKED_TOO_SOON_NFT")
    # owner directory, walked in page order: the node stops at the first entry with no
    # nonObligationDeleter (tecHAS_OBLIGATIONS) or at deletable entry 1001 (tefTOO_BIG)
    count, blocking, first = 0, Counter(), None
    for t in entry_types or ():
        if t not in DELETABLE:
            blocking[t] += 1
            first = first or "BLOCKED_OBLIGATION"
            continue
        count += 1
        if count > MAX_DELETABLE_DIR_ENTRIES:
            first = first or "BLOCKED_TOO_BIG"
    if blocking:
        reasons.append("BLOCKED_OBLIGATION")
    if count > MAX_DELETABLE_DIR_ENTRIES:
        reasons.append("BLOCKED_TOO_BIG")
    early = [r for r in reasons if r not in ("BLOCKED_OBLIGATION", "BLOCKED_TOO_BIG")]
    cls = early[0] if early else first or "ELIGIBLE"
    return cls, reasons, {"blocking": dict(blocking), "deletable_entries": count}


def census(snap, ledger_index, total_coins):
    """Per-account rows, per-class totals and the reconciliation checks of one snapshot."""
    rules = rules_of(snap)
    fees = ld.fees_of(snap)
    if fees is None:
        raise ValueError("snapshot has no FeeSettings")
    base, inc = fees
    view_seq = ledger_index + 1
    pages = nft_pages_of(snap)
    rows = []
    for _, o in sorted(snap.of_type("AccountRoot").items()):
        acct = o["Account"]
        ent = owner_entries(snap, acct)
        types = [snap.objs[e]["type"] if e in snap.objs else "?missing" for e in ent or ()]
        cls, reasons, det = classify(
            o, types, pages.get(acct, 0), has_signer_list(snap, acct, ent), rules, fees, view_seq
        )
        bal = drops(o["Balance"])
        oc = o.get("OwnerCount", 0)
        reserve = base + oc * inc
        rows.append(
            {
                "account": ld.h(acct),
                "class": cls,
                "reasons": "|".join(reasons),
                "balance": bal,
                "owner_count": oc,
                "reserve": reserve,
                "locked": min(bal, reserve),
                "recoverable": bal - inc if cls == "ELIGIBLE" else 0,
                "sequence": o["Sequence"],
                "dir_entries": len(types),
                "deletable_entries": det["deletable_entries"],
                "blocking": ";".join(f"{t}={n}" for t, n in sorted(det["blocking"].items())),
                "nft_pages": pages.get(acct, 0),
                "minted": o.get("MintedNFTokens", 0),
                "burned": o.get("BurnedNFTokens", 0),
            }
        )
    return rows, summarize(snap, rows, rules, fees, ledger_index, total_coins)


def summarize(snap, rows, rules, fees, ledger_index, total_coins):
    base, inc = fees
    classes = {
        c: {"accounts": 0, "balance": 0, "locked": 0, "recoverable": 0, "blocking": Counter(), "largest": None}
        for c in CLASSES
    }
    by_reason, both_nft = Counter(), 0
    for r in rows:
        c = classes[r["class"]]
        c["accounts"] += 1
        c["balance"] += r["balance"]
        c["locked"] += r["locked"]
        c["recoverable"] += r["recoverable"]
        both_nft += "BLOCKED_NFT_ISSUED" in r["reasons"] and "BLOCKED_NFT_OWNED" in r["reasons"]
        if c["largest"] is None or r["balance"] > c["largest"][1]:
            c["largest"] = [r["account"], r["balance"]]
        for part in filter(None, r["blocking"].split(";")):
            t, n = part.split("=")
            c["blocking"][t] += int(n)
        for x in filter(None, r["reasons"].split("|")):
            by_reason[x] += 1
    for c in classes.values():
        c["blocking"] = dict(sorted(c["blocking"].items()))
    held = Counter()
    for o in snap.objs.values():
        if o["type"] == "Escrow":
            held["Escrow.Amount"] += drops(o["Amount"])
        elif o["type"] == "PayChannel":
            held["PayChannel.Amount-Balance"] += drops(o["Amount"]) - drops(o.get("Balance", 0))
    sum_bal = sum(r["balance"] for r in rows)
    # OwnerCount reconciliation against the objects each account owns (dirgraph reserve rules)
    want, unreconciled = defaultdict(int), Counter()
    for k, o in snap.objs.items():
        u = ld.reserve_units(k, o)
        if u is None:
            unreconciled[o["type"]] += 1
            continue
        for a, n in u:
            want[ld.h(a)] += n
    oc_mismatch = sorted(r["account"] for r in rows if r["owner_count"] != want.get(r["account"], 0))
    checks = {
        "total_coins": {
            "header_total_coins": total_coins,
            "sum_account_balances": sum_bal,
            "held_outside_accounts": dict(held),
            "difference": total_coins - sum_bal - sum(held.values()),
        },
        "owner_count": {
            "sum_owner_count": sum(r["owner_count"] for r in rows),
            "sum_computed_units": sum(want.values()),
            "mismatched_accounts": oc_mismatch,
            "types_without_rule": dict(unreconciled),
        },
        "classes": {
            "accounts": sum(c["accounts"] for c in classes.values()),
            "account_roots": len(rows),
            "balance": sum(c["balance"] for c in classes.values()),
            "sum_account_balances": sum_bal,
            "locked": sum(c["locked"] for c in classes.values()),
            "sum_locked": sum(r["locked"] for r in rows),
        },
    }
    ok = {
        "total_coins": checks["total_coins"]["difference"] == 0,
        "owner_count": not oc_mismatch
        and not unreconciled
        and checks["owner_count"]["sum_owner_count"] == checks["owner_count"]["sum_computed_units"],
        "classes": checks["classes"]["accounts"] == len(rows)
        and checks["classes"]["balance"] == sum_bal
        and checks["classes"]["locked"] == checks["classes"]["sum_locked"],
    }
    return {
        "format": "pft-delres-summary/1",
        "ledger_index": ledger_index,
        "view_seq": ledger_index + 1,
        "rules_sha": RULES_SHA,
        "rules": rules,
        "reserve_base": base,
        "reserve_increment": inc,
        "accounts": len(rows),
        "classes": classes,
        "by_reason": dict(sorted(by_reason.items())),
        "nft_issued_and_owned": both_nft,
        "checks": checks,
        "ok": ok,
    }
