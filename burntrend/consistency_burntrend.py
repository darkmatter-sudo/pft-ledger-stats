#!/usr/bin/env python3
"""Fee burn consistency: committed per-transaction fees vs header total_coins deltas (offline, stdlib only).

For each committed ~24 h window with exact per-transaction fee data, between two header points S and T
(both from extract_points.py output), from git blobs at the pinned commit:
  coverage   the window's ledger list holds every ledger S+1..T exactly once
  fee sum    sum(fee_drops) over every transaction with S < ledger_index <= T
  burn       total_coins(S) - total_coins(T)
MATCH iff fee sum == burn to the drop. Each line prints every input. Exit 0 iff every window is MATCH with
full coverage.

Usage: ./consistency_burntrend.py --repo DIR --points points.json
"""

import argparse
import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract_points as E  # noqa: E402

# name, start ledger S, end ledger T, ledger-list file, per-tx fee file (both CSV with ledger_index; fee_drops)
WINDOWS = (
    ("acctchurn", 7570042, 7598607, "acctchurn/data/fees-ledgers.csv", "acctchurn/data/fees-tx.csv"),
    ("payflow", 7685509, 7714380, "payflow/data/tx/ledgers.csv", "payflow/data/tx/tx.csv"),
)


def read_csv(repo, commit, path):
    """-> (blob sha, rows) of a CSV file at commit."""
    sha = E.git(repo, "rev-parse", f"{commit}:{path}").decode().strip()
    text = E.git(repo, "cat-file", "blob", sha).decode("utf-8")
    return sha, list(csv.DictReader(io.StringIO(text)))


def check_window(s, t, ledger_rows, tx_rows, points):
    """-> dict with every input and the verdict."""
    want = set(range(s + 1, t + 1))
    seen = [int(r["ledger_index"]) for r in ledger_rows if s < int(r["ledger_index"]) <= t]
    missing = len(want - set(seen))
    dupes = len(seen) - len(set(seen))
    fees = [int(r["fee_drops"]) for r in tx_rows if s < int(r["ledger_index"]) <= t]
    fee_sum = sum(fees)
    ps, pt = points.get(s), points.get(t)
    burn = ps["total_coins"] - pt["total_coins"] if ps and pt else None
    ok = missing == 0 and dupes == 0 and burn is not None and fee_sum == burn
    return {"s": s, "t": t, "ledgers_expected": len(want), "ledgers_seen": len(seen), "missing": missing,
            "dupes": dupes, "n_tx": len(fees), "fee_sum": fee_sum,
            "tc_s": ps["total_coins"] if ps else None, "tc_t": pt["total_coins"] if pt else None,
            "src_s": ps["source"] if ps else None, "src_t": pt["source"] if pt else None,
            "burn": burn, "verdict": "MATCH" if ok else "MISMATCH"}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--points", required=True)
    a = ap.parse_args()
    with open(a.points, encoding="utf-8") as f:
        doc = json.load(f)
    commit = doc["commit"]
    points = {p["ledger_index"]: p for p in doc["points"]}
    print(f"PIN commit={commit} points={len(points)}")
    fails = 0
    for name, s, t, lpath, tpath in WINDOWS:
        lsha, lrows = read_csv(a.repo, commit, lpath)
        tsha, trows = read_csv(a.repo, commit, tpath)
        r = check_window(s, t, lrows, trows, points)
        print(f"INPUT {name} ledgers={lpath}@{lsha[:12]} tx={tpath}@{tsha[:12]} "
              f"S={s} from {r['src_s']} T={t} from {r['src_t']}")
        print(f"COVERAGE {name} ledgers {s + 1}..{t} expected={r['ledgers_expected']} seen={r['ledgers_seen']} "
              f"missing={r['missing']} dupes={r['dupes']}")
        diff = None if r["burn"] is None else r["fee_sum"] - r["burn"]
        print(f"{r['verdict']} {name} fee_sum={r['fee_sum']} (n_tx={r['n_tx']}) "
              f"burn={r['tc_s']}-{r['tc_t']}={r['burn']} diff={diff}")
        fails += r["verdict"] != "MATCH"
    print(f"CONSISTENCY windows={len(WINDOWS)} fails={fails}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
