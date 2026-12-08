#!/usr/bin/env python3
"""Public-RPC crosscheck of a dirgraph snapshot: re-fetch sampled directories at the same ledger hash.

Draws --n directories (seeded: random.Random(--seed or the pinned ledger hash).sample over the sorted
directory roots in the audit's summary.json) and, for every page of each sampled directory (root plus
IndexNext chain as audited), asks https://rpc.testnet.postfiat.org/ for
`ledger_entry {index, ledger_hash: <pinned>, binary: true}`. A page MATCHES when the public answer is
for the pinned ledger hash and its node_binary equals the snapshot's data byte for byte; a directory
matches when all of its pages match. Read-only allowlist, at most --rate requests/s (default 0.5).

Prints one DIR line per sampled directory and `RESULT sampled=N matched=M pages=P`; writes --json.
Exit 0 iff every sampled directory matched and N >= --n.

Usage: ./crosscheck_dirgraph.py SNAPSHOT_DIR --summary OUT/summary.json [--n 50] [--seed S] [--json F]
"""

import argparse
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "statehash"))
import audit_dirgraph as ad  # noqa: E402
import collect_statehash as C  # noqa: E402
import lib_dirgraph as lg  # noqa: E402

cf = C.cf


def page_keys(root, pages):
    return [lg.h(lg.k_page(bytes.fromhex(root), n)) for n in pages]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot")
    ap.add_argument("--summary", required=True)
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--seed")
    ap.add_argument("--rate", type=float, default=0.5)
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    rows, header = ad.load(a.snapshot)
    data = {r["index"]: r["data"] for r in rows}
    snap = lg.Snapshot(rows)
    _, _, info = lg.audit(snap)
    seed = a.seed or header["ledger_hash"]
    roots = sorted(lg.h(r) for r in info)
    with open(a.summary, encoding="utf-8") as fh:
        listed = sorted(d[0] for d in json.load(fh)["directories_list"])
    if listed != roots:
        raise SystemExit("summary.json directory list differs from this snapshot's audit")
    sample = random.Random(seed).sample(roots, min(a.n, len(roots)))
    print(f"SAMPLE seed={seed} population={len(roots)} n={len(sample)} ledger_hash={header['ledger_hash']}")
    rpc = cf.Rpc(C.https_transport(), print, a.rate, 5, 2.0, allow={"ledger_entry"})
    out, matched, npages = [], 0, 0
    for root in sample:
        i = info[bytes.fromhex(root)]
        res = []
        for pk in page_keys(root, [n for n, _ in i["pages"]]):
            npages += 1
            try:
                r = rpc.call(
                    "ledger_entry", {"index": pk, "ledger_hash": header["ledger_hash"], "binary": True}
                )
                ok = (
                    str(r.get("ledger_hash", "")).upper() == header["ledger_hash"]
                    and str(r.get("node_binary", "")).upper() == data[pk]
                )
                res.append({"page": pk, "ok": ok, "public_ledger_hash": r.get("ledger_hash")})
            except (cf.GaveUp, cf.RpcError) as e:
                res.append({"page": pk, "ok": False, "error": f"{type(e).__name__}: {e}"})
        good = all(p["ok"] for p in res)
        matched += good
        print(
            f"DIR {root} kind={i['kind']} pages={len(res)} entries={i['entries']} "
            f"{'MATCH' if good else 'MISMATCH'}"
        )
        out.append({"root": root, "kind": i["kind"], "entries": i["entries"], "ok": good, "pages": res})
    print(
        f"RESULT sampled={len(sample)} matched={matched} pages={npages} rpc_calls={rpc.calls} "
        f"retries={rpc.retried}"
    )
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "seed": seed,
                    "ledger_hash": header["ledger_hash"],
                    "ledger_index": header["ledger_index"],
                    "population": len(roots),
                    "sampled": out,
                },
                fh,
                sort_keys=True,
                indent=1,
            )
            fh.write("\n")
    return 0 if matched == len(sample) >= a.n else 1


if __name__ == "__main__":
    sys.exit(main())
