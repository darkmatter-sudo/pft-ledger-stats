#!/usr/bin/env python3
"""Inventory every committed full-state snapshot at one pinned commit, plus the fresh one (stdlib only).

Reads git blobs at --pin (never the working tree):
  json    any tracked `*.jsonl` / `*.jsonl.gz` whose first line is a `pft-state-snapshot/1` header
  binary  any tracked `header.json` with format `pft-statehash-snapshot/1` that has a sibling
          `state.jsonl` or `state.jsonl.gz` (public-header.json is recorded when present)
Paths naming a negative control, mutant or tamper drill are skipped by rule and listed. The fresh
snapshot (--fresh DIR, binary format, committed under supplytrend/data/) is read from disk.

Each snapshot gets: path, git blob SHA, sha256 of the stored bytes and of the decompressed text,
row count, ledger_index, ledger_hash, account_hash, close time and total_coins. Snapshots are grouped
by ledger_index: copies that agree on ledger_hash, account_hash and the decoded content are
DUPLICATES (one canonical copy kept: binary before json, then the first path); copies that disagree
are a CONFLICT and every copy of that index is excluded.

Writes OUT (JSON, sorted keys). Exit 0 iff no conflict.

Usage: ./inventory_supplytrend.py --repo DIR --pin SHA --fresh DIR --out inventory.json
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lib_supplytrend as S  # noqa: E402

JSON_FMT = "pft-state-snapshot/1"
BIN_FMT = "pft-statehash-snapshot/1"
CONTROL_RE = re.compile(r"negative|mutant|tamper", re.IGNORECASE)
EXCLUDE_PREFIXES = ("supplytrend/",)


def git(repo, *args, data=None):
    return subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True).stdout


def tracked(repo, pin):
    out = {}
    for line in git(repo, "ls-tree", "-r", "-z", pin).split(b"\0"):
        if not line:
            continue
        meta, path = line.split(b"\t", 1)
        _mode, kind, sha = meta.split()
        if kind == b"blob":
            out[path.decode()] = sha.decode()
    return out


def blob(repo, sha):
    return git(repo, "cat-file", "blob", sha)


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def first_line(data):
    lines = S.read_lines(data[:65536] if data[:2] != b"\x1f\x8b" else data)
    return lines[0] if lines else ""


def json_entry(path, sha, data):
    lines = S.read_lines(data)
    hdr = json.loads(lines[0])
    rows = [x for x in lines[1:] if x.strip()]
    return {
        "format": "json",
        "path": path,
        "blob": sha,
        "bytes_sha256": sha256(data),
        "text_sha256": sha256(("\n".join(lines) + "\n").encode()),
        "rows": len(rows),
        "objects_paged": hdr.get("objects_paged"),
        "ledger_index": int(hdr["ledger_index"]),
        "ledger_hash": hdr["ledger_hash"].upper(),
        "account_hash": hdr["account_hash"].upper(),
        "close_time_iso": hdr.get("close_time_iso"),
        "total_coins": int(hdr["total_coins"]),
        "content_key": content_key_json(rows),
    }


def content_key_json(rows):
    """Order-free digest of the JSON objects (sorted canonical lines)."""
    canon = sorted(json.dumps(json.loads(r), sort_keys=True, separators=(",", ":")) for r in rows)
    return sha256("\n".join(canon).encode())


def content_key_binary(lines):
    canon = sorted(
        json.dumps({k.lower(): v.upper() for k, v in json.loads(r).items()}, sort_keys=True) for r in lines if r.strip()
    )
    return sha256("\n".join(canon).encode())


def binary_entry(path, header_sha, hdr_bytes, state_path, state_sha, state_bytes, pub):
    hdr = json.loads(hdr_bytes)
    lines = S.read_lines(state_bytes)
    return {
        "format": "binary",
        "path": state_path,
        "header_path": path,
        "header_blob": header_sha,
        "blob": state_sha,
        "bytes_sha256": sha256(state_bytes),
        "text_sha256": sha256(("\n".join(lines) + "\n").encode()),
        "rows": sum(1 for x in lines if x.strip()),
        "ledger_index": int(hdr["ledger_index"]),
        "ledger_hash": hdr["ledger_hash"].upper(),
        "account_hash": hdr["account_hash"].upper(),
        "close_time_iso": hdr.get("close_time_iso"),
        "total_coins": S.total_coins_of_header_hex(hdr["header_hex"]),
        "public_header": pub,
        "content_key": content_key_binary(lines),
    }


def scan(repo, pin):
    files = tracked(repo, pin)
    found, skipped = [], []
    for path, sha in sorted(files.items()):
        if path.startswith(EXCLUDE_PREFIXES):
            continue
        base = os.path.basename(path)
        is_json = path.endswith((".jsonl", ".jsonl.gz")) and not base.startswith("state.jsonl")
        is_bin = base == "header.json"
        if not (is_json or is_bin):
            continue
        data = blob(repo, sha)
        try:
            head = json.loads(first_line(data) or "null")
        except (ValueError, UnicodeDecodeError):
            continue
        fmt = head.get("format") if isinstance(head, dict) else None
        if fmt not in (JSON_FMT, BIN_FMT) or (is_json and fmt != JSON_FMT) or (is_bin and fmt != BIN_FMT):
            continue
        if CONTROL_RE.search(path):
            skipped.append({"path": path, "reason": "path names a control/mutant/tamper"})
            continue
        if is_json:
            found.append(json_entry(path, sha, data))
            continue
        d = os.path.dirname(path)
        st = next((p for p in (f"{d}/state.jsonl.gz", f"{d}/state.jsonl") if p in files), None)
        if st is None:
            skipped.append({"path": path, "reason": "statehash header without state.jsonl(.gz)"})
            continue
        pubp = f"{d}/public-header.json"
        pub = json.loads(blob(repo, files[pubp])) if pubp in files else None
        found.append(binary_entry(path, sha, data, st, files[st], blob(repo, files[st]), pub))
    return found, skipped


def fresh_entry(d):
    def rd(n):
        with open(os.path.join(d, n), "rb") as fh:
            return fh.read()

    st = "state.jsonl.gz" if os.path.exists(os.path.join(d, "state.jsonl.gz")) else "state.jsonl"
    pub = json.loads(rd("public-header.json"))
    e = binary_entry(os.path.join(d, "header.json"), None, rd("header.json"), os.path.join(d, st), None, rd(st), pub)
    e["fresh"] = True
    return e


def group(entries):
    by = {}
    for e in entries:
        by.setdefault(e["ledger_index"], []).append(e)
    snaps, dups, conflicts = [], [], []
    for idx in sorted(by):
        copies = sorted(by[idx], key=lambda e: (e["format"] != "binary", e["path"]))
        keys = {(e["ledger_hash"], e["account_hash"], e["total_coins"]) for e in copies}
        # content keys are only comparable within one format (json objects vs binary blobs)
        same_content = all(len({e["content_key"] for e in copies if e["format"] == f}) <= 1 for f in ("json", "binary"))
        if len(keys) > 1 or not same_content:
            conflicts.append(
                {
                    "ledger_index": idx,
                    "paths": [e["path"] for e in copies],
                    "reason": "copies disagree on " + ("header" if len(keys) > 1 else "content"),
                }
            )
            continue
        canon = copies[0]
        canon["duplicates"] = [e["path"] for e in copies[1:]]
        snaps.append(canon)
        dups.extend({"ledger_index": idx, "path": e["path"], "kept": canon["path"]} for e in copies[1:])
    return snaps, dups, conflicts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=os.path.join(HERE, ".."))
    ap.add_argument("--pin", required=True)
    ap.add_argument("--fresh", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    pin = git(a.repo, "rev-parse", "--verify", a.pin + "^{commit}").decode().strip()
    found, skipped = scan(a.repo, pin)
    fresh = fresh_entry(a.fresh)
    fresh["path"] = os.path.relpath(fresh["path"], os.path.abspath(a.repo))
    fresh["header_path"] = os.path.relpath(fresh["header_path"], os.path.abspath(a.repo))
    snaps, dups, conflicts = group(found + [fresh])
    for e in found + [fresh]:
        print(f"FOUND {e['format']:6} idx={e['ledger_index']} rows={e['rows']} blob={e['blob']} path={e['path']}")
    for s in skipped:
        print(f"SKIP {s['path']} reason={s['reason']}")
    for d in dups:
        print(f"DUPLICATE idx={d['ledger_index']} path={d['path']} kept={d['kept']}")
    for c in conflicts:
        print(f"CONFLICT idx={c['ledger_index']} reason={c['reason']} paths={','.join(c['paths'])}")
    for s in snaps:
        s.pop("content_key", None)
    out = {
        "pin": pin,
        "found": len(found) + 1,
        "skipped": skipped,
        "duplicates": dups,
        "conflicts": conflicts,
        "snapshots": snaps,
    }
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, sort_keys=True, indent=1)
        fh.write("\n")
    print(
        f"RESULT found={out['found']} distinct={len(snaps)} duplicates={len(dups)} conflicts={len(conflicts)} "
        f"skipped={len(skipped)}"
    )
    return 0 if not conflicts else 1


if __name__ == "__main__":
    sys.exit(main())
