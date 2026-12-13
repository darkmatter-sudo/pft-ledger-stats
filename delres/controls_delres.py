#!/usr/bin/env python3
"""Negative controls for delres: mutate one account of the real snapshot, expect one exact verdict.

The target is the first ELIGIBLE account (by AccountID) with no owner directory, OwnerCount 0, no NFT
pages, no NFT counters and Balance >= 2 x the reserve increment. Each control edits the decoded snapshot
(a fresh copy per control), re-runs the census and must give exactly the expected class and reason list
for the target; reconciliation controls must make exactly the named check fail. `pass` is the unmutated
snapshot: target ELIGIBLE and every reconciliation ok. Boundary controls sit one unit on the allowed
side of a rule and must stay ELIGIBLE.

Usage: ./controls_delres.py SNAPSHOT_DIR [--json F] [--list] [--only NAME]   (exit 0 iff all ok)
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import census_delres as C  # noqa: E402
import lib_delres as L  # noqa: E402

ld = L.ld
OK_ALL = {"total_coins": True, "owner_count": True, "classes": True}


def pick_target(snap, inc):
    for k, o in sorted(snap.of_type("AccountRoot").items()):
        a = o["Account"]
        if (
            ld.k_owner_dir(a) not in snap.objs
            and not o.get("OwnerCount", 0)
            and not any(f in o for f in ("MintedNFTokens", "BurnedNFTokens", "FirstNFTokenSequence", "RegularKey"))
            and not o.get("Flags", 0)
            and L.drops(o["Balance"]) >= 2 * inc
            and not any(p[:20] == a for p in snap.of_type("NFTokenPage"))
        ):
            return k
    raise SystemExit("no control target")


def owner_dir(snap, acct, types):
    """Give acct an owner directory (pages of 32) listing new objects of the given types, in order."""
    root = ld.k_owner_dir(acct)
    keys = []
    for i, t in enumerate(types):
        k = ld.sha512half(b"delres-control", acct, i.to_bytes(4, "big"))
        snap.objs[k] = {"type": t, "Account": acct, "OwnerNode": i // 32}
        keys.append(k)
    chunks = [keys[i : i + 32] for i in range(0, len(keys), 32)] or [[]]
    for n, chunk in enumerate(chunks):
        page = {"type": "DirectoryNode", "Owner": acct, "RootIndex": root, "Indexes": chunk}
        if n + 1 < len(chunks):
            page["IndexNext"] = n + 1
        snap.objs[ld.k_page(root, n)] = page


def drop_amendment(snap, name):
    for o in snap.of_type("Amendments").values():
        o["Amendments"] = [x for x in o["Amendments"] if x != L.amendment_id(name)]


def controls(view_seq, inc):
    """[(name, mutate(snap, acct_obj), expected class, expected reasons, expected ok-map)]."""

    def set_(**kw):
        return lambda s, o: o.update(kw)

    def both(*fs):
        def f(s, o):
            for g in fs:
                g(s, o)

        return f

    nft_page = lambda s, o: s.objs.__setitem__(  # noqa: E731
        o["Account"] + b"\xff" * 12, {"type": "NFTokenPage", "NFTokens": []}
    )
    oc_off = {**OK_ALL, "owner_count": False}
    return [
        ("pass", lambda s, o: None, "ELIGIBLE", "", OK_ALL),
        ("no_signer", set_(Flags=L.LSF_DISABLE_MASTER), "BLOCKED_NO_SIGNER", "BLOCKED_NO_SIGNER", OK_ALL),
        ("boundary_regular_key", set_(Flags=L.LSF_DISABLE_MASTER, RegularKey=b"\x01" * 20), "ELIGIBLE", "", OK_ALL),
        ("fee", set_(Balance=inc - 1), "BLOCKED_FEE", "BLOCKED_FEE", {**OK_ALL, "total_coins": False}),
        ("boundary_fee", set_(Balance=inc), "ELIGIBLE", "", {**OK_ALL, "total_coins": False}),
        ("nft_issued", set_(MintedNFTokens=3, BurnedNFTokens=2), "BLOCKED_NFT_ISSUED", "BLOCKED_NFT_ISSUED", OK_ALL),
        (
            "nft_issued_amendment_off",
            both(set_(MintedNFTokens=3, BurnedNFTokens=2), lambda s, o: drop_amendment(s, "NonFungibleTokensV1_1")),
            "ELIGIBLE",
            "",
            OK_ALL,
        ),
        ("nft_owned", nft_page, "BLOCKED_NFT_OWNED", "BLOCKED_NFT_OWNED", oc_off),
        ("too_soon", set_(Sequence=view_seq - L.SEQ_DELTA + 1), "BLOCKED_TOO_SOON", "BLOCKED_TOO_SOON", OK_ALL),
        ("boundary_too_soon", set_(Sequence=view_seq - L.SEQ_DELTA), "ELIGIBLE", "", OK_ALL),
        (
            "too_soon_nft",
            set_(FirstNFTokenSequence=view_seq - L.SEQ_DELTA - 1, MintedNFTokens=2, BurnedNFTokens=2),
            "BLOCKED_TOO_SOON_NFT",
            "BLOCKED_TOO_SOON_NFT",
            OK_ALL,
        ),
        (
            "obligation",
            lambda s, o: owner_dir(s, o["Account"], ["Ticket", "Check"]),
            "BLOCKED_OBLIGATION",
            "BLOCKED_OBLIGATION",
            oc_off,
        ),
        (
            "too_big",
            lambda s, o: owner_dir(s, o["Account"], ["Ticket"] * (L.MAX_DELETABLE_DIR_ENTRIES + 1)),
            "BLOCKED_TOO_BIG",
            "BLOCKED_TOO_BIG",
            oc_off,
        ),
        (
            "boundary_too_big",
            lambda s, o: owner_dir(s, o["Account"], ["Ticket"] * L.MAX_DELETABLE_DIR_ENTRIES),
            "ELIGIBLE",
            "",
            oc_off,
        ),
        (
            "order_obligation_first",
            lambda s, o: owner_dir(s, o["Account"], ["Check"] + ["Ticket"] * (L.MAX_DELETABLE_DIR_ENTRIES + 1)),
            "BLOCKED_OBLIGATION",
            "BLOCKED_OBLIGATION|BLOCKED_TOO_BIG",
            oc_off,
        ),
        (
            "order_too_big_first",
            lambda s, o: owner_dir(s, o["Account"], ["Ticket"] * (L.MAX_DELETABLE_DIR_ENTRIES + 1) + ["Check"]),
            "BLOCKED_TOO_BIG",
            "BLOCKED_OBLIGATION|BLOCKED_TOO_BIG",
            oc_off,
        ),
        (
            "order_fee_before_nft",
            set_(Balance=inc - 1, MintedNFTokens=1),
            "BLOCKED_FEE",
            "BLOCKED_FEE|BLOCKED_NFT_ISSUED",
            {**OK_ALL, "total_coins": False},
        ),
        ("reconcile_total_coins", set_(Balance=2 * inc + 1), "ELIGIBLE", "", {**OK_ALL, "total_coins": False}),
        ("reconcile_owner_count", set_(OwnerCount=1), "ELIGIBLE", "", oc_off),
    ]


def run(snapdir, only=None):
    data, rows, header, public, manifest = C.load(snapdir)
    base_snap = ld.Snapshot(rows)
    _, inc = ld.fees_of(base_snap)
    view_seq, tc = header["ledger_index"] + 1, C.total_coins(header)
    target = pick_target(base_snap, inc)
    out = []
    for name, mutate, want_cls, want_reasons, want_ok in controls(view_seq, inc):
        if only and name != only:
            continue
        snap = ld.Snapshot(rows, base_snap.defs)
        obj = snap.objs[target]
        mutate(snap, obj)
        census_rows, summary = L.census(snap, header["ledger_index"], tc)
        r = next(x for x in census_rows if x["account"] == ld.h(obj["Account"]))
        ok = r["class"] == want_cls and r["reasons"] == want_reasons and summary["ok"] == want_ok
        out.append(
            {
                "name": name,
                "target": ld.h(obj["Account"]),
                "expect": {"class": want_cls, "reasons": want_reasons, "ok": want_ok},
                "got": {"class": r["class"], "reasons": r["reasons"], "ok": summary["ok"]},
                "verdict": "ok" if ok else "FAIL",
            }
        )
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot")
    ap.add_argument("--json")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args(argv)
    if a.list:
        for c in controls(0, 0):
            print(c[0], c[2])
        return 0
    res = run(a.snapshot, a.only)
    for r in res:
        e, g = r["expect"], r["got"]
        print(
            f"CONTROL {r['name']} {r['verdict']} target={r['target']} expect={e['class']}[{e['reasons'] or '-'}] "
            f"got={g['class']}[{g['reasons'] or '-'}] reconcile={json.dumps(g['ok'], sort_keys=True)}"
        )
    bad = sum(r["verdict"] != "ok" for r in res)
    neg = sum(1 for r in res if r["expect"]["class"] != "ELIGIBLE" or r["expect"]["ok"] != OK_ALL)
    print(f"RESULT {'PASS' if not bad and res else 'FAIL'} controls={len(res)} negative={neg} failed={bad}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, sort_keys=True, indent=1)
            fh.write("\n")
    return 0 if not bad and res else 1


if __name__ == "__main__":
    sys.exit(main())
