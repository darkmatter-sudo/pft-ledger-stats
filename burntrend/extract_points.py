#!/usr/bin/env python3
"""Extract every validated-ledger header point committed in this repo at one pinned commit (stdlib only).

Reads git blobs at COMMIT (never the working tree): every tracked *.json, *.jsonl, *.csv (optionally .gz)
outside the excluded prefixes. A JSON object is a header point when it carries a scalar `total_coins`, a
ledger index (`ledger_index` or `seq`) and a close time (`close_time` in Ripple-epoch seconds, or
`close_time_iso`); `ledger_hash` / `hash` is kept when it is 64 hex chars. An object with a 118-byte
`header_hex` (statehash snapshots) is decoded instead, and its recomputed ledger hash, index and close
time must equal the stated ones. A CSV row is a point when the header has `ledger_index` and
`total_coins` (+ `close_time`). total_coins stays an exact Python int: values exceed 2**53, so never
read them through a double-based tool such as jq.

Files whose path names a negative control, mutant or tamper drill (deliberately altered data) are
skipped by rule and counted; nothing else is filtered. Points are deduplicated by ledger_index.
Sources that disagree on total_coins, ledger_hash (when both have one) or close_time are a CONFLICT;
every conflict is printed with both source paths and blob SHAs.

Writes OUT (JSON): pin, rules, per-file counts, points (sorted by ledger_index, first source kept) and
conflicts. Exit 0 iff conflicts == 0.

Usage: ./extract_points.py --repo DIR --commit SHA --out points.json
"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
from datetime import datetime, timezone

RIPPLE_EPOCH = 946684800  # 2000-01-01T00:00:00Z in Unix seconds
EXCLUDE_PREFIXES = ("reviews/", "burntrend/", "tests/")
CONTROL_RE = re.compile(r"negative|mutant|tamper", re.IGNORECASE)
SUFFIXES = (".json", ".jsonl", ".csv", ".json.gz", ".jsonl.gz", ".csv.gz")
KEYS = ('"total_coins"', '"header_hex"')  # cheap pre-filter before JSON parsing
HEX64 = re.compile(r"^[0-9A-Fa-f]{64}$")


def to_int(v):
    """Non-negative integer from int or decimal string, else None (bools are not integers)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    if isinstance(v, str) and v.isdigit():
        return int(v)
    return None


def iso_to_ripple(s):
    """'2026-11-02T01:12:42Z' (or +00:00) -> Ripple-epoch seconds, else None."""
    if not isinstance(s, str):
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset().total_seconds() != 0:
        return None
    return int(dt.timestamp()) - RIPPLE_EPOCH


def ripple_to_iso(t):
    return datetime.fromtimestamp(t + RIPPLE_EPOCH, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def decode_header_hex(hx):
    """118-byte binary ledger header (hex) -> fields; ledger_hash = SHA-512Half('LWR\\0' + header)."""
    b = bytes.fromhex(hx)
    if len(b) != 118:
        raise ValueError(f"header_hex is {len(b)} bytes, expected 118")
    return {
        "ledger_index": int.from_bytes(b[0:4], "big"),
        "total_coins": int.from_bytes(b[4:12], "big"),
        "close_time": int.from_bytes(b[112:116], "big"),
        "ledger_hash": hashlib.sha512(b"LWR\x00" + b).digest()[:32].hex().upper(),
    }


def encode_header(h):
    """RPC `ledger` header fields -> 118-byte binary header (inverse of decode_header_hex)."""
    return b"".join([
        int(h["ledger_index"]).to_bytes(4, "big"),
        int(h["total_coins"]).to_bytes(8, "big"),
        bytes.fromhex(h["parent_hash"]),
        bytes.fromhex(h["transaction_hash"]),
        bytes.fromhex(h["account_hash"]),
        int(h["parent_close_time"]).to_bytes(4, "big"),
        int(h["close_time"]).to_bytes(4, "big"),
        int(h["close_time_resolution"]).to_bytes(1, "big"),
        int(h["close_flags"]).to_bytes(1, "big"),
    ])


def header_hash(h):
    """Ledger hash recomputed from RPC header fields."""
    return decode_header_hex(encode_header(h).hex())["ledger_hash"]


def header_point(obj):
    """dict -> point dict or None. Raises ValueError on internally inconsistent header objects."""
    hx = obj.get("header_hex")
    if isinstance(hx, str) and "total_coins" not in obj:
        d = decode_header_hex(hx)
        for k in ("ledger_index", "close_time", "ledger_hash"):
            v = obj.get(k)
            if k == "ledger_hash":
                v = v.upper() if isinstance(v, str) else v
            else:
                v = to_int(v)
            if v is not None and v != d[k]:
                raise ValueError(f"header_hex {k} {d[k]} != stated {v}")
        return d
    if "total_coins" not in obj:
        return None
    tc = to_int(obj["total_coins"])
    li = to_int(obj.get("ledger_index", obj.get("seq")))
    if tc is None or li is None:
        return None
    ct = to_int(obj.get("close_time"))
    ct_iso = iso_to_ripple(obj.get("close_time_iso"))
    if ct is not None and ct_iso is not None and ct != ct_iso:
        raise ValueError(f"ledger {li}: close_time {ct} != close_time_iso {obj.get('close_time_iso')}")
    if ct is None:
        ct = ct_iso
    if ct is None:
        return None
    h = obj.get("ledger_hash", obj.get("hash"))
    h = h.upper() if isinstance(h, str) and HEX64.match(h) else None
    return {"ledger_index": li, "close_time": ct, "total_coins": tc, "ledger_hash": h}


def walk(v, out):
    """Collect header points from any JSON value, depth first."""
    if isinstance(v, dict):
        p = header_point(v)
        if p is not None:
            out.append(p)
        for x in v.values():
            walk(x, out)
    elif isinstance(v, list):
        for x in v:
            walk(x, out)


def points_from_text(path, text):
    """Points in one file's decoded text, by file type."""
    base = path[:-3] if path.endswith(".gz") else path
    out = []
    if base.endswith(".csv"):
        rd = csv.DictReader(io.StringIO(text))
        if not rd.fieldnames or not {"ledger_index", "total_coins"} <= set(rd.fieldnames):
            return out
        for row in rd:
            p = header_point(row)
            if p is not None:
                out.append(p)
    elif base.endswith(".jsonl"):
        for line in text.splitlines():
            if any(k in line for k in KEYS):
                walk(json.loads(line), out)
    elif any(k in text for k in KEYS):
        walk(json.loads(text), out)
    return out


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout


def tracked_blobs(repo, commit):
    """[(path, blob_sha)] of every regular file at commit, sorted by path."""
    rows = []
    for rec in git(repo, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, typ, sha = meta.decode().split()
        if typ == "blob" and mode in ("100644", "100755"):
            rows.append((path.decode(), sha))
    return sorted(rows)


def classify(path):
    """'excluded' | 'control' | 'other' | 'candidate'."""
    if path.startswith(EXCLUDE_PREFIXES):
        return "excluded"
    if not path.endswith(SUFFIXES):
        return "other"
    if CONTROL_RE.search(path):
        return "control"
    return "candidate"


def merge(found):
    """found: [(point, path, blob)] -> (points sorted, conflicts). First source (by path order) is kept."""
    best, conflicts = {}, []
    for p, path, blob in found:
        li = p["ledger_index"]
        if li not in best:
            best[li] = dict(p, source=path, blob=blob, n_sources=1, sources=[path])
            continue
        b = best[li]
        diff = [k for k in ("total_coins", "close_time") if b[k] != p[k]]
        if b["ledger_hash"] and p["ledger_hash"] and b["ledger_hash"] != p["ledger_hash"]:
            diff.append("ledger_hash")
        if diff:
            keep = ("total_coins", "close_time", "ledger_hash", "source", "blob")
            conflicts.append({"ledger_index": li, "fields": diff, "a": {k: b[k] for k in keep},
                              "b": dict(p, source=path, blob=blob)})
            continue
        if b["ledger_hash"] is None and p["ledger_hash"]:
            b["ledger_hash"] = p["ledger_hash"]
        if path not in b["sources"]:
            b["sources"].append(path)
            b["n_sources"] += 1
    pts = [best[k] for k in sorted(best)]
    for p in pts:
        p["n_files"] = len(p.pop("sources"))
        del p["n_sources"]
    return pts, conflicts


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    commit = git(a.repo, "rev-parse", "--verify", a.commit + "^{commit}").decode().strip()
    print(f"PIN commit={commit}")
    print(f"RULE exclude_prefixes={','.join(EXCLUDE_PREFIXES)} control_regex={CONTROL_RE.pattern} "
          f"suffixes={','.join(SUFFIXES)}")
    blobs = tracked_blobs(a.repo, commit)
    cls = {"excluded": 0, "control": 0, "other": 0, "candidate": 0}
    found, files = [], []
    for path, sha in blobs:
        c = classify(path)
        cls[c] += 1
        if c == "control":
            print(f"SKIP control {path} blob={sha}")
        if c != "candidate":
            continue
        raw = git(a.repo, "cat-file", "blob", sha)
        if path.endswith(".gz"):
            raw = gzip.decompress(raw)
        pts = points_from_text(path, raw.decode("utf-8"))
        if pts:
            files.append({"path": path, "blob": sha, "points": len(pts)})
            print(f"FILE {path} blob={sha} points={len(pts)}")
            found.extend((p, path, sha) for p in pts)
    points, conflicts = merge(found)
    print(f"FILES tracked={len(blobs)} excluded={cls['excluded']} control={cls['control']} "
          f"other={cls['other']} candidate={cls['candidate']} with_points={len(files)}")
    for c in conflicts:
        print(f"CONFLICT ledger={c['ledger_index']} fields={','.join(c['fields'])} "
              f"a={c['a']['source']}@{c['a']['blob'][:12]} b={c['b']['source']}@{c['b']['blob'][:12]}")
    if points:
        print(f"POINTS raw={len(found)} distinct={len(points)} conflicts={len(conflicts)} "
              f"first={points[0]['ledger_index']}@{ripple_to_iso(points[0]['close_time'])} "
              f"last={points[-1]['ledger_index']}@{ripple_to_iso(points[-1]['close_time'])}")
    out = {"commit": commit, "rules": {"exclude_prefixes": list(EXCLUDE_PREFIXES),
                                       "control_regex": CONTROL_RE.pattern, "suffixes": list(SUFFIXES)},
           "file_classes": cls, "files": files, "points": points, "conflicts": conflicts}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, sort_keys=True, separators=(",", ":"))
        f.write("\n")
    print(f"EXTRACT conflicts={len(conflicts)}")
    return 0 if not conflicts else 1


if __name__ == "__main__":
    sys.exit(main())
