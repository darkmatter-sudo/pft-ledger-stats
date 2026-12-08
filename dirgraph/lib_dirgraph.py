"""Directory-graph audit of one complete ledger state snapshot (Python 3 stdlib only).

Input: the `state.jsonl` rows ({index, data}, binary SLE) of a statehash snapshot. Every object is
decoded with the statehash codec (field codes from the node's own definitions.json) and checked:

  keylets    AccountRoot   index == SHA-512Half(0x0061 || AccountID)
             owner dir     root  == SHA-512Half(0x004F || Owner)
             book dir      root[0:24] == SHA-512Half(0x0042 || TakerPaysCurrency || TakerGetsCurrency ||
                           TakerPaysIssuer || TakerGetsIssuer [|| DomainID])[0:24] and
                           root[24:32] == ExchangeRate (big-endian quality)
             NFT offer dir root == SHA-512Half(0x0068 | 0x0069 || NFTokenID)   (buy | sell)
             page n > 0    index == SHA-512Half(0x0064 || root || n as uint64)
  page ring  from each root follow IndexNext (absent = 0) until it returns to 0: every page exists, is
             a DirectoryNode whose RootIndex is the root, has IndexPrevious == the page before it, holds
             <= 32 entries, and the root's IndexPrevious == the last page; no page is visited twice.
             A non-root page that no root's walk reaches is an orphan.
  membership every Indexes entry exists and appears once per directory; every object's back-pointer
             (OwnerNode/BookNode/LowNode/HighNode/DestinationNode/NFTokenOfferNode) names a page that
             lists it, and every listed entry is claimed by such a back-pointer of the object.
  OwnerCount each AccountRoot's OwnerCount == the sum of the reserve units of what it owns (offers, NFT
             offers, NFT pages, reserve-flagged trust line sides, one-unit owned objects; SignerList and
             Oracle by their own rules). Accounts below base + OwnerCount * increment are counted
             (an informational note: reserves can rise after objects are created), not violations.

Every violation is a row {reason, key, type, detail}; reasons are fixed strings (REASONS).
"""

import hashlib
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "statehash"))
import lib_statehash as ls  # noqa: E402

NS_ACCOUNT, NS_OWNER_DIR, NS_BOOK_DIR, NS_DIR_NODE = 0x61, 0x4F, 0x42, 0x64
NS_NFT_BUYS, NS_NFT_SELLS = 0x68, 0x69
DIR_MAX_ENTRIES = 32
LSF_LOW_RESERVE, LSF_HIGH_RESERVE = 0x00010000, 0x00020000
LSF_SELL_NFTOKEN = 0x00000001
LSF_ONE_OWNER_COUNT = 0x00010000
# owned objects that hold exactly one reserve unit for their owner (rippled adjustOwnerCount(+1))
ONE_UNIT = {
    "Offer",
    "NFTokenOffer",
    "Escrow",
    "PayChannel",
    "Check",
    "Ticket",
    "DepositPreauth",
    "DID",
    "MPToken",
    "MPTokenIssuance",
    "PermissionedDomain",
    "Delegate",
    "Credential",
    "Bridge",
    "XChainOwnedClaimID",
    "XChainOwnedCreateAccountClaimID",
    "Vault",
    "LoanBroker",
    "Loan",
}
REASONS = (
    "decode_error",
    "account_keylet_mismatch",
    "dir_keylet_mismatch",
    "dir_kind_unknown",
    "root_missing",
    "page_missing",
    "page_root_mismatch",
    "prev_mismatch",
    "root_prev_mismatch",
    "ring_cycle",
    "page_overfull",
    "orphan_page",
    "member_missing",
    "duplicate_member",
    "member_unclaimed",
    "node_mismatch",
    "not_listed",
    "no_member_rule",
    "owner_missing",
    "owner_count_mismatch",
    "owner_count_unreconciled",
)


def sha512half(*parts):
    return hashlib.sha512(b"".join(parts)).digest()[:32]


def ns(code):
    return code.to_bytes(2, "big")


def k_account(acct):
    return sha512half(ns(NS_ACCOUNT), acct)


def k_owner_dir(acct):
    return sha512half(ns(NS_OWNER_DIR), acct)


def k_page(root, n):
    return root if n == 0 else sha512half(ns(NS_DIR_NODE), root, n.to_bytes(8, "big"))


def k_nft_dir(nftid, sell):
    return sha512half(ns(NS_NFT_SELLS if sell else NS_NFT_BUYS), nftid)


def book_base(pays_cur, gets_cur, pays_iss, gets_iss, domain=None):
    parts = [ns(NS_BOOK_DIR), pays_cur, gets_cur, pays_iss, gets_iss] + ([domain] if domain else [])
    return sha512half(*parts)[:24]


# ---------------------------------------------------------------- decoding

U = {1: 2, 2: 4, 3: 8}  # UInt16/32/64 sizes


def _value(t, raw):
    if t in U:
        return int.from_bytes(raw, "big")
    if t in (4, 5, 17):  # Hash128/256/160
        return raw
    if t == 8:  # AccountID: VL(20)
        n, j = ls.read_vl(raw, 0)
        return raw[j : j + n]
    if t == 19:  # Vector256
        n, j = ls.read_vl(raw, 0)
        body = raw[j : j + n]
        return [body[i : i + 32] for i in range(0, len(body), 32)]
    if t == 6:  # Amount
        if raw[0] & 0x80 and len(raw) == 48:
            return {"currency": raw[8:28], "issuer": raw[28:48]}
        return raw
    return raw


class Snapshot:
    """Decoded objects {key(bytes32): {"type": name, field name: value}}."""

    def __init__(self, rows, defs=None):
        self.defs = defs or ls.Defs()
        self.objs, self.errors = {}, []
        for r in rows:
            key = bytes.fromhex(r["index"])
            try:
                f = ls.parse(bytes.fromhex(r["data"]))
                o = {self.defs.name(fid): _value(fid[0], raw) for fid, raw in f.items()}
                o["type"] = self.defs.entry_names.get(o.get("LedgerEntryType"), "?")
            except (ls.CodecError, IndexError, ValueError) as e:
                self.errors.append((key, str(e)))
                continue
            self.objs[key] = o

    def of_type(self, t):
        return {k: o for k, o in self.objs.items() if o["type"] == t}


def h(b):
    return b.hex().upper()


def row(reason, key, typ, detail=""):
    return {"reason": reason, "key": h(key) if isinstance(key, bytes) else key, "type": typ, "detail": detail}


# ---------------------------------------------------------------- back-pointers + reserve units


def back_pointers(key, o):
    """[(directory root, page number, label)] the object claims to be listed in; None = no rule."""
    t = o["type"]
    if t == "RippleState":
        return [
            (k_owner_dir(o["LowLimit"]["issuer"]), o.get("LowNode", 0), "LowNode"),
            (k_owner_dir(o["HighLimit"]["issuer"]), o.get("HighNode", 0), "HighNode"),
        ]
    if t == "NFTokenOffer":
        sell = bool(o.get("Flags", 0) & LSF_SELL_NFTOKEN)
        return [
            (k_owner_dir(o["Owner"]), o.get("OwnerNode", 0), "OwnerNode"),
            (k_nft_dir(o["NFTokenID"], sell), o.get("NFTokenOfferNode", 0), "NFTokenOfferNode"),
        ]
    out = []
    if "OwnerNode" in o:
        owner = o.get("Owner", o.get("Account"))
        if owner is None:
            return None
        out.append((k_owner_dir(owner), o["OwnerNode"], "OwnerNode"))
    if t == "Offer":
        out.append((o["BookDirectory"], o.get("BookNode", 0), "BookNode"))
    if "DestinationNode" in o and "Destination" in o:
        out.append((k_owner_dir(o["Destination"]), o["DestinationNode"], "DestinationNode"))
    return out or None


def reserve_units(key, o):
    """[(account, units)] this object holds, None when the type has no rule here, [] when none."""
    t = o["type"]
    if t == "NFTokenPage":
        return [(key[:20], 1)]
    if t == "RippleState":
        out, fl = [], o.get("Flags", 0)
        if fl & LSF_LOW_RESERVE:
            out.append((o["LowLimit"]["issuer"], 1))
        if fl & LSF_HIGH_RESERVE:
            out.append((o["HighLimit"]["issuer"], 1))
        return out
    if t == "SignerList":
        if o.get("Flags", 0) & LSF_ONE_OWNER_COUNT:
            return [(o["Owner"], 1)] if "Owner" in o else None
        return None  # legacy 2 + N needs the entry count; not decoded here
    if t in ONE_UNIT:
        owner = o.get("Owner", o.get("Account"))
        return [(owner, 1)] if owner is not None else None
    if t in ("AccountRoot", "DirectoryNode", "LedgerHashes", "FeeSettings", "Amendments", "NegativeUNL"):
        return []
    return None


# ---------------------------------------------------------------- the audit


def classify_dir(root, d, sells):
    """(kind, ok) of a directory root page from its own fields."""
    if "Owner" in d:
        return "owner", k_owner_dir(d["Owner"]) == root
    if "TakerPaysCurrency" in d:
        base = book_base(
            d["TakerPaysCurrency"],
            d["TakerGetsCurrency"],
            d["TakerPaysIssuer"],
            d["TakerGetsIssuer"],
            d.get("DomainID"),
        )
        return "book", base == root[:24] and d.get("ExchangeRate") == int.from_bytes(root[24:], "big")
    if "NFTokenID" in d:
        kind = "nft_sells" if k_nft_dir(d["NFTokenID"], True) == root else "nft_buys"
        return kind, k_nft_dir(d["NFTokenID"], kind == "nft_sells") == root
    return "unknown", False


def audit(snap, fees=None):
    objs = snap.objs
    v = [row("decode_error", k, "?", e) for k, e in snap.errors]
    dirs = {k: o for k, o in objs.items() if o["type"] == "DirectoryNode"}

    for k, o in snap.of_type("AccountRoot").items():
        if k_account(o["Account"]) != k:
            v.append(row("account_keylet_mismatch", k, "AccountRoot", h(o["Account"])))

    # rings
    reached, listed, info = set(), defaultdict(list), {}
    for root, d in dirs.items():
        if d.get("RootIndex") != root:
            continue
        kind, ok = classify_dir(root, d, None)
        if kind == "unknown":
            v.append(row("dir_kind_unknown", root, "DirectoryNode"))
        elif not ok:
            v.append(row("dir_keylet_mismatch", root, "DirectoryNode", kind))
        pages, n, prev, seen = [], 0, 0, set()
        while True:
            pk = k_page(root, n)
            p = dirs.get(pk)
            if p is None:
                v.append(row("page_missing", pk, "DirectoryNode", f"root {h(root)} page {n}"))
                break
            if n in seen:
                v.append(row("ring_cycle", pk, "DirectoryNode", f"root {h(root)} page {n} again"))
                break
            seen.add(n)
            reached.add(pk)
            if p.get("RootIndex") != root:
                v.append(row("page_root_mismatch", pk, "DirectoryNode", f"root {h(root)} page {n}"))
            if n != 0 and p.get("IndexPrevious", 0) != prev:
                v.append(
                    row(
                        "prev_mismatch",
                        pk,
                        "DirectoryNode",
                        f"page {n} IndexPrevious {p.get('IndexPrevious', 0)} != {prev}",
                    )
                )
            idx = p.get("Indexes", [])
            if len(idx) > DIR_MAX_ENTRIES:
                v.append(row("page_overfull", pk, "DirectoryNode", f"{len(idx)} entries"))
            pages.append((n, len(idx)))
            for e in idx:
                listed[root].append((n, e))
            prev, n = n, p.get("IndexNext", 0)
            if n == 0:
                break
        if d.get("IndexPrevious", 0) != prev:
            v.append(
                row(
                    "root_prev_mismatch",
                    root,
                    "DirectoryNode",
                    f"root IndexPrevious {d.get('IndexPrevious', 0)} != last page {prev}",
                )
            )
        info[root] = {"kind": kind, "pages": pages, "entries": sum(c for _, c in pages)}
    for k, d in dirs.items():
        if k in reached:
            continue
        r = d.get("RootIndex")
        if r not in dirs:
            v.append(row("root_missing", k, "DirectoryNode", f"RootIndex {h(r) if r else None}"))
        else:
            v.append(row("orphan_page", k, "DirectoryNode", f"root {h(r)}"))

    # membership
    actual = set()
    for root, ents in listed.items():
        c = Counter(e for _, e in ents)
        for e, cnt in c.items():
            if cnt > 1:
                v.append(row("duplicate_member", e, objs.get(e, {}).get("type", "?"), f"{cnt}x in {h(root)}"))
        for n, e in ents:
            if e not in objs:
                v.append(row("member_missing", e, "?", f"dir {h(root)} page {n}"))
            actual.add((root, n, e))
    claimed, norule = set(), Counter()
    for k, o in objs.items():
        if o["type"] in (
            "DirectoryNode",
            "AccountRoot",
            "NFTokenPage",
            "LedgerHashes",
            "FeeSettings",
            "Amendments",
            "NegativeUNL",
        ):
            continue
        bp = back_pointers(k, o)
        if bp is None:
            norule[o["type"]] += 1
            continue
        for root, n, label in bp:
            claimed.add((root, n, k))
            if (root, n, k) not in actual:
                where = sorted(m for (r, m, e) in actual if r == root and e == k)
                reason = "node_mismatch" if where else "not_listed"
                v.append(row(reason, k, o["type"], f"{label}={n} dir {h(root)} listed on {where}"))
    for root, n, e in sorted(actual - claimed):
        if e not in objs:
            continue
        t = objs[e]["type"]
        if norule.get(t):
            v.append(row("no_member_rule", e, t, f"dir {h(root)} page {n}"))
        elif not any(r == root and x == e for (r, _, x) in claimed):
            v.append(row("member_unclaimed", e, t, f"dir {h(root)} page {n}"))

    # owners + OwnerCount
    accts = {o["Account"]: (k, o) for k, o in snap.of_type("AccountRoot").items()}
    for root, d in dirs.items():
        if d.get("RootIndex") == root and "Owner" in d and d["Owner"] not in accts:
            v.append(row("owner_missing", root, "DirectoryNode", h(d["Owner"])))
    want, unruled = Counter(), defaultdict(Counter)
    for k, o in objs.items():
        ru = reserve_units(k, o)
        if ru is None:
            for a in {o.get("Owner"), o.get("Account")} - {None}:
                unruled[a][o["type"]] += 1
            continue
        for a, u in ru:
            if a not in accts:
                v.append(row("owner_missing", k, o["type"], h(a)))
            want[a] += u
    below = []
    for a, (k, o) in accts.items():
        if unruled.get(a):
            v.append(row("owner_count_unreconciled", k, "AccountRoot", dict(unruled[a])))
            continue
        if o.get("OwnerCount", 0) != want.get(a, 0):
            v.append(
                row(
                    "owner_count_mismatch",
                    k,
                    "AccountRoot",
                    f"OwnerCount {o.get('OwnerCount', 0)} != computed {want.get(a, 0)}",
                )
            )
        if fees and isinstance(o.get("Balance"), bytes):
            bal = int.from_bytes(o["Balance"], "big") & ((1 << 62) - 1)
            need = fees[0] + o.get("OwnerCount", 0) * fees[1]
            if bal < need:
                below.append([h(a), bal, o.get("OwnerCount", 0), need])

    stats = {
        "objects": len(objs),
        "accounts": len(accts),
        "directory_pages": len(dirs),
        "directories": len(info),
        "by_kind": dict(Counter(i["kind"] for i in info.values())),
        "entries": sum(i["entries"] for i in info.values()),
        "pages_per_dir": dict(sorted(Counter(len(i["pages"]) for i in info.values()).items())),
        "entries_per_page": dict(sorted(Counter(c for i in info.values() for _, c in i["pages"]).items())),
        "largest": sorted(
            ((i["entries"], len(i["pages"]), i["kind"], h(r)) for r, i in info.items()), reverse=True
        )[:10],
        "owner_count_total": sum(o.get("OwnerCount", 0) for _, o in accts.values()),
        "owner_count_computed": sum(want.values()),
        "accounts_with_owner_count": sum(1 for _, o in accts.values() if o.get("OwnerCount", 0)),
        "below_reserve": len(below) if fees else None,
        "below_reserve_accounts": sorted(below),
        "no_member_rule_types": dict(norule),
    }
    return v, stats, info


def fees_of(snap):
    """(base, increment) drops from FeeSettings (ReserveBase[Drops]/ReserveIncrement[Drops])."""
    for o in snap.of_type("FeeSettings").values():
        if "ReserveBase" in o:
            return o["ReserveBase"], o["ReserveIncrement"]
        if "ReserveBaseDrops" in o:
            m = (1 << 62) - 1
            return (
                int.from_bytes(o["ReserveBaseDrops"], "big") & m,
                int.from_bytes(o["ReserveIncrementDrops"], "big") & m,
            )
    return None


def account_hash(rows):
    """Recomputed state root (account_hash) of the rows, upper-case hex."""
    leaves = {}
    for r in rows:
        k = bytes.fromhex(r["index"])
        leaves[k] = ls.leaf_hash(k, bytes.fromhex(r["data"]))
    return h(ls.root_of(leaves))
