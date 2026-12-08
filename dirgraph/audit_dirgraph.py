#!/usr/bin/env python3
"""Snapshot integrity + directory-graph audit of one pinned ledger (read-only, stdlib only, offline).

SNAPSHOT_DIR is a packed dirgraph snapshot (see snapshot_dirgraph.sh): header.json (pinned ledger),
public-header.json (same index from the public RPC), pages.json (objects per ledger_data page),
state.jsonl.gz ({index, data} rows) and MANIFEST.json. Integrity checks, printed as CHECK lines:

  paged objects == unique objects == MANIFEST objects (no index twice across pages)
  state.jsonl sha256 == MANIFEST (the uncompressed rows the statehash collector wrote)
  account_hash recomputed from every (index, data) == pinned header account_hash == public header

Then the audit (lib_dirgraph) runs and writes OUT/summary.json and OUT/violations.csv (every row).
Exit 0 iff every integrity check passes and there are 0 violations; 1 otherwise.

Usage: ./audit_dirgraph.py SNAPSHOT_DIR --out DIR
"""

import argparse
import csv
import gzip
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_dirgraph as lg  # noqa: E402


def load(d):
    """(rows, header) of a packed snapshot directory (state.jsonl.gz or state.jsonl)."""
    gz = os.path.join(d, "state.jsonl.gz")
    if os.path.exists(gz):
        with gzip.open(gz, "rt", encoding="utf-8") as fh:
            text = fh.read()
    else:
        with open(os.path.join(d, "state.jsonl"), encoding="utf-8") as fh:
            text = fh.read()
    with open(os.path.join(d, "header.json"), encoding="utf-8") as fh:
        header = json.load(fh)
    header["_state_sha256"] = hashlib.sha256(text.encode()).hexdigest()
    return [json.loads(x) for x in text.splitlines() if x], header


def integrity(d, rows, header):
    """[(name, ok, detail)]"""
    with open(os.path.join(d, "MANIFEST.json"), encoding="utf-8") as fh:
        man = json.load(fh)
    with open(os.path.join(d, "public-header.json"), encoding="utf-8") as fh:
        pub = json.load(fh)
    with open(os.path.join(d, "pages.json"), encoding="utf-8") as fh:
        pages = json.load(fh)
    paged = sum(p["objects"] for p in pages["pages"])
    unique = len({r["index"] for r in rows})
    root = lg.account_hash(rows)
    return [
        (
            "pin",
            man["ledger_hash"] == header["ledger_hash"] and man["ledger_index"] == header["ledger_index"],
            f"ledger_index={header['ledger_index']} ledger_hash={header['ledger_hash']}",
        ),
        (
            "paged_eq_unique",
            paged == unique == len(rows) == man["objects"],
            f"pages={len(pages['pages'])} paged={paged} unique={unique} rows={len(rows)} "
            f"manifest={man['objects']}",
        ),
        (
            "state_sha256",
            header["_state_sha256"] == man["files"]["state.jsonl"]["sha256"],
            f"state.jsonl sha256={header['_state_sha256']}",
        ),
        (
            "account_hash_recomputed",
            root == header["account_hash"],
            f"recomputed={root} header={header['account_hash']}",
        ),
        (
            "public_header",
            bool(pub.get("validated"))
            and pub.get("ledger_hash") == header["ledger_hash"]
            and pub.get("account_hash") == header["account_hash"],
            f"public {pub.get('source')} validated={pub.get('validated')} "
            f"ledger_hash={pub.get('ledger_hash')} "
            f"account_hash={pub.get('account_hash')}",
        ),
    ]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    rows, header = load(a.snapshot)
    checks = integrity(a.snapshot, rows, header)
    for name, ok, detail in checks:
        print(f"CHECK {name} {'ok' if ok else 'FAIL'} {detail}")
    snap = lg.Snapshot(rows)
    fees = lg.fees_of(snap)
    v, stats, info = lg.audit(snap, fees)
    os.makedirs(a.out, exist_ok=True)
    stats.update(
        ledger_index=header["ledger_index"],
        ledger_hash=header["ledger_hash"],
        reserve_base=fees[0] if fees else None,
        reserve_increment=fees[1] if fees else None,
        violations=len(v),
        integrity={n: ok for n, ok, _ in checks},
    )
    stats["directories_list"] = sorted(
        [lg.h(r), i["kind"], len(i["pages"]), i["entries"]] for r, i in info.items()
    )
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(stats, fh, sort_keys=True, indent=1)
        fh.write("\n")
    with open(os.path.join(a.out, "violations.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, ["reason", "type", "key", "detail"], lineterminator="\n")
        w.writeheader()
        for r in v:
            w.writerow({**r, "detail": str(r["detail"])})
    for k in (
        "objects",
        "accounts",
        "directories",
        "directory_pages",
        "entries",
        "by_kind",
        "pages_per_dir",
        "entries_per_page",
        "owner_count_total",
        "owner_count_computed",
        "accounts_with_owner_count",
        "below_reserve",
    ):
        print(f"STAT {k}={json.dumps(stats[k], sort_keys=True)}")
    for e, p, kind, r in stats["largest"][:5]:
        print(f"LARGEST {r} kind={kind} pages={p} entries={e}")
    for r in v:
        print(f"VIOLATION {r['reason']} {r['type']} {r['key']} {r['detail']}")
    bad = sum(not ok for _, ok, _ in checks)
    print(f"RESULT integrity_fail={bad} violations={len(v)}")
    return 0 if bad == 0 and not v else 1


if __name__ == "__main__":
    sys.exit(main())
