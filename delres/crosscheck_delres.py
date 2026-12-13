#!/usr/bin/env python3
"""Public-RPC cross-check of the delres census at the pinned ledger hash (read-only, stdlib only).

A seeded sample of accounts (every non-ELIGIBLE class up to --per-class accounts, the rest ELIGIBLE,
--n in total) is re-read from https://rpc.testnet.postfiat.org/ with `account_info` and
`account_objects` (every page) at the pinned ledger_hash; FeeSettings and Amendments come from
`ledger_entry` at the same hash. From that public data alone the inputs of every check are rebuilt
(balance, Sequence, Flags, RegularKey, NFT counters, owner-directory entry types in order, NFT page
count, SignerList presence) and classified with lib_delres.classify. Two separate counts:
  input mismatches  a public input differs from the census row (balance, sequence, owner_count,
                    minted, burned, nft_pages, dir_entries, blocking)
  class mismatches  the class or reason list computed from public data differs from the census
Exit 0 iff both are 0 and every request succeeded. At most 0.5 request/s.

Usage: ./crosscheck_delres.py SNAPSHOT_DIR --census OUT/census.csv [--n 50] [--seed 20261213] [--json F]
"""

import argparse
import csv
import json
import os
import random
import sys
import time
import urllib.request
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "state"))
import analyze as st  # noqa: E402
import lib_delres as L  # noqa: E402

PUBLIC_RPC = "https://rpc.testnet.postfiat.org/"
FEE_INDEX = "4BC50C9B0D8515D3EAAE1E74B29A95804346C491EE1A95BF25E4AAB854A6A651"
AMENDMENTS_INDEX = "7DB0788C020F02780A673DC74757F23823FA3014C1866E72CC4CD8B226CD6EF4"
COMPARE = ("balance", "sequence", "owner_count", "minted", "burned", "nft_pages", "dir_entries", "blocking")


class Public:
    def __init__(self, url, interval, retries=4):
        self.url, self.interval, self.retries, self.last, self.calls = url, interval, retries, 0.0, 0

    def call(self, method, params):
        body = json.dumps({"method": method, "params": [params]}).encode()
        for attempt in range(self.retries + 1):
            wait = self.last + self.interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.calls += 1
            try:
                req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    res = json.load(r)["result"]
            except (OSError, ValueError, KeyError) as e:
                err = str(e)
            else:
                if res.get("status") == "success":
                    return res
                err = res.get("error", "unknown")
            if attempt == self.retries:
                raise RuntimeError(f"{method}: {err}")
            time.sleep(2 * (attempt + 1))
        raise AssertionError("unreachable")


def sample(rows, n, per_class, seed):
    rnd = random.Random(seed)
    by = {c: sorted(r["account"] for r in rows if r["class"] == c) for c in L.CLASSES}
    pick = []
    for c in L.CLASSES[1:]:
        pick += rnd.sample(by[c], min(per_class, len(by[c])))
    pick += rnd.sample(by["ELIGIBLE"], max(0, min(n - len(pick), len(by["ELIGIBLE"]))))
    return sorted(pick)


def public_rules_fees(pub, lh):
    fee = pub.call("ledger_entry", {"index": FEE_INDEX, "ledger_hash": lh})["node"]
    if "ReserveBaseDrops" in fee:
        fees = (int(fee["ReserveBaseDrops"]), int(fee["ReserveIncrementDrops"]))
    else:
        fees = (int(fee["ReserveBase"]), int(fee["ReserveIncrement"]))
    am = pub.call("ledger_entry", {"index": AMENDMENTS_INDEX, "ledger_hash": lh})["node"]
    en = {bytes.fromhex(x) for x in am.get("Amendments", [])}
    has = lambda name: L.amendment_id(name) in en  # noqa: E731
    rules = {
        "DeletableAccounts": has("DeletableAccounts"),
        "NonFungibleTokensV1": has("NonFungibleTokensV1") or has("NonFungibleTokensV1_1"),
        "fixNFTokenRemint": has("fixNFTokenRemint"),
        "LendingProtocol": has("LendingProtocol"),
    }
    return rules, fees


def public_inputs(pub, lh, address):
    ad = pub.call("account_info", {"account": address, "ledger_hash": lh})["account_data"]
    objs, marker = [], None
    while True:
        p = {"account": address, "ledger_hash": lh, "limit": 400}
        if marker is not None:
            p["marker"] = marker
        res = pub.call("account_objects", p)
        objs += [o["LedgerEntryType"] for o in res["account_objects"]]
        marker = res.get("marker")
        if marker is None:
            break
    acct = {
        "Balance": int(ad["Balance"]),
        "Sequence": ad["Sequence"],
        "Flags": ad.get("Flags", 0),
        "OwnerCount": ad.get("OwnerCount", 0),
    }
    for f in ("MintedNFTokens", "BurnedNFTokens", "FirstNFTokenSequence", "RegularKey") + L.PSEUDO_FIELDS:
        if f in ad:
            acct[f] = ad[f]
    nft_pages = sum(1 for t in objs if t == "NFTokenPage")
    types = [t for t in objs if t != "NFTokenPage"]  # owner-directory entries, in directory order
    return acct, types, nft_pages


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot")
    ap.add_argument("--census", required=True)
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--per-class", type=int, default=10)
    ap.add_argument("--seed", type=int, default=20261213)
    ap.add_argument("--interval", type=float, default=2.0, help="seconds between requests (>= 2)")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if a.interval < 2.0:
        raise SystemExit("--interval below 2 s (0.5 request/s) is not allowed")
    with open(os.path.join(a.snapshot, "header.json"), encoding="utf-8") as fh:
        header = json.load(fh)
    lh, view_seq = header["ledger_hash"], header["ledger_index"] + 1
    with open(a.census, encoding="utf-8") as fh:
        rows = {r["account"]: r for r in csv.DictReader(fh)}
    pick = sample(list(rows.values()), a.n, a.per_class, a.seed)
    print(
        f"SAMPLE n={len(pick)} seed={a.seed} per_class={a.per_class} ledger_hash={lh} "
        f"classes={json.dumps(dict(Counter(rows[x]['class'] for x in pick)), sort_keys=True)}"
    )
    pub = Public(PUBLIC_RPC, a.interval)
    rules, fees = public_rules_fees(pub, lh)
    print(f"PUBLIC rules={json.dumps(rules, sort_keys=True)} fees={list(fees)}")
    results, input_mm, class_mm, errors = [], 0, 0, 0
    for aid in pick:
        r, addr = rows[aid], st.account_id_to_address(aid)
        try:
            acct, types, nft_pages = public_inputs(pub, lh, addr)
        except RuntimeError as e:
            errors += 1
            print(f"ERROR {addr} {e}")
            results.append({"account": aid, "address": addr, "error": str(e)})
            continue
        has_signers = "SignerList" in types
        cls, reasons, det = L.classify(acct, types, nft_pages, has_signers, rules, fees, view_seq)
        got = {
            "balance": str(acct["Balance"]),
            "sequence": str(acct["Sequence"]),
            "owner_count": str(acct["OwnerCount"]),
            "minted": str(acct.get("MintedNFTokens", 0)),
            "burned": str(acct.get("BurnedNFTokens", 0)),
            "nft_pages": str(nft_pages),
            "dir_entries": str(len(types)),
            "blocking": ";".join(f"{t}={n}" for t, n in sorted(det["blocking"].items())),
        }
        diff = [f for f in COMPARE if got[f] != r[f]]
        cdiff = cls != r["class"] or "|".join(reasons) != r["reasons"]
        input_mm += bool(diff)
        class_mm += cdiff
        verdict = "MATCH" if not diff and not cdiff else "MISMATCH"
        print(f"{verdict} {addr} census={r['class']} public={cls} reasons={'|'.join(reasons) or '-'} diff={diff}")
        results.append({"account": aid, "address": addr, "census": r["class"], "public": cls, "diff": diff})
    same_rules = rules == json.load(open(os.path.join(os.path.dirname(a.census), "summary.json")))["rules"]
    ok = not input_mm and not class_mm and not errors and same_rules and len(pick) >= 50
    print(
        f"RESULT {'PASS' if ok else 'FAIL'} sampled={len(pick)} input_mismatches={input_mm} "
        f"class_mismatches={class_mm} errors={errors} rules_match={same_rules} public_calls={pub.calls}"
    )
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(
                {"ledger_hash": lh, "seed": a.seed, "rules": rules, "fees": list(fees), "results": results},
                fh,
                sort_keys=True,
                indent=1,
            )
            fh.write("\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
