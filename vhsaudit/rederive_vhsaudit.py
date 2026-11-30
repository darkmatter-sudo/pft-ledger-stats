#!/usr/bin/env python3
"""Independent recount of the five hand-derivation rows in results.json, straight from the raw record
with plain loops (does not import lib_vhsaudit or analyze_vhsaudit).

  rederive_vhsaudit.py --data DIR --results results.json

For each row (poll n, master key, signing key, calculation time c):
  1. every validation line -> per ledger hash: ledger index, earliest receipt, signing keys with receipt
  2. keep hashes with more than one signing key; per ledger index keep the earliest-seen hash
  3. bucket = kept hashes first seen in (c - 3610, c - 10]
  4. missed = bucket hashes the signing key had not validated by c
and compares total/missed with the analyzer's numbers and with the VHS answer in vhs/poll-NNN.json.
"""

import argparse
import gzip
import json
import os
import sys


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True)
    p.add_argument("--results", required=True)
    a = p.parse_args(argv)
    with open(a.results) as fh:
        rows = json.load(fh)["derivations"]
    path = os.path.join(a.data, "record.ndjson.gz")
    opener = gzip.open if os.path.exists(path) else open
    path = path if os.path.exists(path) else os.path.join(a.data, "record.ndjson")
    hashes = {}
    key_of = {}
    with opener(path, "rt") as fh:
        for line in fh:
            o = json.loads(line)
            if o["ev"] == "session":
                key_of = {}
            elif o["ev"] == "key":
                key_of[o["id"]] = o["sk"]
            elif o["ev"] == "v":
                sk = key_of[o["k"]]
                e = hashes.get(o["h"])
                if e is None:
                    e = hashes[o["h"]] = {"li": o["li"], "first": o["t"], "keys": {}}
                if o["t"] < e["first"]:
                    e["first"] = o["t"]
                if sk not in e["keys"] or o["t"] < e["keys"][sk]:
                    e["keys"][sk] = o["t"]
    pick = {}
    for h, e in hashes.items():
        if len(e["keys"]) < 2:
            continue
        if e["li"] not in pick:
            pick[e["li"]] = h
        else:
            cur = hashes[pick[e["li"]]]
            if (e["first"], h) < (cur["first"], pick[e["li"]]):
                pick[e["li"]] = h
    bad = 0
    for r in rows:
        c, sk = r["c"], r["sk"]
        total = 0
        missed = []
        for li, h in pick.items():
            e = hashes[h]
            if c - 3610 < e["first"] <= c - 10:
                total += 1
                if e["keys"].get(sk, float("inf")) > c:
                    missed.append(li)
        missed.sort()
        with open(os.path.join(a.data, "vhs", f"poll-{r['poll']:03d}.json"), "rb") as fh:
            vals = json.loads(fh.read())["validators"]
        v = [x for x in vals if (x.get("master_key") or x["signing_key"]) == r["key"]][0]
        same = total == r["total"] and len(missed) == r["missed"] and missed == sorted(r["miss"])
        bad += 0 if same else 1
        print(
            f"poll {r['poll']} {r['key']} c={c:.3f}: recount total={total} missed={len(missed)} "
            f"{missed[:20]}{' ...' if len(missed) > 20 else ''} | "
            f"analyzer total={r['total']} missed={r['missed']} "
            f"-> {'SAME' if same else 'DIFFERENT'} | VHS total={v['agreement_1h']['total']} "
            f"missed={v['agreement_1h']['missed']} | class {r['cls']}"
        )
    print(f"rederived {len(rows)} rows: {len(rows) - bad} same as analyzer, {bad} different")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
