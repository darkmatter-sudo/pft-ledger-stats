#!/usr/bin/env python3
"""Verify every inventoried snapshot before it may enter the trend (stdlib only, read-only, offline).

Per snapshot (inventory.json from inventory_supplytrend.py):

  decode   every object parses (json rows / binary blobs via statehash's codec + definitions.json);
           row count equals the collector's own count (json `objects_paged`, binary MANIFEST rows)
  supply   header total_coins == sum(AccountRoot.Balance) + native Escrow.Amount
           + sum(PayChannel.Amount - PayChannel.Balance), to the drop (diff must be 0)
  root     binary only: SHA-512Half("LWR\\0" || header_hex) == ledger_hash, header_hex carries the
           stated ledger_index, total_coins and account_hash, and the state SHAMap rebuilt from the
           rows equals account_hash
  header   every other committed record of the same ledger at the pin agrees (ledger_hash, and
           total_coins / close_time when the record has them): JSON objects or CSV rows with
           `ledger_index` + `ledger_hash` and/or `total_coins`, in any tracked *.json/*.jsonl/*.csv(.gz)
           outside burntrend/ (derived from these snapshots), supplytrend/, reviews/ and the snapshot's
           own files. Binary snapshots also compare the public-RPC header recorded at capture
           (public-header.json). Pass = >= 1 agreeing record and 0 disagreeing.

A snapshot is VERIFIED only if all applicable checks pass; any failure EXCLUDES it with the failing
check named. Writes OUT (JSON). Exit 0 iff every check ran (exclusions are results, not errors).

Usage: ./verify_supplytrend.py --repo DIR --inventory inventory.json --out verify.json
"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lib_supplytrend as S  # noqa: E402

EXCLUDE_PREFIXES = ("burntrend/", "supplytrend/", "reviews/")
CONTROL_RE = re.compile(r"negative|mutant|tamper", re.IGNORECASE)
SUFFIXES = (".json", ".jsonl", ".csv", ".json.gz", ".jsonl.gz", ".csv.gz")
HEX64 = re.compile(r"^[0-9A-Fa-f]{64}$")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True).stdout


def to_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.isdigit():
        return int(v)
    return None


def record(obj):
    """Header record {ledger_index, ledger_hash?, total_coins?, close_time_iso?} of a dict, else None."""
    li = to_int(obj.get("ledger_index"))
    h = obj.get("ledger_hash")
    h = h.upper() if isinstance(h, str) and HEX64.match(h) else None
    tc = to_int(obj.get("total_coins"))
    if li is None or (h is None and tc is None):
        return None
    r = {"ledger_index": li}
    if h:
        r["ledger_hash"] = h
    if tc is not None:
        r["total_coins"] = tc
    if isinstance(obj.get("close_time_iso"), str):
        r["close_time_iso"] = obj["close_time_iso"]
    return r


def walk(v, out):
    if isinstance(v, dict):
        r = record(v)
        if r:
            out.append(r)
        for x in v.values():
            walk(x, out)
    elif isinstance(v, list):
        for x in v:
            walk(x, out)


def records_in(path, text):
    base = path[:-3] if path.endswith(".gz") else path
    out = []
    if base.endswith(".csv"):
        for row in csv.DictReader(io.StringIO(text)):
            r = record(row)
            if r:
                out.append(r)
    elif base.endswith(".jsonl"):
        for line in text.splitlines():
            if line.strip():
                walk(json.loads(line), out)
    else:
        walk(json.loads(text), out)
    return out


def header_records(repo, pin, wanted, own_paths):
    """{ledger_index: [(path, record)]} for the wanted indexes, from git blobs at pin."""
    keys = [str(i).encode() for i in wanted]
    out = {i: [] for i in wanted}
    for line in git(repo, "ls-tree", "-r", "-z", pin).split(b"\0"):
        if not line:
            continue
        meta, p = line.split(b"\t", 1)
        path = p.decode()
        if (
            meta.split()[1] != b"blob"
            or path.startswith(EXCLUDE_PREFIXES)
            or not path.endswith(SUFFIXES)
            or CONTROL_RE.search(path)
            or path in own_paths
        ):
            continue
        data = git(repo, "cat-file", "blob", meta.split()[2].decode())
        if path.endswith(".gz"):
            data = gzip.decompress(data)
        if not any(k in data for k in keys):
            continue
        try:
            recs = records_in(path, data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        seen = set()
        for r in recs:
            k = json.dumps(r, sort_keys=True)
            if r["ledger_index"] in out and k not in seen:
                seen.add(k)
                out[r["ledger_index"]].append((path, r))
    return out


def compare(snap, rec):
    """List of disagreeing field names between a snapshot header and one record."""
    bad = [k for k in ("ledger_hash", "total_coins", "close_time_iso") if k in rec and rec[k] != snap.get(k)]
    return bad


def own_files(e):
    d = os.path.dirname(e["header_path"]) if e["format"] == "binary" else None
    paths = {e["path"]}
    if d:
        paths |= {f"{d}/{n}" for n in ("header.json", "public-header.json", "MANIFEST.json", "pin.json")}
    return paths


def check_root(e, items, hdr):
    hx = bytes.fromhex(hdr["header_hex"])
    got = hashlib.sha512(b"LWR\x00" + hx).digest()[:32].hex().upper()
    rows = []
    rows.append(("header_hash", got == e["ledger_hash"], f"sha512half(LWR||header_hex)={got}"))
    fields_ok = (
        int.from_bytes(hx[0:4], "big") == e["ledger_index"]
        and hx[76:108].hex().upper() == e["account_hash"]
        and int.from_bytes(hx[4:12], "big") == e["total_coins"]
    )
    rows.append(("header_fields", fields_ok, "seq/total_coins/account_hash in header_hex"))
    root = S.state_root(items)
    rows.append(("shamap_root", root == e["account_hash"], f"rebuilt={root} account_hash={e['account_hash']}"))
    return rows


def manifest_state(repo, e, files):
    """(rows, sha256) the collector's MANIFEST.json recorded for state.jsonl, or (None, None)."""
    d = os.path.dirname(e["header_path"])
    p = f"{d}/MANIFEST.json"
    if e.get("fresh"):
        fp = os.path.join(repo, p)
        if not os.path.exists(fp):
            return None, None
        with open(fp, encoding="utf-8") as fh:
            m = json.load(fh)
    elif p in files:
        m = json.loads(git(repo, "cat-file", "blob", files[p]))
    else:
        return None, None
    st = m["files"]["state.jsonl"]
    return st["rows"], st["sha256"]


def verify(repo, inv):
    pin = inv["pin"]
    files = {}
    for line in git(repo, "ls-tree", "-r", "-z", pin).split(b"\0"):
        if line:
            meta, p = line.split(b"\t", 1)
            files[p.decode()] = meta.split()[2].decode()
    snaps = inv["snapshots"]
    own = set()
    for e in snaps:
        own |= own_files(e)
    recs = header_records(repo, pin, [e["ledger_index"] for e in snaps], own)
    dec = S.BinaryDecoder()
    out = []
    for e in snaps:
        checks = []
        try:
            h, items, hdr = S.load_holdings(repo, e, dec)
            if e["format"] == "json":
                want, sha_ok, sha_note = e.get("objects_paged"), True, ""
            else:
                want, msha = manifest_state(repo, e, files)
                sha_ok = msha == e["text_sha256"]
                sha_note = f" manifest_sha256={'match' if sha_ok else 'MISMATCH'}"
            checks.append(
                (
                    "decode",
                    want is not None and want == e["rows"] and sha_ok,
                    f"rows={e['rows']} collector_count={want}{sha_note}",
                )
            )
        except (S.SnapshotError, KeyError, ValueError) as ex:
            checks.append(("decode", False, f"{type(ex).__name__}: {ex}"))
            h = items = hdr = None
        if h is not None:
            diff = e["total_coins"] - h.supply_sum
            checks.append(
                (
                    "supply",
                    diff == 0,
                    f"total_coins={e['total_coins']} accounts={h.account_sum} escrow={h.escrow} "
                    f"paychan={h.paychan} diff={diff}",
                )
            )
        if e["format"] == "binary" and items is not None:
            checks.extend(check_root(e, items, hdr))
        agree, disagree = [], []
        for path, r in recs[e["ledger_index"]]:
            bad = compare(e, r)
            (disagree if bad else agree).append({"path": path, "fields": sorted(r), "bad": bad})
        pub = e.get("public_header")
        if e["format"] == "binary":
            if pub and pub.get("ledger_hash"):
                bad = [k for k in ("ledger_hash", "account_hash") if pub.get(k, "").upper() != e[k]]
                if not pub.get("validated"):
                    bad.append("validated")
                (disagree if bad else agree).append(
                    {
                        "path": "public-header.json (public RPC at capture)",
                        "fields": ["account_hash", "ledger_hash"],
                        "bad": bad,
                    }
                )
        note = " (no second committed header record at the pin)" if not agree and not disagree else ""
        checks.append(("header", bool(agree) and not disagree, f"agree={len(agree)} disagree={len(disagree)}{note}"))
        failed = [c[0] for c in checks if not c[1]]
        out.append(
            {
                "ledger_index": e["ledger_index"],
                "path": e["path"],
                "format": e["format"],
                "checks": [{"check": c, "ok": ok, "detail": d} for c, ok, d in checks],
                "header_records": agree + disagree,
                "status": "VERIFIED" if not failed else "EXCLUDED",
                "reason": None if not failed else "failed: " + ",".join(failed),
            }
        )
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=os.path.join(HERE, ".."))
    ap.add_argument("--inventory", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    with open(a.inventory, encoding="utf-8") as fh:
        inv = json.load(fh)
    res = verify(a.repo, inv)
    for r in res:
        for c in r["checks"]:
            print(f"CHECK idx={r['ledger_index']} {c['check']} {'ok' if c['ok'] else 'FAIL'} {c['detail']}")
        for hr in r["header_records"]:
            print(
                f"HEADER_RECORD idx={r['ledger_index']} "
                f"{'agree' if not hr['bad'] else 'DISAGREE ' + ','.join(hr['bad'])}"
                f" fields={','.join(hr['fields'])} path={hr['path']}"
            )
        print(f"SNAPSHOT idx={r['ledger_index']} {r['status']} {r['reason'] or ''}".rstrip())
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump({"pin": inv["pin"], "snapshots": res}, fh, sort_keys=True, indent=1)
        fh.write("\n")
    n_ok = sum(r["status"] == "VERIFIED" for r in res)
    print(f"RESULT snapshots={len(res)} verified={n_ok} excluded={len(res) - n_ok}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
