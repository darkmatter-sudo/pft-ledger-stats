#!/usr/bin/env python3
"""exitattr analysis: committed inputs -> per-window features -> threshold classifier -> results.json.

Offline only (reads --data, never the network). Stdlib only.
"""

import argparse
import calendar
import json
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_exitattr as L  # noqa: E402

SW_TS = "pft_statewatch_collect_timestamp_seconds"
RS_TS = "pft_resources_collect_timestamp_seconds"
NOTFULL = [
    "pft_statewatch_state_duration_seconds_total:" + s
    for s in ("connected", "disconnected", "syncing", "tracking")
]
STEP = 15  # query_range step = scrape interval
CROSS_HOST_S = 120  # network-wide: the other node's exit interval lies within 120 s of this one
# Rule thresholds: max(FLOOR, p95 of the same node's control windows); floors fixed before looking at events.
FLOOR = {
    "io_full_frac": 0.05,  # >= 3 s of a minute with every task of the container stalled on I/O
    "io_lat_ms": 50.0,  # statewatch io_latency_ms (server_info), baseline 1 ms
    "log_io_ms": 1000.0,  # slowest SQLite checkoutDb / getLedgerByHash line in the 60 s before the exit
    "cpu_some_frac": 0.50,  # >= half the bracket with some task waiting for CPU
    "throttled": 1.0,  # any CFS-throttled period
    "peers_drop": 5.0,  # peers below the 10-min median
    "disc_5m": 5.0,  # peer disconnects in the 5 minutes up to the exit
}
RULES = (
    ("network-wide", ()),
    ("io-stall", ("io_full_frac", "io_lat_ms", "log_io_ms")),
    ("cpu-pressure", ("cpu_some_frac", "throttled")),
    ("peer-loss", ("peers_drop", "disc_5m")),
)
LOG_TS = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z ")
STATE = re.compile(r"NetworkOPs:\w+ STATE->(\w+)")
LOADMON = re.compile(r"LoadMonitor:\w+ Job: .* run: (\d+)ms wait: (\d+)ms")
IO_LINE = re.compile(r"(?:checkoutDb|getLedgerByHash) took (\d+) ms")
INVOKE = re.compile(r"invokeProtocolMessage took (\d+) ms")


def load(data):
    raw = os.path.join(data, "raw")
    meta = json.load(open(os.path.join(raw, "meta.json")))
    runs = {c: [] for c in L.NODES}
    with open(os.path.join(raw, "counter_runs.csv")) as f:
        next(f)
        for line in f:
            c, s, e, v, n = line.rstrip("\n").split(",")
            runs[c].append([int(s), int(e), int(float(v)) if float(v).is_integer() else float(v), int(n)])
    win = json.load(open(os.path.join(raw, "windows.json")))
    slices = {}
    for line in open(os.path.join(raw, "slices.jsonl")):
        r = json.loads(line)
        slices[r["id"]] = r
    logs = {}
    for line in open(os.path.join(raw, "logs.jsonl")):
        r = json.loads(line)
        logs[r["id"]] = r
    return meta, runs, win, slices, logs


def rederive(meta, runs, win):
    """Recompute events, resets, gaps and controls from committed counter runs; must equal windows.json."""
    events, resets, gaps = [], [], []
    for c in L.NODES:
        e, r, g = L.events_from_runs(c, runs[c])
        events += e
        resets += r
        gaps += g
    controls = L.all_controls(runs, events, resets, gaps, meta["window_start"], meta["window_end"])
    got = {"events": events, "resets": resets, "gaps": gaps, "controls": controls}
    norm = lambda d: json.dumps(d, sort_keys=True)  # noqa: E731
    return {k: norm(got[k]) == norm(win[k]) for k in got}, got


def at(series, t):
    """Value of the last sample at or before t (None if none)."""
    v = None
    for ts, x in series:
        if ts > t:
            break
        v = x
    return v


def by_collect(sl, ts_key, collect_ts, key):
    """Value of series `key` at the first sample whose collector timestamp equals collect_ts."""
    ts_series = sl["series"].get(ts_key, [])
    for (ts, c), (ts2, v) in zip(ts_series, sl["series"].get(key, []), strict=False):
        if c == collect_ts and ts == ts2:
            return v
    return None


def bracket(sl, t):
    """Statewatch runs bracketing window time t: hi = the run Prometheus held at the scrape at t, lo = the run
    before it. Raw scrape times are rounded to the second and query_range returns the last sample at or before
    each step, so the scrape at t is read at the next step (t + STEP)."""
    s = sl["series"].get(SW_TS, [])
    hi = at(s, t + STEP)
    prev = [c for ts, c in s if ts <= t + STEP and c < hi] if hi is not None else []
    return (max(prev) if prev else None), hi


def log_ts(line):
    m = LOG_TS.match(line)
    if not m:
        return None
    return calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")) + float("0." + (m.group(2) or "0"))


def log_features(rec, lo, hi):
    """Exit and stall signature from the filtered log lines; None values when the log is missing."""
    f = {"log": rec["status"] if rec else "log_missing"}
    if not rec or rec["status"] != "ok":
        f["log_reason"] = rec.get("reason") if rec else "no log record"
        return f
    lines = [(log_ts(x), x) for x in rec["lines"]]
    lines = [(t, x) for t, x in lines if t is not None]
    t_exit = t_back = None
    for t, x in lines:
        m = STATE.search(x)
        if not m:
            continue
        if m.group(1) != "full" and t_exit is None and (lo is None or t >= lo - 5) and t <= hi + 5:
            t_exit = t
        elif m.group(1) == "full" and t_exit is not None and t_back is None:
            t_back = t
    ref = t_exit if t_exit is not None else hi  # controls: the end of the bracket
    pre = [(t, x) for t, x in lines if ref - 60 <= t <= ref]
    f["t_exit_log"] = t_exit
    f["out_s_log"] = round(t_back - t_exit, 3) if t_exit is not None and t_back is not None else None
    f["stall_ms"] = max([max(int(a), int(b)) for _, x in pre for a, b in LOADMON.findall(x)] or [0])
    f["log_io_ms"] = max([int(a) for _, x in pre for a in IO_LINE.findall(x)] or [0])
    f["invoke_ms"] = max([int(a) for _, x in pre for a in INVOKE.findall(x)] or [0])
    f["switched_ledger"] = any(
        "after=switchedLedger" in x or "after=wrongLedger" in x for t, x in lines if abs(t - ref) <= 5
    )
    return f


def features(w, sl, rec):
    t = w["t_obs"]
    s = sl["series"]
    lo, hi = bracket(sl, t)
    f = {"id": w["id"], "container": w["container"], "t_obs": t, "lo": lo, "hi": hi}
    if lo is None or hi is None:
        f["error"] = "no statewatch bracket"
        return f
    ex = s.get("pft_statewatch_full_exits_total", [])
    a, b = by_collect(sl, SW_TS, lo, "pft_statewatch_full_exits_total"), at(ex, t + STEP)
    f["exit_in_bracket"] = None if a is None or b is None else (b != a)
    nf = [by_collect(sl, SW_TS, c, k) for c in (lo, hi) for k in NOTFULL]
    f["notfull_s"] = None if None in nf else round(sum(nf[4:]) - sum(nf[:4]), 6)
    peers = s.get("pft_statewatch_peers", [])
    base = [v for ts, v in peers if t - 600 <= ts <= t - 150]
    near = [v for ts, v in peers if t - 90 <= ts <= t + 60]
    f["peers_base"] = statistics.median(base) if base else None
    f["peers_min"] = min(near) if near else None
    f["peers_drop"] = f["peers_base"] - f["peers_min"] if base and near else None
    d1, d0 = (
        at(s.get("pft_statewatch_peer_disconnects_total", []), t),
        at(s.get("pft_statewatch_peer_disconnects_total", []), t - 300),
    )
    f["disc_5m"] = d1 - d0 if d1 is not None and d0 is not None and d1 >= d0 else None
    lat = [v for ts, v in s.get("pft_statewatch_io_latency_ms", []) if t - 120 <= ts <= t + 60]
    f["io_lat_ms"] = max(lat) if lat else None
    # resources bracket: last resources run at/before lo .. first resources run at/after hi
    rts = sorted({c for _, c in s.get(RS_TS, [])})
    r_lo = max([c for c in rts if c <= lo] or [None], key=lambda x: -1 if x is None else x)
    r_hi = min([c for c in rts if c >= hi] or [None], key=lambda x: 1e12 if x is None else x)
    f["r_lo"], f["r_hi"] = r_lo, r_hi
    if r_lo is None or r_hi is None or r_hi <= r_lo:
        f["error"] = "no resources bracket"
        return f
    dt = r_hi - r_lo

    def delta(key):
        a, b = by_collect(sl, RS_TS, r_lo, key), by_collect(sl, RS_TS, r_hi, key)
        return None if a is None or b is None else b - a

    for res, kind in (("io", "full"), ("io", "some"), ("cpu", "some"), ("cpu", "full"), ("memory", "some")):
        d = delta("pft_resources_pressure_stall_seconds_total:%s:%s" % (res, kind))
        f["%s_%s_frac" % (res, kind)] = None if d is None else round(d / dt, 4)
    d = delta("pft_resources_cpu_usage_seconds_total")
    f["cpu_cores"] = None if d is None else round(d / dt, 3)
    f["throttled"] = delta("pft_resources_cpu_throttled_periods_total")
    up = [v for _, v in s.get("pft_statewatch_node_uptime_seconds", [])]
    f["restart_in_slice"] = any(b < a for a, b in zip(up, up[1:], strict=False))
    f.update(log_features(rec, lo, hi))
    return f


def thresholds(feats_controls):
    out = {}
    for c in L.NODES:
        out[c] = {}
        for k, floor in FLOOR.items():
            vals = sorted(f[k] for f in feats_controls if f["container"] == c and f.get(k) is not None)
            p95 = vals[min(len(vals) - 1, int(0.95 * len(vals)))] if vals else None
            out[c][k] = {"floor": floor, "p95_controls": p95, "n": len(vals), "thr": max(floor, p95 or 0)}
    return out


def cross_host(f, others):
    """Distance in s between this exit's bracket and the nearest exit bracket of the other node."""
    best = None
    for o in others:
        if o["container"] == f["container"] or o.get("lo") is None:
            continue
        gap = max(0, max(o["lo"], f["lo"]) - min(o["hi"], f["hi"]))
        best = gap if best is None or gap < best else best
    return best


def classify(f, thr, others):
    """Ordered rules; every rule is evaluated, the first that fires is the class."""
    fired = []
    why = []
    if "error" in f:
        return "unattributed", fired, "no features: %s" % f["error"]
    xh = cross_host(f, others)
    f["cross_host_s"] = xh
    if xh is not None and xh <= CROSS_HOST_S:
        fired.append(("network-wide", "other node exit within %d s (<= %d)" % (xh, CROSS_HOST_S)))
    for name, keys in RULES[1:]:
        hits = []
        for k in keys:
            v, t = f.get(k), thr[f["container"]][k]["thr"]
            if v is not None and v >= t:
                hits.append("%s=%s >= %s" % (k, v, t))
            else:
                why.append("%s=%s < %s" % (k, v, t))
        if hits:
            fired.append((name, "; ".join(hits)))
    if fired:
        return fired[0][0], fired, None
    reason = "no rule fired: " + ", ".join(why)
    if f.get("log") == "ok":
        reason += "; log: job stall %d ms, out %ss, switchedLedger=%s" % (
            f.get("stall_ms", 0),
            f.get("out_s_log"),
            f.get("switched_ledger"),
        )
    else:
        reason += "; log_missing (%s)" % f.get("log_reason")
    return "unattributed", fired, reason


def analyze(data):
    meta, runs, win, slices, logs = load(data)
    same, _ = rederive(meta, runs, win)
    recon = [L.reconcile(c, runs[c], win["events"]) for c in L.NODES]
    fe = [features(w, slices[w["id"]], logs.get(w["id"])) for w in win["events"]]
    fc = [features(w, slices[w["id"]], logs.get(w["id"])) for w in win["controls"]]
    thr = thresholds(fc)
    for f in fe:
        f["class"], f["fired"], f["unattributed_reason"] = classify(f, thr, fe)
    for f in fc:
        f["class"], f["fired"], f["unattributed_reason"] = classify(f, thr, fe)
    return {
        "meta": meta,
        "rederived_equal": same,
        "reconcile": recon,
        "thresholds": thr,
        "events": fe,
        "controls": fc,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    r = analyze(a.data)
    with open(a.out, "w") as f:
        json.dump(r, f, indent=1, sort_keys=True)
        f.write("\n")
    for x in r["reconcile"]:
        print(
            "reconcile %s: counter increments %d = events %d %s"
            % (x["container"], x["increments"], x["events"], "OK" if x["ok"] else "MISMATCH")
        )
    print("rederived from counter_runs.csv == windows.json: %s" % r["rederived_equal"])
    for f in r["events"]:
        print("%s %s %s" % (f["id"], f["class"], f["unattributed_reason"] or f["fired"][0][1]))


if __name__ == "__main__":
    main()
