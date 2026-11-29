#!/usr/bin/env python3
"""Cut the pytest fixture (tests/fixtures/skiplist/record.jsonl) out of a real skiplist record.

Every answer in the fixture is copied unchanged from the record. Only the "meta" line is narrowed
so that an offline `recent` run needs just the fixture: samples = [T], history floors = T-3-MARGIN
(so entries T-3 .. T-1 are in history and the other 253 are OUT_OF_HISTORY).

Kept answers (both sources unless noted): recent list at T; headers T-3 .. T-1; the long page of T
(current page) and the headers of its two newest flag ledgers from the public RPC; long page 0
(public).

The committed fixture is cut from skiplist/data/run-01/record.jsonl.gz.

Usage: python3 skiplist/make_fixture_skiplist.py RECORD(.jsonl[.gz]) tests/fixtures/skiplist/record.jsonl
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pft_skiplist import FLAG, MARGIN, PAGE_SHIFT, Record, Source, page_keylet, recent_keylet  # noqa: E402


def main(src, dst):
    rec = Record(offline=src)
    meta = rec.get("meta")
    at = meta["at"]
    page = (at - 1) >> PAGE_SHIFT
    keep = {}
    for name in ("local", "public"):
        s = Source(name, None, rec, None)
        keep[s.key("ledger_entry", {"index": recent_keylet(), "ledger_index": at})] = None
        keep[s.key("ledger_entry", {"index": page_keylet(page << PAGE_SHIFT), "ledger_index": at})] = None
        for seq in range(at - 3, at):
            keep[s.key("ledger", {"ledger_index": seq, "transactions": False})] = None
    pub = Source("public", None, rec, None)
    keep[pub.key("ledger_entry", {"index": page_keylet(0), "ledger_index": at})] = None
    newest = (at - 1) - (at - 1) % FLAG
    for seq in (newest, newest - FLAG):
        keep[pub.key("ledger", {"ledger_index": seq, "transactions": False})] = None
    floor = at - 3 - MARGIN
    mini = {
        "at": at,
        "seed": meta["seed"],
        "floors": {"local": floor, "public": floor},
        "overlap": [floor + MARGIN, at],
        "samples": [at],
    }
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w") as fh:
        fh.write(json.dumps({"k": "meta", "r": mini}, sort_keys=True) + "\n")
        for k in keep:
            v = rec.get(k)
            if v is None:
                raise SystemExit(f"record lacks {k}")
            fh.write(json.dumps({"k": k, "r": v}, sort_keys=True) + "\n")
    print(f"wrote {dst}: {len(keep) + 1} lines, T={at}, page {page}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
