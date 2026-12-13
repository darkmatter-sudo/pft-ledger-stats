#!/usr/bin/env python3
"""AccountDelete eligibility + reserve census of a packed snapshot (offline, stdlib only).

Integrity first (printed as CHECK lines): state.jsonl.gz sha256 == MANIFEST, rows == MANIFEST rows,
account_hash recomputed from every object == pinned header == public RPC header, total_coins read from
the 118-byte binary header. Then every AccountRoot is classified (lib_delres) and three reconciliations
must hold: total_coins == account balances + PFT held in Escrow/PayChannel; every OwnerCount == the
reserve units of the objects it owns; class totals == all accounts / balances / locked reserve.

Writes OUT/census.csv (one row per account, sorted by AccountID) and OUT/summary.json.
Exit 0 iff every CHECK is ok.

Usage: ./census_delres.py SNAPSHOT_DIR --out OUT
"""

import argparse
import csv
import gzip
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_delres as L  # noqa: E402

ld = L.ld
FIELDS = (
    "account",
    "class",
    "reasons",
    "balance",
    "owner_count",
    "reserve",
    "locked",
    "recoverable",
    "sequence",
    "dir_entries",
    "deletable_entries",
    "blocking",
    "nft_pages",
    "minted",
    "burned",
)


def load(snapdir):
    with open(os.path.join(snapdir, "state.jsonl.gz"), "rb") as fh:
        data = gzip.decompress(fh.read())
    rows = [json.loads(x) for x in data.decode().splitlines() if x]
    with open(os.path.join(snapdir, "header.json"), encoding="utf-8") as fh:
        header = json.load(fh)
    with open(os.path.join(snapdir, "public-header.json"), encoding="utf-8") as fh:
        public = json.load(fh)
    with open(os.path.join(snapdir, "MANIFEST.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    return data, rows, header, public, manifest


def total_coins(header):
    return int.from_bytes(bytes.fromhex(header["header_hex"])[4:12], "big")


def integrity(data, rows, header, public, manifest):
    st = manifest["files"]["state.jsonl"]
    acct_hash = ld.account_hash(rows)
    return [
        ("state_sha256", hashlib.sha256(data).hexdigest() == st["sha256"], st["sha256"]),
        ("state_rows", len(rows) == st["rows"], f"{len(rows)} / {st['rows']}"),
        ("account_hash_recomputed", acct_hash == header["account_hash"], acct_hash),
        (
            "public_header",
            public["account_hash"] == header["account_hash"] and public["ledger_hash"] == header["ledger_hash"],
            public["ledger_hash"],
        ),
    ]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    data, rows, header, public, manifest = load(a.snapshot)
    checks = integrity(data, rows, header, public, manifest)
    snap = ld.Snapshot(rows)
    checks.append(("decode", not snap.errors, f"{len(snap.errors)} errors"))
    census_rows, summary = L.census(snap, header["ledger_index"], total_coins(header))
    summary["ledger_hash"] = header["ledger_hash"]
    summary["account_hash"] = header["account_hash"]
    summary["close_time_iso"] = header["close_time_iso"]
    summary["objects"] = len(rows)
    for name, ok in summary["ok"].items():
        checks.append((f"reconcile_{name}", ok, json.dumps(summary["checks"][name], sort_keys=True)))
    checks.append(("rules_DeletableAccounts", summary["rules"]["DeletableAccounts"], "amendment enabled"))
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "census.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(census_rows)
    summary["integrity"] = {n: ok for n, ok, _ in checks}
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, sort_keys=True, indent=1)
        fh.write("\n")
    print(
        f"PIN ledger_index={header['ledger_index']} view_seq={summary['view_seq']} "
        f"ledger_hash={header['ledger_hash']} objects={len(rows)} accounts={summary['accounts']}"
    )
    print(f"FEES reserve_base={summary['reserve_base']} reserve_increment={summary['reserve_increment']}")
    print("RULES " + " ".join(f"{k}={'on' if v else 'off'}" for k, v in summary["rules"].items()))
    for c in L.CLASSES:
        t = summary["classes"][c]
        print(
            f"CLASS {c} accounts={t['accounts']} balance={t['balance']} locked={t['locked']} "
            f"recoverable={t['recoverable']} blocking={json.dumps(t['blocking'], sort_keys=True)}"
        )
    for r, n in summary["by_reason"].items():
        print(f"REASON {r} accounts={n}")
    bad = 0
    for name, ok, detail in checks:
        print(f"CHECK {name} {'ok' if ok else 'FAIL'} {detail}")
        bad += not ok
    print(f"RESULT {'PASS' if not bad else 'FAIL'} checks={len(checks)} failed={bad}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
