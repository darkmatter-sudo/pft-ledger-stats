#!/usr/bin/env python3
"""Pack a complete statehash snapshot (RAW_DIR, has MANIFEST.json) into a committable dirgraph snapshot.

Copies header.json, public-header.json and MANIFEST.json, gzips state.jsonl (mtime 0, so the .gz is
reproducible), writes pages.json (objects and marker presence per saved ledger_data page, read from
RAW_DIR/pages/full-*.json) and SHA256SUMS over the packed files. Refuses an incomplete snapshot.

Usage: ./pack_dirgraph.py RAW_DIR OUT_DIR
"""

import gzip
import hashlib
import json
import os
import shutil
import sys

FILES = ("header.json", "public-header.json", "MANIFEST.json", "pages.json", "state.jsonl.gz")


def main(argv=None):
    raw, out = (argv or sys.argv[1:])[:2]
    if not os.path.exists(os.path.join(raw, "MANIFEST.json")):
        raise SystemExit(f"{raw} has no MANIFEST.json: incomplete snapshot")
    os.makedirs(out, exist_ok=True)
    for n in ("header.json", "public-header.json", "MANIFEST.json"):
        shutil.copyfile(os.path.join(raw, n), os.path.join(out, n))
    with open(os.path.join(raw, "state.jsonl"), "rb") as fh:
        data = fh.read()
    with open(os.path.join(out, "state.jsonl.gz"), "wb") as fh:
        fh.write(gzip.compress(data, mtime=0))
    pages, pd = [], os.path.join(raw, "pages")
    for n in sorted(os.listdir(pd)):
        with open(os.path.join(pd, n), encoding="utf-8") as fh:
            p = json.load(fh)
        pages.append(
            {
                "file": n,
                "ledger_hash": p["ledger_hash"],
                "objects": len(p["state"]),
                "marker": p.get("marker") is not None,
            }
        )
    with open(os.path.join(out, "pages.json"), "w", encoding="utf-8") as fh:
        json.dump({"pages": pages}, fh, sort_keys=True, indent=1)
        fh.write("\n")
    with open(os.path.join(out, "SHA256SUMS"), "w", encoding="utf-8") as fh:
        for n in FILES:
            with open(os.path.join(out, n), "rb") as f:
                fh.write(f"{hashlib.sha256(f.read()).hexdigest()}  {n}\n")
    print(f"PACKED {out} pages={len(pages)} objects={sum(p['objects'] for p in pages)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
