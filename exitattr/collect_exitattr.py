#!/usr/bin/env python3
"""exitattr collector (read-only). Stdlib only.

Reads the validator host's Prometheus (127.0.0.1:9090, which also holds the sentry's statewatch/resources
series pulled from the sentry host) through a fixed allowlist of metric names, and the two nodes' container
logs through two fixed command shapes (`docker logs --timestamps --since --until`; the sentry's via
`ssh relay`). Writes redacted inputs under --out:

  meta.json           window, collection time, retention, sources
  counter_runs.csv    pft_statewatch_full_exits_total raw samples as runs (value change or gap > 60 s)
  windows.json        exit events (counter increments) + seeded 10x control windows
  slices.jsonl        per window: allowlisted series, [t-600, t+300] at the 15 s scrape step
  logs.jsonl          per window: filtered + redacted node log lines, or log_missing with the reason

Changes nothing on either host.
"""

import argparse
import calendar
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_exitattr as L  # noqa: E402

PROM = "http://127.0.0.1:9090"
STEP = 15
# Allowlist: the only metric names any query may touch. Selectors are built from these constants and a
# container name from lib_exitattr.NODES, never from input.
METRICS = (
    "pft_statewatch_full_exits_total",
    "pft_statewatch_collect_timestamp_seconds",
    "pft_statewatch_up",
    "pft_statewatch_peers",
    "pft_statewatch_peer_disconnects_total",
    "pft_statewatch_peer_disconnects_resources_total",
    "pft_statewatch_io_latency_ms",
    "pft_statewatch_state_duration_seconds_total",
    "pft_statewatch_node_uptime_seconds",
    "pft_resources_collect_timestamp_seconds",
    "pft_resources_up",
    "pft_resources_cpu_usage_seconds_total",
    "pft_resources_cpu_throttled_periods_total",
    "pft_resources_pressure_stall_seconds_total",
)
KEEP_LABELS = ("state", "resource", "kind")
LOG_PAD = 120  # log window: [t_prev - 120, t_obs + 120]
KEEP_LINE = re.compile(r"STATE->|Consensus mode change|:(WRN|ERR|FTL) ")
DROP_LINE = re.compile(r"Resource:WRN Charging|Consensus mode change before=observing, after=observing")
REDACT = (
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<redacted-ip>"),
    (re.compile(r"\[?(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\]?(?::\d+)?"), "<redacted-ip>"),
    (
        re.compile(r"\[?(?:[0-9a-fA-F]{1,4}:){1,6}:(?:[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4})*)?\]?(?::\d+)?"),
        "<redacted-ip>",
    ),
    (re.compile(r"\bn[1-9A-HJ-NP-Za-km-z]{50,52}\b"), "<key>"),
    (re.compile(r"\br[1-9A-HJ-NP-Za-km-z]{24,34}\b"), "<acct>"),
)


def utc(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


def redact(s):
    for rx, rep in REDACT:
        s = rx.sub(rep, s)
    return s


def prom(path, params):
    url = PROM + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as r:
        doc = json.load(r)
    if doc.get("status") != "success":
        raise RuntimeError("prometheus %s: %s" % (path, doc.get("error")))
    return doc["data"]


def selector(names, container):
    if container not in L.NODES:
        raise ValueError("container not allowed: %r" % container)
    for n in names:
        if n not in METRICS:
            raise ValueError("metric not allowlisted: %r" % n)
    return '{__name__=~"^(%s)$",container="%s"}' % ("|".join(names), container)


def key_of(metric):
    k = metric["__name__"]
    for lab in KEEP_LABELS:
        if lab in metric:
            k += ":" + metric[lab]
    return k


def fnum(v):
    f = float(v)
    return int(f) if f.is_integer() else f


def collect_counter(w0, w1):
    rows, firsts = [], {}
    for c in L.NODES:
        d = prom(
            "/api/v1/query",
            {"query": "%s[%ds]" % (selector(["pft_statewatch_full_exits_total"], c), w1 - w0), "time": w1},
        )
        if len(d["result"]) != 1:
            raise RuntimeError("%s: expected 1 exits series, got %d" % (c, len(d["result"])))
        samples = [(int(round(float(t))), fnum(v)) for t, v in d["result"][0]["values"]]
        firsts[c] = (samples[0][0], samples[-1][0], len(samples))
        for r in L.runs_from_samples(samples):
            rows.append((c, r[0], r[1], r[2], r[3]))
    return rows, firsts


def collect_slice(w):
    t = w["t_obs"]
    d = prom(
        "/api/v1/query_range",
        {
            "query": selector(METRICS, w["container"]),
            "start": t - L.SLICE_BEFORE,
            "end": t + L.SLICE_AFTER,
            "step": STEP,
        },
    )
    series = {}
    for r in d["result"]:
        k = key_of(r["metric"])
        if k in series:
            raise RuntimeError("duplicate series key %s in %s" % (k, w["id"]))
        series[k] = [[int(round(float(ts))), fnum(v)] for ts, v in r["values"]]
    return {"id": w["id"], "container": w["container"], "series": dict(sorted(series.items()))}


def log_cmd(container, since, until):
    s, u = L.iso(since), L.iso(until)
    if container == "postfiatd":
        return ["sudo", "-n", "docker", "logs", "--timestamps", "--since", s, "--until", u, "postfiatd"]
    if container == "postfiatd-sentry":
        return [
            "ssh",
            "-o",
            "BatchMode=yes",
            "relay",
            "sudo -n docker logs --timestamps --since %s --until %s postfiatd-sentry" % (s, u),
        ]
    raise ValueError(container)


def earliest_log(container):
    """Timestamp of the first retained log line (reads one line, then stops the reader)."""
    if container == "postfiatd":
        cmd = ["sudo", "-n", "docker", "logs", "--timestamps", "postfiatd"]
    else:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "relay",
            "sudo -n docker logs --timestamps postfiatd-sentry 2>&1 | head -1",
        ]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = p.stdout.readline()
    p.kill()
    p.wait()
    return utc(out.split(" ", 1)[0][:19] + "Z")


def collect_logs(w, first_log):
    lo = (w["t_prev"] if "t_prev" in w else w["t_obs"] - 60) - LOG_PAD
    hi = w["t_obs"] + LOG_PAD
    rec = {"id": w["id"], "container": w["container"], "since": lo, "until": hi}
    if lo < first_log[w["container"]]:
        rec.update(
            status="log_missing",
            reason="window starts before the earliest retained log line %s (json-file rotation)"
            % L.iso(first_log[w["container"]]),
        )
        return rec
    p = subprocess.run(log_cmd(w["container"], lo, hi), capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        rec.update(status="log_missing", reason="docker logs rc=%d" % p.returncode)
        return rec
    lines = (p.stdout + p.stderr).splitlines()
    kept = [redact(x) for x in lines if KEEP_LINE.search(x) and not DROP_LINE.search(x)]
    rec.update(status="ok", lines_total=len(lines), lines=sorted(kept))
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True, help="window start, UTC ISO (retention edge)")
    ap.add_argument("--end", required=True, help="window end, UTC ISO (pinned)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    w0, w1 = utc(a.start), utc(a.end)
    if w1 > time.time():
        sys.exit("--end is in the future")
    os.makedirs(a.out, exist_ok=False)
    rt = prom("/api/v1/status/runtimeinfo", {})
    print(
        "collector: window %s .. %s, prometheus retention %s" % (L.iso(w0), L.iso(w1), rt["storageRetention"])
    )

    rows, firsts = collect_counter(w0, w1)
    with open(os.path.join(a.out, "counter_runs.csv"), "w") as f:
        f.write("container,start,end,value,samples\n")
        for r in rows:
            f.write("%s,%d,%d,%s,%d\n" % r)
    for c, (s0, s1, n) in firsts.items():
        print(
            "counter %s: %d raw samples %s .. %s, %d runs"
            % (c, n, L.iso(s0), L.iso(s1), sum(1 for r in rows if r[0] == c))
        )

    runs = {c: [[r[1], r[2], r[3], r[4]] for r in rows if r[0] == c] for c in L.NODES}
    events, resets, gaps = [], [], []
    for c in L.NODES:
        e, r, g = L.events_from_runs(c, runs[c])
        events += e
        resets += r
        gaps += g
    for c in L.NODES:
        rec = L.reconcile(c, runs[c], events)
        print(
            "reconcile %s: segments %s increments %d events %d %s"
            % (c, rec["segments"], rec["increments"], rec["events"], "OK" if rec["ok"] else "MISMATCH")
        )
    controls = L.all_controls(runs, events, resets, gaps, w0, w1)
    print("events %d, resets %d, gaps %d, controls %d" % (len(events), len(resets), len(gaps), len(controls)))
    with open(os.path.join(a.out, "windows.json"), "w") as f:
        json.dump(
            {"events": events, "resets": resets, "gaps": gaps, "controls": controls},
            f,
            indent=1,
            sort_keys=True,
        )
        f.write("\n")

    wins = events + controls
    with open(os.path.join(a.out, "slices.jsonl"), "w") as f:
        for i, w in enumerate(wins):
            f.write(json.dumps(collect_slice(w), sort_keys=True, separators=(",", ":")) + "\n")
            if i % 50 == 0:
                print("slices %d/%d" % (i, len(wins)), flush=True)
    print("slices %d/%d done" % (len(wins), len(wins)))

    first_log = {c: earliest_log(c) for c in L.NODES}
    for c, t in first_log.items():
        print("earliest retained log line %s: %s" % (c, L.iso(t)))
    status = {}
    with open(os.path.join(a.out, "logs.jsonl"), "w") as f:
        for w in wins:
            rec = collect_logs(w, first_log)
            status[rec["status"]] = status.get(rec["status"], 0) + 1
            f.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
    print("logs: %s" % json.dumps(status, sort_keys=True))

    meta = {
        "window_start": w0,
        "window_end": w1,
        "collected_at": int(time.time()),
        "prometheus_retention": rt["storageRetention"],
        "step_s": STEP,
        "metrics": list(METRICS),
        "first_sample": {c: v[0] for c, v in firsts.items()},
        "earliest_log": first_log,
        "seed": L.SEED,
        "controls_per_event": L.CONTROLS_PER_EVENT,
    }
    with open(os.path.join(a.out, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1, sort_keys=True)
        f.write("\n")
    print("collector: done")


if __name__ == "__main__":
    main()
