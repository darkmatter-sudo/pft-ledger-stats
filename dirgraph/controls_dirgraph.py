#!/usr/bin/env python3
"""Negative controls for dirgraph: mutate a COPY of a snapshot's objects, re-audit, compare reasons.

Each control picks its target deterministically from the snapshot (first match in key order), applies
one mutation to the binary objects (re-serialized with the statehash codec) and runs the same
`audit()` as the live run. A control is DETECTED only when the set of violation reasons equals its
expected set exactly, and the recomputed account_hash no longer equals the pinned one (every mutation
must break the state root; `baseline` is the unmutated copy and must give no reason and the pinned root).

Usage:
  ./controls_dirgraph.py SNAPSHOT_DIR            all controls, one line each, exit 0 iff all detected
  ./controls_dirgraph.py SNAPSHOT_DIR --only N   one control in detail: target, fields before/after,
                                                  every violation row, recomputed vs pinned root
  ./controls_dirgraph.py SNAPSHOT_DIR --list
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import audit_dirgraph as ad  # noqa: E402
import lib_dirgraph as lg  # noqa: E402

ls = lg.ls


def vl(n):
    if n <= 192:
        return bytes([n])
    n -= 193
    return bytes([193 + n // 256, n % 256])


class Objs:
    """Mutable raw view {key: {(type, nth): raw}} over snapshot rows."""

    def __init__(self, rows, defs):
        self.d = defs
        self.raw = {bytes.fromhex(r["index"]): ls.parse(bytes.fromhex(r["data"])) for r in rows}

    def fid(self, name):
        return self.d.fid(name)

    def get(self, key, name):
        return self.raw[key].get(self.fid(name))

    def set_uint(self, key, name, value, size):
        self.raw[key][self.fid(name)] = value.to_bytes(size, "big")

    def set_hash(self, key, name, value):
        self.raw[key][self.fid(name)] = value

    def set_account(self, key, name, acct):
        self.raw[key][self.fid(name)] = vl(20) + acct

    def drop(self, key, name):
        self.raw[key].pop(self.fid(name), None)

    def indexes(self, key):
        raw = self.get(key, "Indexes")
        n, j = ls.read_vl(raw, 0)
        return [raw[j + i : j + i + 32] for i in range(0, n, 32)]

    def set_indexes(self, key, entries):
        body = b"".join(entries)
        self.raw[key][self.fid("Indexes")] = vl(len(body)) + body

    def rows(self):
        return [
            {"index": k.hex().upper(), "data": ls.serialize(f).hex().upper()}
            for k, f in sorted(self.raw.items())
        ]


def fake(tag):
    return lg.sha512half(b"dirgraph-control", tag.encode())


# ---------------------------------------------------------------- target pickers (on the decoded view)


def roots(snap, kind=None, pages=None, entries=None):
    out = []
    for k, o in sorted(snap.objs.items()):
        if o["type"] != "DirectoryNode" or o.get("RootIndex") != k:
            continue
        knd, _ = lg.classify_dir(k, o, None)
        if kind and knd != kind:
            continue
        np = 1 + (1 if o.get("IndexNext") else 0)
        if pages and np != pages:
            continue
        if entries and len(o.get("Indexes", [])) != entries:
            continue
        out.append(k)
    if not out:
        raise LookupError(f"no {kind} directory root with pages={pages} entries={entries}")
    return out[0]


def first(snap, typ, pred=lambda k, o: True):
    for k, o in sorted(snap.objs.items()):
        if o["type"] == typ and pred(k, o):
            return k
    raise LookupError(f"no {typ} target")


def idle_account(snap):
    owners = {o["Owner"] for o in snap.objs.values() if "Owner" in o}
    pages = {k[:20] for k, o in snap.objs.items() if o["type"] == "NFTokenPage"}
    return first(
        snap, "AccountRoot", lambda k, o: not o.get("OwnerCount") and o["Account"] not in owners | pages
    )


# ---------------------------------------------------------------- controls: (name, expected, mutate)
# mutate(snap, objs) -> (target key, description); snap is the unmutated decoded view


def m_account_keylet(s, x):
    k = idle_account(s)
    x.set_account(k, "Account", fake("acct")[:20])
    return k, "AccountRoot.Account replaced by an unrelated 20-byte id"


def m_owner_dir_keylet(s, x):
    k = roots(s, "owner", pages=1)
    other = first(s, "AccountRoot", lambda kk, o: o["Account"] != s.objs[k]["Owner"])
    x.set_account(k, "Owner", s.objs[other]["Account"])
    return k, "owner directory root: Owner set to another existing account"


def m_book_rate(s, x):
    k = roots(s, "book")
    x.set_uint(k, "ExchangeRate", s.objs[k]["ExchangeRate"] + 1, 8)
    return k, "book directory root: ExchangeRate + 1"


def m_member_missing(s, x):
    k = roots(s, "owner", pages=1)
    x.set_indexes(k, x.indexes(k) + [fake("missing")])
    return k, "owner directory page: one non-existent index appended"


def m_duplicate(s, x):
    k = roots(s, "owner", pages=1)
    e = x.indexes(k)
    x.set_indexes(k, e + [e[0]])
    return k, "owner directory page: its first entry appended again"


def m_not_listed(s, x):
    k = roots(s, "nft_sells", entries=2)
    x.set_indexes(k, x.indexes(k)[1:])
    return k, "NFT sell-offer directory: first entry removed (offer still points at page 0)"


def m_node_mismatch(s, x):
    k = first(s, "Offer")
    x.set_uint(k, "OwnerNode", 1, 8)
    return k, "Offer.OwnerNode 0 -> 1 (still listed on page 0 of its owner directory)"


def m_unclaimed(s, x):
    off = first(s, "Offer")
    k = roots(s, "owner", pages=1)
    if s.objs[k]["Owner"] == s.objs[off]["Account"]:
        raise LookupError("picked the offer owner's own directory")
    x.set_indexes(k, x.indexes(k) + [off])
    return k, f"another account's Offer {off.hex().upper()[:16]}.. appended to this owner directory"


def m_prev(s, x):
    r = roots(s, pages=2)
    k = lg.k_page(r, s.objs[r]["IndexNext"])
    x.set_uint(k, "IndexPrevious", 5, 8)
    return k, "page 1 of the 2-page directory: IndexPrevious 0 -> 5"


def m_root_prev(s, x):
    k = roots(s, pages=2)
    x.drop(k, "IndexPrevious")
    return k, "root of the 2-page directory: IndexPrevious removed (reads as 0)"


def m_page_missing(s, x):
    r = roots(s, pages=2)
    k = lg.k_page(r, s.objs[r]["IndexNext"])
    del x.raw[k]
    return k, "page 1 of the 2-page directory deleted (its members still point at page 1)"


def m_orphan(s, x):
    r = roots(s, "owner", pages=1)
    k = lg.k_page(r, 7)
    x.raw[k] = {
        x.fid("LedgerEntryType"): (0x64).to_bytes(2, "big"),
        x.fid("Flags"): bytes(4),
        x.fid("RootIndex"): r,
    }
    x.set_indexes(k, [])
    return k, "unlinked empty page 7 added under an existing owner directory root"


def m_cycle(s, x):
    r = roots(s, pages=2)
    k = lg.k_page(r, s.objs[r]["IndexNext"])
    x.set_uint(k, "IndexNext", s.objs[r]["IndexNext"], 8)
    return k, "page 1 of the 2-page directory: IndexNext points at itself"


def m_owner_count(s, x):
    k = first(s, "AccountRoot", lambda kk, o: o.get("OwnerCount", 0) > 0)
    x.set_uint(k, "OwnerCount", s.objs[k]["OwnerCount"] + 1, 4)
    return k, "AccountRoot.OwnerCount + 1"


def m_overfull(s, x):
    k = next(
        kk
        for kk, o in sorted(s.objs.items())
        if o["type"] == "DirectoryNode" and len(o.get("Indexes", [])) == lg.DIR_MAX_ENTRIES
    )
    x.set_indexes(k, x.indexes(k) + [fake("overfull")])
    return k, "full 32-entry page: a 33rd (non-existent) entry appended"


def m_state_root(s, x):
    k = first(s, "LedgerHashes")
    f = x.raw[k][x.fid("LastLedgerSequence")]
    x.raw[k][x.fid("LastLedgerSequence")] = (int.from_bytes(f, "big") ^ 1).to_bytes(4, "big")
    return k, "LedgerHashes.LastLedgerSequence low bit flipped (outside the directory graph)"


CONTROLS = [
    ("baseline", set(), None),
    ("account_keylet", {"account_keylet_mismatch"}, m_account_keylet),
    ("owner_dir_keylet", {"dir_keylet_mismatch"}, m_owner_dir_keylet),
    ("book_rate", {"dir_keylet_mismatch"}, m_book_rate),
    ("member_missing", {"member_missing"}, m_member_missing),
    ("duplicate_member", {"duplicate_member"}, m_duplicate),
    ("not_listed", {"not_listed"}, m_not_listed),
    ("node_mismatch", {"node_mismatch"}, m_node_mismatch),
    ("member_unclaimed", {"member_unclaimed"}, m_unclaimed),
    ("prev_mismatch", {"prev_mismatch"}, m_prev),
    ("root_prev_mismatch", {"root_prev_mismatch"}, m_root_prev),
    ("page_missing", {"page_missing", "not_listed", "root_prev_mismatch"}, m_page_missing),
    ("orphan_page", {"orphan_page"}, m_orphan),
    ("ring_cycle", {"ring_cycle"}, m_cycle),
    ("owner_count", {"owner_count_mismatch"}, m_owner_count),
    ("page_overfull", {"page_overfull", "member_missing"}, m_overfull),
    ("state_root_only", set(), m_state_root),
]


def run_one(rows, pinned_root, name, defs):
    _, expected, mutate = next(c for c in CONTROLS if c[0] == name)
    snap = lg.Snapshot(rows, defs)
    x = Objs(rows, defs)
    target, desc = (None, "no mutation") if mutate is None else mutate(snap, x)
    new_rows = x.rows()
    m = lg.Snapshot(new_rows, defs)
    v, _, _ = lg.audit(m, lg.fees_of(m))
    root = lg.account_hash(new_rows)
    got = {r["reason"] for r in v}
    root_ok = (root == pinned_root) if mutate is None else (root != pinned_root)
    return {
        "name": name,
        "expected": sorted(expected),
        "got": sorted(got),
        "rows": v,
        "target": target,
        "desc": desc,
        "root": root,
        "root_ok": root_ok,
        "detected": got == expected and root_ok,
        "before": snap.objs.get(target) if target else None,
        "after": m.objs.get(target) if target else None,
    }


def show(o):
    if o is None:
        return "(absent)"
    return json.dumps(
        {k: lg.h(v) if isinstance(v, bytes) else v for k, v in o.items() if k != "NFTokens"},
        default=lambda z: (
            [lg.h(i) if isinstance(i, bytes) else i for i in z]
            if isinstance(z, list)
            else {a: lg.h(b) for a, b in z.items()}
        ),
        sort_keys=True,
    )


def verdict(name, ok):
    if name == "baseline":
        return "CLEAN" if ok else "NOT_CLEAN"
    return "DETECTED" if ok else "MISSED"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot")
    ap.add_argument("--only")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--json", help="write [{name, expected, got, root_changed, ok}] here")
    a = ap.parse_args(argv)
    if a.list:
        for n, e, _ in CONTROLS:
            print(n, ",".join(sorted(e)) or "-")
        return 0
    rows, header = ad.load(a.snapshot)
    defs = ls.Defs()
    pinned = header["account_hash"]
    names = [a.only] if a.only else [c[0] for c in CONTROLS]
    bad, res = 0, []
    for n in names:
        r = run_one(rows, pinned, n, defs)
        bad += not r["detected"]
        res.append(
            {
                "name": n,
                "expected": r["expected"],
                "got": r["got"],
                "root_changed": r["root"] != pinned,
                "ok": r["detected"],
                "target": lg.h(r["target"]) if r["target"] else None,
                "desc": r["desc"],
            }
        )
        print(
            f"CONTROL {n} expected={','.join(r['expected']) or '-'} got={','.join(r['got']) or '-'} "
            f"root_changed={r['root'] != pinned} -> {verdict(n, r['detected'])}"
        )
        if a.only:
            print(f"  target {lg.h(r['target']) if r['target'] else '-'}: {r['desc']}")
            print(f"  before {show(r['before'])}")
            print(f"  after  {show(r['after'])}")
            for v in r["rows"]:
                print(f"  ROW {v['reason']} {v['type']} {v['key']} {v['detail']}")
            print(f"  account_hash pinned {pinned} recomputed {r['root']}")
    print(f"controls={len(names)} ok={len(names) - bad} failed={bad}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, sort_keys=True, indent=1)
            fh.write("\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
