#!/usr/bin/env python3
"""exitattr report: data/ -> data/results.json, REPORT.md, charts/*.svg. Offline and deterministic: the same
committed inputs give byte-identical outputs (no clocks, sorted keys, seeded shuffles). Stdlib only."""

import argparse
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_exitattr as A  # noqa: E402
import lib_exitattr as L  # noqa: E402

SHUFFLES = 1000
NODE_NAME = {"postfiatd": "validator", "postfiatd-sentry": "sentry"}
COLOR = {"postfiatd": "#2a78d6", "postfiatd-sentry": "#eb6834"}  # categorical slots 1, 2 (reference palette)
INK, MUTED, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
CLASSES = ("network-wide", "io-stall", "cpu-pressure", "peer-loss", "unattributed")


def shuffled_baseline(r):
    """Shuffled-time control for the network-wide rule: shift the sentry's exit brackets by one seeded circular
    offset (>= 1 h, modulo the window) and count validator exits that still match within CROSS_HOST_S."""
    w0, w1 = r["meta"]["window_start"], r["meta"]["window_end"]
    span = w1 - w0
    ev = [e for e in r["events"] if e.get("lo") is not None]
    val = [e for e in ev if e["container"] == "postfiatd"]
    sen = [e for e in ev if e["container"] == "postfiatd-sentry"]
    rng = random.Random("%s:shuffle" % L.SEED)
    counts = []
    for _ in range(SHUFFLES):
        d = rng.randint(3600, span - 3600)
        moved = []
        for e in sen:
            lo = w0 + (e["lo"] - w0 + d) % span
            moved.append({"container": e["container"], "lo": lo, "hi": lo + (e["hi"] - e["lo"])})
        counts.append(sum(1 for v in val if (A.cross_host(v, moved) or 1e9) <= A.CROSS_HOST_S))
    observed = sum(
        1
        for v in val
        if (v.get("cross_host_s") if v.get("cross_host_s") is not None else 1e9) <= A.CROSS_HOST_S
    )
    return {
        "shuffles": SHUFFLES,
        "mean": round(sum(counts) / len(counts), 4),
        "max": max(counts),
        "observed": observed,
        "p_ge_observed": round(sum(1 for c in counts if c >= observed) / len(counts), 4),
    }


def rates(r):
    out = {}
    for c in L.NODES:
        ev = [e for e in r["events"] if e["container"] == c]
        co = [e for e in r["controls"] if e["container"] == c]
        row = {}
        for name in CLASSES[:-1]:
            fe = sum(1 for e in ev if any(f[0] == name for f in e["fired"]))
            fc = sum(1 for e in co if any(f[0] == name for f in e["fired"]))
            row[name] = [fe, len(ev), fc, len(co)]
        for k in ("stall_ms", "switched_ledger"):
            le = [e for e in ev if e.get("log") == "ok"]
            lc = [e for e in co if e.get("log") == "ok"]
            if k == "stall_ms":
                row["log stall >= 3000 ms"] = [
                    sum(1 for e in le if e["stall_ms"] >= 3000),
                    len(le),
                    sum(1 for e in lc if e["stall_ms"] >= 3000),
                    len(lc),
                ]
            else:
                row["log switchedLedger"] = [
                    sum(1 for e in le if e[k]),
                    len(le),
                    sum(1 for e in lc if e[k]),
                    len(lc),
                ]
        out[c] = row
    return out


# ---------- charts (static SVG; every mark carries a <title> tooltip) ----------


def svg_timeline(r):
    w0, w1 = r["meta"]["window_start"], r["meta"]["window_end"]
    W, H, x0, x1 = 900, 190, 90, 880
    X = lambda t: x0 + (t - w0) / (w1 - w0) * (x1 - x0)  # noqa: E731
    rows = {"postfiatd": 70, "postfiatd-sentry": 130}
    o = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" font-family="sans-serif" font-size="12">'
        % (W, H),
        '<rect width="%d" height="%d" fill="%s"/>' % (W, H, SURF),
        '<text x="10" y="20" fill="%s" font-size="14">Full exits per node, %s .. %s (UTC)</text>'
        % (INK, L.iso(w0)[:10], L.iso(w1)[:16]),
    ]
    day = w0 - w0 % 86400 + 86400
    while day < w1:
        o.append('<line x1="%.1f" x2="%.1f" y1="40" y2="160" stroke="%s"/>' % (X(day), X(day), GRID))
        if (day // 86400) % 2 == 0:
            o.append(
                '<text x="%.1f" y="178" fill="%s" text-anchor="middle">%s</text>'
                % (X(day), MUTED, L.iso(day)[5:10])
            )
        day += 86400
    for c, y in rows.items():
        el = r["meta"]["earliest_log"][c]
        o.append(
            '<rect x="%.1f" y="%d" width="%.1f" height="24" fill="%s" opacity="0.10"><title>%s log retained from %s</title></rect>'
            % (X(el), y - 12, x1 - X(el), COLOR[c], NODE_NAME[c], L.iso(el))
        )
        o.append('<line x1="%d" x2="%d" y1="%d" y2="%d" stroke="%s"/>' % (x0, x1, y, y, GRID))
        o.append(
            '<text x="%d" y="%d" fill="%s" text-anchor="end">%s</text>' % (x0 - 8, y + 4, INK, NODE_NAME[c])
        )
        for e in r["events"]:
            if e["container"] != c:
                continue
            fill = COLOR[c] if e.get("log") == "ok" else SURF
            o.append(
                '<circle cx="%.1f" cy="%d" r="5" fill="%s" stroke="%s" stroke-width="2"><title>%s %s class=%s</title></circle>'
                % (X(e["t_obs"]), y, fill, COLOR[c], e["id"], L.iso(e["t_obs"]), e["class"])
            )
    o.append(
        '<text x="%d" y="%d" fill="%s">filled = node log retained (shaded band); hollow = log_missing</text>'
        % (x0, 32, MUTED)
    )
    o.append("</svg>")
    return "\n".join(o) + "\n"


def svg_features(r):
    """Small multiples: event (filled) vs control (hollow) values per feature, one panel each, shared layout."""
    feats = [
        ("stall_ms", "log: longest job stall before exit (ms)"),
        ("cpu_some_frac", "CPU PSI some, share of bracket"),
        ("io_full_frac", "I/O PSI full, share of bracket"),
        ("peers_drop", "peers below 10-min median"),
    ]
    W, PH = 900, 120
    H = 40 + PH * len(feats)
    x0, x1 = 300, 880
    o = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" font-family="sans-serif" font-size="12">'
        % (W, H),
        '<rect width="%d" height="%d" fill="%s"/>' % (W, H, SURF),
        '<text x="10" y="20" fill="%s" font-size="14">Exit windows (filled) vs seeded control windows (hollow)</text>'
        % INK,
    ]
    for i, (k, label) in enumerate(feats):
        top = 40 + i * PH
        vals = [e.get(k) for e in r["events"] + r["controls"] if e.get(k) is not None]
        vmax = max(vals + [1e-9]) * 1.05
        X = lambda v, vmax=vmax: x0 + v / vmax * (x1 - x0)  # noqa: E731
        o.append('<text x="10" y="%d" fill="%s">%s</text>' % (top + 20, INK, label))
        for j, c in enumerate(L.NODES):
            y = top + 45 + j * 35
            o.append(
                '<text x="%d" y="%d" fill="%s" text-anchor="end">%s</text>'
                % (x0 - 8, y + 4, MUTED, NODE_NAME[c])
            )
            o.append('<line x1="%d" x2="%d" y1="%d" y2="%d" stroke="%s"/>' % (x0, x1, y, y, GRID))
            for e in r["controls"]:
                if e["container"] == c and e.get(k) is not None:
                    o.append(
                        '<circle cx="%.1f" cy="%d" r="4" fill="none" stroke="%s" stroke-width="1.5" opacity="0.6"><title>%s %s=%s</title></circle>'
                        % (X(e[k]), y - 6, COLOR[c], e["id"], k, e[k])
                    )
            for e in r["events"]:
                if e["container"] == c and e.get(k) is not None:
                    o.append(
                        '<circle cx="%.1f" cy="%d" r="5" fill="%s" stroke="%s" stroke-width="2"><title>%s %s=%s</title></circle>'
                        % (X(e[k]), y + 6, COLOR[c], SURF, e["id"], k, e[k])
                    )
        o.append('<text x="%d" y="%d" fill="%s">0</text>' % (x0, top + 112, MUTED))
        o.append(
            '<text x="%d" y="%d" fill="%s" text-anchor="end">%s</text>'
            % (x1, top + 112, MUTED, round(vmax, 4))
        )
    o.append("</svg>")
    return "\n".join(o) + "\n"


# ---------- REPORT.md ----------


def fmt_rate(a, n, b, m):
    pa = "%d/%d" % (a, n) + (" (%.0f%%)" % (100 * a / n) if n else "")
    pb = "%d/%d" % (b, m) + (" (%.0f%%)" % (100 * b / m) if m else "")
    return pa, pb


def worked(r, data):
    """The earliest event with a retained log: numbered raw slice samples and log lines behind its class."""
    ev = sorted((e for e in r["events"] if e.get("log") == "ok"), key=lambda e: e["t_obs"])
    if not ev:
        return ["No event has a retained node log."]
    e = ev[0]
    _, _, _, slices, logs = A.load(data)
    sl, rec = slices[e["id"]], logs[e["id"]]
    lo, hi, r_lo, r_hi = e["lo"], e["hi"], e["r_lo"], e["r_hi"]
    out = [
        "Event `%s` (%s): Prometheus first showed the increment at %s; statewatch bracket lo=%s hi=%s; "
        "resources bracket %s .. %s. Lines are numbered within this section; metric rows are "
        "`series @ scrape-step: value` from `data/raw/slices.jsonl` (record id `%s`), log rows are entries of that "
        "record's `lines` array in `data/raw/logs.jsonl` (index in brackets)."
        % (
            e["id"],
            NODE_NAME[e["container"]],
            L.iso(e["t_obs"]),
            L.iso(lo),
            L.iso(hi),
            L.iso(r_lo),
            L.iso(r_hi),
            e["id"],
        ),
        "",
        "```",
    ]
    n = 0
    keys = [
        A.SW_TS,
        "pft_statewatch_full_exits_total",
        "pft_statewatch_state_duration_seconds_total:syncing",
        "pft_statewatch_state_duration_seconds_total:tracking",
        "pft_statewatch_peers",
        "pft_statewatch_io_latency_ms",
    ]
    for k in keys:
        # the two scrape steps that carry the lo and hi statewatch runs
        for c in (lo, hi):
            for (ts, cc), (_, v) in zip(sl["series"][A.SW_TS], sl["series"][k], strict=False):
                if cc == c:
                    n += 1
                    out.append("%3d  %s @ %s: %s" % (n, k, L.iso(ts), v))
                    break
    for k in (
        "pft_resources_pressure_stall_seconds_total:io:full",
        "pft_resources_pressure_stall_seconds_total:cpu:some",
        "pft_resources_cpu_usage_seconds_total",
    ):
        for c in (r_lo, r_hi):
            for (ts, cc), (_, v) in zip(sl["series"][A.RS_TS], sl["series"][k], strict=False):
                if cc == c:
                    n += 1
                    out.append("%3d  %s @ %s: %s" % (n, k, L.iso(ts), v))
                    break
    t_exit = e.get("t_exit_log")
    for i, x in enumerate(rec["lines"]):
        t = A.log_ts(x)
        if t is None or t_exit is None or not (t_exit - 60 <= t <= t_exit + 5):
            continue
        if not (A.STATE.search(x) or "switchedLedger" in x or (A.LOADMON.search(x) and "WRN" in x)):
            continue
        n += 1
        out.append("%3d  [%d] %s" % (n, i, x[:200]))
        if n > 60:
            out.append("     ... (truncated; full record in logs.jsonl)")
            break
    out += [
        "```",
        "",
        "Derived: not-full time in the bracket %s s (syncing+tracking+connected+disconnected durations, hi minus lo); "
        "I/O PSI full %s and CPU PSI some %s of the resources bracket; io_latency_ms max %s; peers drop %s; "
        "disconnects in 5 min %s; log: STATE-> exit at %s, back to full after %s s, longest job stall in the 60 s "
        "before the exit %s ms, switchedLedger=%s."
        % (
            e["notfull_s"],
            e["io_full_frac"],
            e["cpu_some_frac"],
            e["io_lat_ms"],
            e["peers_drop"],
            e["disc_5m"],
            L.iso(e["t_exit_log"]) if e.get("t_exit_log") else None,
            e["out_s_log"],
            e["stall_ms"],
            e["switched_ledger"],
        ),
        "",
        "`not-full s` counts only the part of a drop that had ended before the `hi` statewatch run read "
        "`server_info`; the log's back-to-full time is the whole drop.",
        "",
        "Class: **%s**. %s"
        % (
            e["class"],
            ("Fired: " + "; ".join("%s (%s)" % f for f in e["fired"]))
            if e["fired"]
            else "No rule fired. Reason: " + e["unattributed_reason"],
        ),
    ]
    return out


def summary(r):
    ev = r["events"]
    nf = sorted(e["notfull_s"] for e in ev if e.get("notfull_s") is not None)
    cls = {c: sum(1 for e in ev if e["class"] == c) for c in CLASSES}
    le = [e for e in ev if e.get("log") == "ok"]
    lc = [e for e in r["controls"] if e.get("log") == "ok"]
    st = sorted(e["stall_ms"] for e in le)
    return [
        "- %d exits (validator %d, sentry %d); median not-full time in the bracket %s s (range %s .. %s s)."
        % (
            len(ev),
            sum(1 for e in ev if e["container"] == "postfiatd"),
            sum(1 for e in ev if e["container"] == "postfiatd-sentry"),
            nf[len(nf) // 2] if nf else None,
            nf[0] if nf else None,
            nf[-1] if nf else None,
        ),
        "- Classes: %s." % ", ".join("%s %d" % (c, n) for c, n in cls.items()),
        "- Host metrics do not separate exits from controls: CPU/I/O PSI, io_latency, peers and disconnects of every "
        "exit stay under the thresholds, which are the controls' own p95 or a fixed floor (table below). No exit of one "
        "node falls within %d s of an exit of the other (nearest pair %s s apart)."
        % (
            A.CROSS_HOST_S,
            min((e["cross_host_s"] for e in ev if e.get("cross_host_s") is not None), default=None),
        ),
        "- Exits with a retained node log: %d. In %d of them the log shows `STATE->syncing` right after a job-queue "
        "stall (longest LoadMonitor run/wait in the 60 s before: %s ms) and a `switchedLedger` consensus mode change; "
        "back to `full` within %s s. Log-covered control windows: %d, with switchedLedger in %d and a stall >= 3000 ms "
        "in %d."
        % (
            len(le),
            sum(1 for e in le if e["switched_ledger"] and e["stall_ms"] >= 1000),
            ", ".join(str(x) for x in st),
            max((e["out_s_log"] for e in le if e.get("out_s_log") is not None), default=None),
            len(lc),
            sum(1 for e in lc if e["switched_ledger"]),
            sum(1 for e in lc if e["stall_ms"] >= 3000),
        ),
        "- Reading: in the logged cases the node process stalls for seconds without CPU, I/O or memory pressure "
        "visible at the container level, falls behind one ledger and re-syncs in 2-3 s. The documented rules "
        "therefore leave every exit `unattributed`, with the reason recorded per exit. The log signature is "
        "evidence about the mechanism, not a rule: %d of %d exits have no retained log."
        % (len(ev) - len(le), len(ev)),
    ]


def report(r, data):
    m = r["meta"]
    sh = r["shuffle"]
    lines = (
        [
            "# exitattr: why do the two nodes briefly leave `full`?",
            "",
            "Read-only attribution of every `pft_statewatch_full_exits_total` increment (PFTNodeBriefFullExit) on the "
            "validator (`postfiatd`) and the sentry (`postfiatd-sentry`) over the Prometheus retention window. "
            "Generated by `report_exitattr.py` from the committed inputs in `data/raw/` (see README for the rebuild).",
            "",
            "## Summary",
            "",
        ]
        + summary(r)
        + [
            "",
            "## Window and inputs",
            "",
            "- Window: %s .. %s (Prometheus retention %s; first raw sample validator %s, sentry %s)."
            % (
                L.iso(m["window_start"]),
                L.iso(m["window_end"]),
                m["prometheus_retention"],
                L.iso(m["first_sample"]["postfiatd"]),
                L.iso(m["first_sample"]["postfiatd-sentry"]),
            ),
            "- Node logs retained (json-file rotation): validator from %s, sentry from %s. Windows before that are "
            "`log_missing` and are classified from metrics only."
            % (L.iso(m["earliest_log"]["postfiatd"]), L.iso(m["earliest_log"]["postfiatd-sentry"])),
            "- Controls: %d per exit, seed `%s`, same node, >= %d s from any exit/reset/gap on either node, >= %d s apart, "
            "whole metric slice inside one constant counter run."
            % (m["controls_per_event"], m["seed"], L.CONTROL_QUIET_S, L.CONTROL_SPACING_S),
            "- Re-derived from `counter_runs.csv` == `windows.json`: %s." % r["rederived_equal"],
            "",
            "## Counter-to-event reconciliation",
            "",
            "```",
        ]
    )
    for x in r["reconcile"]:
        lines.append(
            "%s: counter segments (first,last) %s -> increments %d = events %d %s"
            % (x["container"], x["segments"], x["increments"], x["events"], "OK" if x["ok"] else "MISMATCH")
        )
    lines += ["```", "", "## Classes", "", "| class | validator | sentry | total |", "|---|---|---|---|"]
    for cl in CLASSES:
        a = sum(1 for e in r["events"] if e["container"] == "postfiatd" and e["class"] == cl)
        b = sum(1 for e in r["events"] if e["container"] == "postfiatd-sentry" and e["class"] == cl)
        lines.append("| %s | %d | %d | %d |" % (cl, a, b, a + b))
    lines += [
        "",
        "Rules (evaluated in this order; the first that fires is the class, all fired rules are listed):",
        "",
        "1. network-wide: the other node's exit bracket lies within %d s of this one." % A.CROSS_HOST_S,
        "2. io-stall: `io_full_frac`, `io_lat_ms` or `log_io_ms` >= threshold.",
        "3. cpu-pressure: `cpu_some_frac` or `throttled` >= threshold.",
        "4. peer-loss: `peers_drop` or `disc_5m` >= threshold.",
        "5. otherwise unattributed, with every rule's value vs threshold and the log signature.",
        "",
        "Threshold = max(fixed floor, p95 of the same node's control windows):",
        "",
        "| feature | floor | validator p95 (n) -> thr | sentry p95 (n) -> thr |",
        "|---|---|---|---|",
    ]
    for k in A.FLOOR:
        a, b = r["thresholds"]["postfiatd"][k], r["thresholds"]["postfiatd-sentry"][k]
        lines.append(
            "| %s | %s | %s (%d) -> %s | %s (%d) -> %s |"
            % (k, a["floor"], a["p95_controls"], a["n"], a["thr"], b["p95_controls"], b["n"], b["thr"])
        )
    lines += [
        "",
        "## Event vs control rates",
        "",
        "| node | signal | exits | controls |",
        "|---|---|---|---|",
    ]
    for c in L.NODES:
        for name, (a, n, b, mm) in r["rates"][c].items():
            pa, pb = fmt_rate(a, n, b, mm)
            lines.append("| %s | %s | %s | %s |" % (NODE_NAME[c], name, pa, pb))
    lines += [
        "",
        "Network-wide rule, shuffled-time control: the sentry's exit brackets shifted by %d seeded circular offsets "
        "(>= 1 h): mean %s validator matches per shuffle (max %d); observed %d; share of shuffles >= observed %s. "
        "Controls cannot match this rule by construction (they sit >= %d s from every exit), so the shuffle is its "
        "baseline."
        % (sh["shuffles"], sh["mean"], sh["max"], sh["observed"], sh["p_ge_observed"], L.CONTROL_QUIET_S),
        "",
        "![exits per node](charts/timeline.svg)",
        "",
        "![event vs control features](charts/features.svg)",
        "",
        "## Every exit",
        "",
        "| id | node | first seen | not-full s | class | log | job stall ms | switchedLedger | fired / unattributed reason |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for e in sorted(r["events"], key=lambda e: (e["t_obs"], e["id"])):
        why = "; ".join("%s: %s" % f for f in e["fired"]) if e["fired"] else e["unattributed_reason"]
        lines.append(
            "| %s | %s | %s | %s | %s | %s | %s | %s | %s |"
            % (
                e["id"],
                NODE_NAME[e["container"]],
                L.iso(e["t_obs"]),
                e.get("notfull_s"),
                e["class"],
                e.get("log"),
                e.get("stall_ms", "-"),
                e.get("switched_ledger", "-"),
                why,
            )
        )
    lines += ["", "## Worked event", ""] + worked(r, data)
    return "\n".join(lines) + "\n"


def build(data, out_dir, results_path=None):
    r = A.analyze(data)
    r["shuffle"] = shuffled_baseline(r)
    r["rates"] = rates(r)
    os.makedirs(os.path.join(out_dir, "charts"), exist_ok=True)
    with open(results_path or os.path.join(data, "results.json"), "w") as f:
        json.dump(r, f, indent=1, sort_keys=True)
        f.write("\n")
    with open(os.path.join(out_dir, "charts", "timeline.svg"), "w") as f:
        f.write(svg_timeline(r))
    with open(os.path.join(out_dir, "charts", "features.svg"), "w") as f:
        f.write(svg_features(r))
    with open(os.path.join(out_dir, "REPORT.md"), "w") as f:
        f.write(report(r, data))
    return r


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True, help="directory for REPORT.md and charts/")
    ap.add_argument("--results", help="results.json path (default: DATA/results.json)")
    a = ap.parse_args(argv)
    r = build(a.data, a.out, a.results)
    for x in r["reconcile"]:
        print(
            "reconcile %s: counter increments %d = events %d %s"
            % (x["container"], x["increments"], x["events"], "OK" if x["ok"] else "MISMATCH")
        )
    print("rederived == windows.json: %s" % r["rederived_equal"])
    print("classes: %s" % {c: sum(1 for e in r["events"] if e["class"] == c) for c in CLASSES})
    print("shuffle: %s" % r["shuffle"])


if __name__ == "__main__":
    main()
