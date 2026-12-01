#!/usr/bin/env python3
"""Classify postfiatd memory growth per uptime epoch and host (rules: memattr/README.md).

Inputs (all committed, read offline):
    --history DIR       export_history.py output (memory_current/memory_stat/uptime/objects CSVs)
    --live DIR          live window run dir: validator.samples.txt, sentry.samples.txt (sample_live.sh)
                        and prom/ (export_history.py over the window: object counts)
Outputs: --report REPORT.md and --json results.json, byte-identical for identical inputs.

Python 3 stdlib only. Every number in the report is computed here; nothing is typed in by hand.
"""

import argparse
import calendar
import csv
import gzip
import json
import math
import os
import re
import sys
import time
from collections import defaultdict

MIB = 1024 * 1024
DAY = 86400
CONTAINERS = (("validator", "postfiatd"), ("sentry", "postfiatd-sentry"))

# --- pre-declared rules (README "Pre-declared rules"; do not tune) ---
RESTART_JITTER_S = 600
DROP_FRACTION = 0.30
WARMUP_S = 6 * 3600
MIN_N_HISTORY = 144
MIN_N_LIVE = 60
NO_GROWTH_MIB_DAY = 24.0
FK_SHARE = 0.5
TRACKED_SHARE = 0.5
TRACKED_RHO = 0.6
THIN_MAX = 400
PROCESS_SHARE_FLAG = 0.9
HIST_FK_ITEMS = ("file", "kernel_stack", "sock")
LIVE_FK_ITEMS = ("file", "kernel_stack", "pagetables", "slab", "percpu", "sock")
ST_FIELDS = ("STAmount", "STAccount", "STBlob", "STArray", "STBitString<256>")
BOUNDS = {
    "SHAMapInnerNode": (200, 1100),
    "SHAMapAccountStateLeafNode": (64, 256),
    "SHAMapTxLeafNode": (64, 256),
    "SHAMapTxPlusMetaLeafNode": (64, 256),
    "SHAMapItem": (64, 2048),
    "STLedgerEntry": (64, 1024),
    "STTx": (64, 1024),
    "STObject": (64, 1024),
    "STValidation": (128, 1024),
    "Transaction": (128, 2048),
    "AcceptedLedgerTx": (256, 4096),
    "AcceptedLedger": (256, 16384),
    "Ledger": (1024, 65536),
    "InboundLedger": (1024, 65536),
    "HashRouter::Entry": (64, 256),
    "Job": (64, 512),
    "SHAMapNodeID": (32, 64),
}
OTHER_BOUNDS = (16, 4096)


def bounds(objtype):
    if objtype in BOUNDS:
        return BOUNDS[objtype]
    if objtype in ST_FIELDS or objtype.startswith("STInteger<"):
        return (16, 128)
    return OTHER_BOUNDS


# --- statistics ---
def thin(points):
    """Every k-th point (k = ceil(n / THIN_MAX)), starting with the first."""
    k = max(1, math.ceil(len(points) / THIN_MAX))
    return points[::k]


def theil_sen(points):
    """Median of pairwise slopes of (x, y) points (thinned); None below 2 distinct x."""
    p = thin(sorted(points))
    slopes = []
    for i in range(len(p)):
        for j in range(i + 1, len(p)):
            dx = p[j][0] - p[i][0]
            if dx:
                slopes.append((p[j][1] - p[i][1]) / dx)
    if not slopes:
        return None
    slopes.sort()
    m = len(slopes)
    return slopes[m // 2] if m % 2 else (slopes[m // 2 - 1] + slopes[m // 2]) / 2


def mib_day(slope_bytes_per_s):
    return None if slope_bytes_per_s is None else slope_bytes_per_s * DAY / MIB


def ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    r = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def spearman(a, b):
    """Spearman's rho (average ranks for ties); None if fewer than 3 pairs or a constant series."""
    if len(a) != len(b) or len(a) < 3:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    if not va or not vb:
        return None
    return cov / math.sqrt(va * vb)


# --- epochs ---
def restart_instants(uptime):
    """Sorted restart instants from {ts: uptime_s}: a new one when ts - uptime moves > RESTART_JITTER_S."""
    out = []
    for ts in sorted(uptime):
        r = ts - uptime[ts]
        if not out or abs(r - out[-1]) > RESTART_JITTER_S:
            out.append(r)
    return sorted(set(out))


def split_epochs(current, uptime):
    """[(start_instant or None, [ts...])] over the memory.current timestamps.

    Boundaries: restart instants from uptime, plus a > DROP_FRACTION fall of memory.current between
    consecutive samples where the later sample has no uptime sample (before the internals exporter).
    """
    ts_all = sorted(current)
    bounds_ = restart_instants(uptime)
    for a, b in zip(ts_all, ts_all[1:], strict=False):
        if b not in uptime and current[a] > 0 and current[b] < (1 - DROP_FRACTION) * current[a]:
            bounds_.append(b - 1)
    bounds_ = sorted(set(bounds_))
    epochs = []
    for ts in ts_all:
        start = None
        for r in bounds_:
            if r <= ts:
                start = r
        if epochs and epochs[-1][0] == start:
            epochs[-1][1].append(ts)
        else:
            epochs.append((start, [ts]))
    return epochs


def tracked_series(objects, ts_list, which):
    """{ts: sum(count * bound)} over ts with object samples; which 0 = lower, 1 = upper bound."""
    out = {}
    for ts in ts_list:
        if ts in objects:
            out[ts] = sum(n * bounds(t)[which] for t, n in objects[ts].items())
    return out


def classify(ts_fit, current, anon, fk, objects, min_n):
    """Apply README rules 1-5 to one epoch/segment; returns a result dict."""
    res = {"n": len(ts_fit)}
    for k in ("G", "FK", "A", "S_hi", "S_lo", "rho"):
        res[k] = None
    res["top_types"] = []
    if len(ts_fit) < min_n:
        res["class"] = "INSUFFICIENT-DATA"
        res["why"] = f"n {len(ts_fit)} < {min_n}"
        return res
    res["G"] = mib_day(theil_sen([(t, current[t]) for t in ts_fit]))
    res["FK"] = mib_day(theil_sen([(t, fk[t]) for t in ts_fit if t in fk]))
    res["A"] = mib_day(theil_sen([(t, anon[t]) for t in ts_fit if t in anon]))
    if res["G"] < NO_GROWTH_MIB_DAY:
        res["class"] = "NO-GROWTH"
        res["why"] = f"G {res['G']:.1f} < {NO_GROWTH_MIB_DAY:g} MiB/day"
        return res
    if res["FK"] is not None and res["FK"] >= FK_SHARE * res["G"]:
        res["class"] = "FILE/KERNEL"
        res["why"] = f"FK {res['FK']:.1f} >= {FK_SHARE:g} * G {res['G']:.1f}"
        return res
    hi = tracked_series(objects, ts_fit, 1)
    lo = tracked_series(objects, ts_fit, 0)
    aligned = [t for t in ts_fit if t in hi and t in anon]
    if len(aligned) < min_n:
        res["class"] = "INSUFFICIENT-DATA"
        res["why"] = f"object counts at {len(aligned)} < {min_n} samples"
        return res
    res["S_hi"] = mib_day(theil_sen([(t, hi[t]) for t in aligned]))
    res["S_lo"] = mib_day(theil_sen([(t, lo[t]) for t in aligned]))
    res["rho"] = spearman([anon[t] for t in aligned], [hi[t] for t in aligned])
    shares = []
    for typ in sorted({t for ts in aligned for t in objects[ts]}):
        s = mib_day(theil_sen([(ts, objects[ts].get(typ, 0) * bounds(typ)[1]) for ts in aligned]))
        shares.append((typ, s))
    shares.sort(key=lambda x: (-x[1], x[0]))
    res["top_types"] = [[t, s] for t, s in shares[:5]]
    if res["S_hi"] >= TRACKED_SHARE * res["A"] and res["rho"] is not None and res["rho"] >= TRACKED_RHO:
        res["class"] = "TRACKED"
        res["why"] = (
            f"S_hi {res['S_hi']:.1f} >= {TRACKED_SHARE:g} * A {res['A']:.1f} and rho {res['rho']:.2f}"
        )
    else:
        rho = "n/a" if res["rho"] is None else f"{res['rho']:.2f}"
        res["class"] = "UNTRACKED-HEAP"
        res["why"] = (
            f"S_hi {res['S_hi']:.1f} vs {TRACKED_SHARE:g} * A {res['A']:.1f}, "
            f"rho {rho} (need >= {TRACKED_RHO:g})"
        )
    return res


# --- inputs ---
def read_csv_gz(path):
    with gzip.open(path, "rt", newline="") as f:
        yield from csv.DictReader(f)


def load_history(d):
    h = {c: defaultdict(dict) for _, c in CONTAINERS}
    objects = {c: defaultdict(dict) for _, c in CONTAINERS}
    for stem in ("memory_current", "uptime"):
        for r in read_csv_gz(os.path.join(d, f"{stem}.csv.gz")):
            if r["container"] in h:
                h[r["container"]][stem][int(r["ts"])] = float(r["value"])
    for r in read_csv_gz(os.path.join(d, "memory_stat.csv.gz")):
        if r["container"] in h:
            h[r["container"]]["stat:" + r["label"]][int(r["ts"])] = float(r["value"])
    for r in read_csv_gz(os.path.join(d, "objects.csv.gz")):
        if r["container"] in objects:
            objects[r["container"]][int(r["ts"])][r["label"]] = float(r["value"])
    return h, objects


SAMPLE = re.compile(r"^=== sample (\d+) ts=(\d+) ")
KB = re.compile(r"^(\w+):\s+(\d+) kB$")


def parse_samples(path):
    """[{ts, cid, started, pid, current, stat{}, smaps{} (bytes), status{} (bytes or count)}]."""
    out, cur, section = [], None, None
    with open(path) as f:
        for line in f:
            line = line.rstrip("\n")
            m = SAMPLE.match(line)
            if m:
                cur = {"ts": int(m.group(2)), "stat": {}, "smaps": {}, "status": {}}
                section = None
                continue
            if cur is None:
                continue
            if line.startswith("=== end"):
                out.append(cur)
                cur = None
            elif line.startswith("container_id="):
                kv = dict(p.split("=", 1) for p in line.split())
                cur.update(cid=kv["container_id"], started=kv["started_at"], pid=kv["pid"])
            elif line.startswith("--- "):
                section = line[4:]
            elif section == "memory.current" and line.isdigit():
                cur["current"] = int(line)
            elif section == "memory.stat":
                k, _, v = line.partition(" ")
                if v.isdigit():
                    cur["stat"][k] = int(v)
            elif section in ("smaps_rollup", "status"):
                m2 = KB.match(line.replace("\t", " "))
                if m2:
                    cur["smaps" if section == "smaps_rollup" else "status"][m2.group(1)] = (
                        int(m2.group(2)) * 1024
                    )
                elif section == "status" and line.startswith("Threads:"):
                    cur["status"]["Threads"] = int(line.split()[1])
    return out


def started_epoch(s):
    """Docker StartedAt (RFC 3339, ns) -> epoch seconds (int)."""
    return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))


# --- analysis ---
def analyze_history(h, objects):
    out = {}
    for host, c in CONTAINERS:
        cur, up = h[c]["memory_current"], h[c]["uptime"]
        anon = h[c]["stat:anon"]
        fk = {}
        for ts in cur:
            vals = [h[c]["stat:" + i].get(ts) for i in HIST_FK_ITEMS]
            if all(v is not None for v in vals):
                fk[ts] = sum(vals)
        rows = []
        for start, tss in split_epochs(cur, up):
            fit = [t for t in tss if start is None or t >= start + WARMUP_S]
            r = classify(fit, cur, anon, fk, objects[c], MIN_N_HISTORY)
            r.update(start=start, first=tss[0], last=tss[-1], samples=len(tss))
            rows.append(r)
        out[host] = rows
    return out


def analyze_live(live_dir, objects):
    out = {}
    for host, c in CONTAINERS:
        samples = parse_samples(os.path.join(live_dir, f"{host}.samples.txt"))
        segs = []
        for s in samples:
            key = (s.get("cid"), s.get("pid"), s.get("started"))
            if not segs or segs[-1][0] != key:
                segs.append((key, []))
            segs[-1][1].append(s)
        rows = []
        for (_cid, _pid, started), ss in segs:
            start = started_epoch(started) if started else None
            fit = [s for s in ss if "current" in s and (start is None or s["ts"] >= start + WARMUP_S)]
            cur = {s["ts"]: s["current"] for s in fit}
            anon = {s["ts"]: s["stat"]["anon"] for s in fit if "anon" in s["stat"]}
            fk = {s["ts"]: sum(s["stat"].get(i, 0) for i in LIVE_FK_ITEMS) for s in fit}
            # object counts come from the Prometheus export at 300 s steps: nearest step <= sample ts
            obj = {}
            steps = sorted(objects[c])
            for s in fit:
                cand = [t for t in steps if s["ts"] - 300 < t <= s["ts"]]
                if cand:
                    obj[s["ts"]] = objects[c][cand[-1]]
            r = classify([s["ts"] for s in fit], cur, anon, fk, obj, MIN_N_LIVE)
            shares = [s["smaps"]["Anonymous"] / s["stat"]["anon"] for s in fit if s["stat"].get("anon")]
            shares.sort()
            r.update(start=start, first=ss[0]["ts"], last=ss[-1]["ts"], samples=len(ss))
            if shares:
                r["process_anon_share"] = [shares[0], shares[len(shares) // 2], shares[-1]]
            rows.append(r)
        out[host] = rows
    return out


def latest_classified(rows):
    for r in reversed(rows):
        if r["class"] != "INSUFFICIENT-DATA":
            return r
    return None


def compare(a, b):
    if a is None or b is None:
        return "no comparison: a host has no classified epoch"
    ratio = "n/a"
    if a.get("A") and b.get("A"):
        ratio = f"{a['A'] / b['A']:.2f}"
    if a["class"] == b["class"]:
        return (
            f"same class on both hosts ({a['class']}): not validator-specific; anon slope ratio V/S {ratio}"
        )
    return f"role-specific: validator {a['class']}, sentry {b['class']}; anon slope ratio V/S {ratio}"


GUIDANCE = {
    "TRACKED": "growth follows counted node state: review cache/history sizing (node_size, ledger_history, "
    "fetch_depth) and compare with the sentry before raising MemoryMax",
    "FILE/KERNEL": "growth is page cache/kernel memory charged to the container: reclaimable or "
    "kernel-side; check file/slab trends before any restart, a restart is not the fix",
    "UNTRACKED-HEAP": "anon memory grows beyond what counted objects explain (allocator retention or "
    "uncounted state): plan restarts before the forecast limit (pft-memtrend) or raise MemoryMax with "
    "margin; report upstream with these data",
    "NO-GROWTH": "no action",
    "INSUFFICIENT-DATA": "collect more data",
}


# --- report ---
def ts_iso(t):
    return "unknown" if t is None else time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(t))


def f1(v):
    return "-" if v is None else f"{v:.1f}"


def f2(v):
    return "-" if v is None else f"{v:.2f}"


def table(rows):
    lines = [
        "| epoch start | samples (first .. last) | fit n | G | FK | A | S_hi | S_lo | rho | class | rule |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {ts_iso(r['start'])} | {r['samples']} ({ts_iso(r['first'])} .. {ts_iso(r['last'])}) "
            f"| {r['n']} | {f1(r['G'])} | {f1(r['FK'])} | {f1(r['A'])} | {f1(r['S_hi'])} | {f1(r['S_lo'])} "
            f"| {f2(r['rho'])} | **{r['class']}** | {r['why']} |"
        )
    return lines


def report(results, history_dir, live_dir):
    L = ["# memattr report: what postfiatd's memory growth is made of", ""]
    L.append("Generated by `memattr/analyze_memattr.py` from committed inputs; rules and thresholds are the")
    L.append(
        "pre-declared ones in `memattr/README.md`. Slopes in MiB/day (Theil-Sen); rho = Spearman(anon, T_hi)."
    )
    L.append("")
    L.append(f"Inputs: history `{history_dir}`, live window `{live_dir}`.")
    L.append("")
    for part, title in (("history", "Retained history (restart-bounded epochs)"), ("live", "Live window")):
        if part not in results:
            continue
        L += [f"## {title}", ""]
        for host, _c in CONTAINERS:
            L += [f"### {host}", ""] + table(results[part][host]) + [""]
            for r in results[part][host]:
                if r["top_types"]:
                    tops = ", ".join(f"{t} {s:.1f}" for t, s in r["top_types"])
                    L.append(f"- {ts_iso(r['start'])}: largest S_hi contributions (MiB/day): {tops}")
                if "process_anon_share" in r:
                    mn, md, mx = r["process_anon_share"]
                    flag = " (FLAG: below 0.9)" if mn < PROCESS_SHARE_FLAG else ""
                    L.append(
                        f"- {ts_iso(r['start'])}: postfiatd smaps Anonymous / cgroup anon min {mn:.3f} "
                        f"median {md:.3f} max {mx:.3f}{flag}"
                    )
            L.append("")
    L += ["## Validator vs sentry", ""]
    for part in ("history", "live"):
        if part in results:
            v = latest_classified(results[part]["validator"])
            s = latest_classified(results[part]["sentry"])
            L.append(f"- {part} (latest classified epoch): {compare(v, s)}")
    L += ["", "## Guidance (recommendation only; nothing was applied to either host)", ""]
    seen = []
    for part in ("history", "live"):
        for host, _c in CONTAINERS:
            r = latest_classified(results.get(part, {}).get(host, []))
            if r and (r["class"], host) not in seen:
                seen.append((r["class"], host))
                L.append(f"- {host}, {part}: {r['class']}: {GUIDANCE[r['class']]}")
    L.append("")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--history", required=True)
    ap.add_argument("--live")
    ap.add_argument("--report", required=True)
    ap.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    h, objects = load_history(a.history)
    results = {"history": analyze_history(h, objects)}
    if a.live:
        _lh, lobj = load_history(os.path.join(a.live, "prom"))
        results["live"] = analyze_live(a.live, lobj)
    text = report(results, a.history, a.live or "-")
    with open(a.report, "w") as f:
        f.write(text)
    with open(a.json, "w") as f:
        json.dump(results, f, indent=1, sort_keys=True)
        f.write("\n")
    for part in results:
        for host, _c in CONTAINERS:
            for r in results[part][host]:
                print(f"{part} {host} {ts_iso(r['start'])} n={r['n']} {r['class']} ({r['why']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
