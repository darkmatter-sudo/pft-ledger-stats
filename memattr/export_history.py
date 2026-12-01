#!/usr/bin/env python3
"""Export the retained Prometheus history that memattr analyses, read-only.

Queries the loopback Prometheus HTTP API (query_range, 5-minute step, 1-day chunks) for both node
containers and writes one gzip CSV per metric family plus RANGE.json and SHA256SUMS:

    ts,container,label,value

`label` is the series' distinguishing label (memory.stat item, object type, cache, db) or empty.
Only the container label is kept; instance/job are dropped (both are loopback/static), so the
files contain no host names or addresses. The start of the export is the earliest retained sample
of pft_resources_memory_current_bytes (found by a coarse probe from now - retention - 1 day), the
end is the export time rounded down to the step.

Python 3 stdlib only. Usage:
    python3 -I memattr/export_history.py --out memattr/data/history [--prom http://127.0.0.1:9090]
    python3 -I memattr/export_history.py --out DIR --start EPOCH --end EPOCH   (fixed window)
"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request

STEP = 300
CHUNK = 86400
CONTAINERS = ("postfiatd", "postfiatd-sentry")
# file stem -> (PromQL, distinguishing label or "")
FAMILIES = {
    "memory_current": ("pft_resources_memory_current_bytes", ""),
    "memory_max": ("pft_resources_memory_max_bytes", ""),
    "memory_stat": ("pft_resources_memory_stat_bytes", "item"),
    "uptime": ("pft_internals_node_uptime_seconds", ""),
    "objects": ("pft_internals_objects", "type"),
    "cache_size": ("pft_internals_cache_size", "cache"),
    "db_bytes": ("pft_internals_db_bytes", "db"),
    "peers": ("pft_statewatch_peers", ""),
}
ANCHOR = "pft_resources_memory_current_bytes"


def get(prom, path, params):
    url = f"{prom}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=60) as r:
        body = json.load(r)
    if body.get("status") != "success":
        raise RuntimeError(f"{path} {params.get('query')}: {body.get('error')}")
    return body["data"]


def retention_seconds(prom):
    flags = get(prom, "/api/v1/status/flags", {})
    text = flags.get("storage.tsdb.retention.time", "15d")
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1, "w": 604800, "y": 31536000}
    return int(text[:-1]) * units[text[-1]]


def earliest_sample(prom, now):
    """First timestamp with a sample of ANCHOR, probing the retention window at 5-min resolution."""
    start = now - retention_seconds(prom) - 86400
    s = start
    while s < now:
        e = min(s + CHUNK, now)
        data = get(prom, "/api/v1/query_range", {"query": ANCHOR, "start": s, "end": e, "step": STEP})
        firsts = [int(float(r["values"][0][0])) for r in data["result"] if r["values"]]
        if firsts:
            return min(firsts)
        s = e
    raise RuntimeError(f"no {ANCHOR} samples retained")


def fetch(prom, query, label, start, end):
    """rows (ts, container, label, value) for [start, end], de-duplicated across chunk borders."""
    seen = set()
    rows = []
    s = start
    while s <= end:
        e = min(s + CHUNK, end)
        data = get(prom, "/api/v1/query_range", {"query": query, "start": s, "end": e, "step": STEP})
        for r in data["result"]:
            c = r["metric"].get("container", "")
            if c not in CONTAINERS:
                continue
            lab = r["metric"].get(label, "") if label else ""
            for ts, v in r["values"]:
                key = (int(float(ts)), c, lab)
                if key not in seen:
                    seen.add(key)
                    rows.append((key[0], c, lab, v))
        s = e + STEP
    rows.sort()
    return rows


def write_gz_csv(path, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["ts", "container", "label", "value"])
    w.writerows(rows)
    raw = buf.getvalue().encode()
    with open(path, "wb") as f:
        # mtime=0 and no file name: identical rows give identical bytes
        with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0, compresslevel=9) as gz:
            gz.write(raw)
    return hashlib.sha256(raw).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--prom", default="http://127.0.0.1:9090")
    ap.add_argument("--start", type=int)
    ap.add_argument("--end", type=int)
    a = ap.parse_args(argv)
    now = a.end if a.end else int(time.time()) // STEP * STEP
    start = a.start if a.start else earliest_sample(a.prom, now)
    os.makedirs(a.out, exist_ok=True)
    summary = {
        "start": start,
        "end": now,
        "step": STEP,
        "retention_s": retention_seconds(a.prom),
        "files": {},
    }
    for stem, (query, label) in FAMILIES.items():
        rows = fetch(a.prom, query, label, start, now)
        name = f"{stem}.csv.gz"
        raw_sha = write_gz_csv(os.path.join(a.out, name), rows)
        per = {}
        for ts, c, _lab, _v in rows:
            p = per.setdefault(c, [ts, ts, 0])
            p[0], p[1], p[2] = min(p[0], ts), max(p[1], ts), p[2] + 1
        labels = sorted({lab for _ts, _c, lab, _v in rows})
        summary["files"][name] = {
            "query": query,
            "rows": len(rows),
            "labels": len(labels) if label else 0,
            "csv_sha256": raw_sha,
            "per_container": {c: {"first": p[0], "last": p[1], "rows": p[2]} for c, p in sorted(per.items())},
        }
        print(
            f"{name}: {query} rows={len(rows)} labels={len(labels) if label else 0} "
            + " ".join(f"{c}={p[2]}@{p[0]}..{p[1]}" for c, p in sorted(per.items()))
        )
    with open(os.path.join(a.out, "RANGE.json"), "w") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
        f.write("\n")
    names = sorted(summary["files"]) + ["RANGE.json"]
    with open(os.path.join(a.out, "SHA256SUMS"), "w") as f:
        for n in names:
            with open(os.path.join(a.out, n), "rb") as g:
                f.write(f"{hashlib.sha256(g.read()).hexdigest()}  {n}\n")
    span_h = (now - start) / 3600
    print(
        f"export {start}..{now} ({time.strftime('%FT%TZ', time.gmtime(start))}.."
        f"{time.strftime('%FT%TZ', time.gmtime(now))}, {span_h:.1f} h, step {STEP} s) -> {a.out}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
