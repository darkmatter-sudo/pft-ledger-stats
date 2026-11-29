#!/usr/bin/env python3
"""Offline roundtime analysis: two records (validator + sentry) -> REPORT.md + results.json.

Reads only the two record files given (plain or .gz NDJSON from collect_roundtime.py) and has no
network code, so the same inputs always give byte-identical outputs (no wall-clock values, inputs
named by basename, fixed float formats, sorted JSON keys).

Usage: python3 -I roundtime/analyze_roundtime.py --a validator.ndjson.gz --b sentry.ndjson.gz \
           --report REPORT.md --json results.json
Exit 0 = report written; 1 = a check failed (hash disagreement, mean-span tolerance exceeded,
an input record without ledgers); 2 = usage error.
"""

import argparse
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script dir
import lib_roundtime as L  # noqa: E402


def f3(x):
    return "-" if x is None else f"{x:.3f}"


def f4(x):
    return "-" if x is None else f"{x:.4f}"


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def dist_row(name, d, fmt=f3):
    if not d.get("n"):
        return f"| {name} | 0 | - | - | - | - | - | - | - |"
    cells = [fmt(d[k]) for k in ("min", "p50", "p90", "p95", "p99", "max", "mean")]
    return f"| {name} | {d['n']} | " + " | ".join(cells) + " |"


DIST_HEAD = [
    "| series | n | min | p50 | p90 | p95 | p99 | max | mean |",
    "|---|---|---|---|---|---|---|---|---|",
]


def host_summary(hv):
    sl = L.slow_rounds(hv)
    slow_set = {i["li"] for i in sl["slow"]}
    gaps = {}
    for g in hv["gaps"]:
        r = gaps.setdefault(g["reason"], [0, 0])
        r[0] += 1
        r[1] += g["count"]
    o = hv["order"]
    return {
        "host": hv["host"],
        "ledgers": len(o),
        "first": o[0] if o else None,
        "last": o[-1] if o else None,
        "first_t": hv["ledgers"][o[0]]["t"] if o else None,
        "last_t": hv["ledgers"][o[-1]]["t"] if o else None,
        "missing": hv["missing"],
        "gaps": {k: {"ranges": v[0], "ledgers": v[1]} for k, v in sorted(gaps.items())},
        "counts": hv["counts"],
        "res": sorted(set(hv["res"].values())),
        "dm": L.dist([i["dm"] for i in hv["intervals"]]),
        "dct": L.dist([i["dct"] for i in hv["intervals"]]),
        "span": L.span_checks(hv),
        "slow_threshold_s": sl["threshold_s"],
        "slow": [
            dict(
                i,
                conv=hv["lc"][i["li"]]["conv"] if i["li"] in hv["lc"] else None,
                prop=hv["lc"][i["li"]]["prop"] if i["li"] in hv["lc"] else None,
            )
            for i in sl["slow"]
        ],
        "slow_abs": sl["abs"],
        "corr": L.correlations(hv, slow_set),
        "quorum": L.quorum_values(hv),
    }


def build(path_a, path_b):
    ha, hb = L.host_view(L.load(path_a)), L.host_view(L.load(path_b))
    sa, sb = host_summary(ha), host_summary(hb)
    x = L.cross(ha, hb)
    slow_a = {i["li"] for i in sa["slow"]}
    slow_b = {i["li"] for i in sb["slow"]}
    both_seen = {i["li"] for i in ha["intervals"]} & {i["li"] for i in hb["intervals"]}
    x["slow_both"] = len(slow_a & slow_b)
    x["slow_a_only"] = len((slow_a - slow_b) & both_seen)
    x["slow_b_only"] = len((slow_b - slow_a) & both_seen)
    inputs = [
        {"name": os.path.basename(p), "sha256": sha256(p), "host": s["host"]}
        for p, s in ((path_a, sa), (path_b, sb))
    ]
    problems = []
    for s in (sa, sb):
        if not s["ledgers"]:
            problems.append(f"{s['host']}: no ledgers")
        bad = [c for c in s["span"] if not c["ok"]]
        if bad:
            problems.append(f"{s['host']}: {len(bad)} run(s) outside the mean-span tolerance")
    if x["mismatch"]:
        problems.append(f"{len(x['mismatch'])} ledger(s) with different hashes on the two hosts")
    return {"inputs": inputs, "a": sa, "b": sb, "cross": x, "problems": problems}


def report(r):
    a, b, x = r["a"], r["b"], r["cross"]
    A, B = a["host"], b["host"]
    out = ["# roundtime: measured consensus-round timing, two hosts", ""]
    out += ["Generated offline by `roundtime/analyze_roundtime.py` from the two records below.", ""]
    out += ["## Inputs", "", "| host | record | sha256 |", "|---|---|---|"]
    out += [f"| {i['host']} | {i['name']} | {i['sha256']} |" for i in r["inputs"]]
    out += ["", "## Coverage", ""]
    for s in (a, b):
        out.append(
            f"- {s['host']}: ledgers {s['ledgers']} ({s['first']}..{s['last']}, "
            f"{iso(s['first_t']) if s['first_t'] else '-'}..{iso(s['last_t']) if s['last_t'] else '-'}), "
            f"missing inside range {s['missing']}, sessions {s['counts']['session']}, "
            f"connections {s['counts']['conn']}, disconnects {s['counts']['disc']}, "
            f"duplicates dropped {s['counts']['dup']}, close_time_resolution {s['res']}"
        )
        if s["gaps"]:
            for k, v in s["gaps"].items():
                out.append(f"- {s['host']} gaps {k}: {v['ranges']} range(s), {v['ledgers']} ledger(s)")
        else:
            out.append(f"- {s['host']} gaps: none")
    lo, hi = x["overlap"]
    out.append(f"- overlap {lo}..{hi}: {x['overlap_ledgers']} ledgers")
    out.append(f"- both hosts: {x['both']}; only {A}: {x['only_a']}; only {B}: {x['only_b']}")
    out.append(
        f"- inside the overlap: only {A} {len(x['only_a_in_overlap'])}, only {B} "
        f"{len(x['only_b_in_overlap'])}, neither {len(x['neither_in_overlap'])}"
    )
    out += ["", "## Round time (arrival interval, monotonic clock) vs close_time interval", ""]
    out += DIST_HEAD
    for s in (a, b):
        out.append(dist_row(f"{s['host']} arrival dm (s)", s["dm"]))
        out.append(dist_row(f"{s['host']} close_time dct (s)", s["dct"]))
    out += ["", "## Mean-span check (per run: |span arrival - span close_time| <= resolution + 2 s)", ""]
    out += [
        "| host | run | intervals | mean dm | mean dct | diff (s) | tol (s) | ok |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in (a, b):
        for c in s["span"]:
            out.append(
                f"| {s['host']} | {c['from']}..{c['to']} | {c['intervals']} | {f4(c['mean_dm'])} | "
                f"{f4(c['mean_dct'])} | {f3(c['diff_s'])} | {f3(c['tol_s'])} | {'yes' if c['ok'] else 'NO'} |"
            )
    out += ["", f"## Slow rounds (dm >= {L.SLOW_FACTOR:g} x host median)", ""]
    for s in (a, b):
        absn = ", ".join(f">= {k} s: {v}" for k, v in s["slow_abs"].items())
        out.append(
            f"- {s['host']}: threshold {f3(s['slow_threshold_s'])} s, slow rounds {len(s['slow'])}; {absn}"
        )
    out.append(
        f"- same ledger slow on both: {x['slow_both']}; slow only on {A}: {x['slow_a_only']}; "
        f"only on {B}: {x['slow_b_only']} (ledgers both hosts timed)"
    )
    for s in (a, b):
        top = sorted(s["slow"], key=lambda i: (-i["dm"], i["li"]))[: L.TOP_SLOW]
        out += [
            "",
            f"Slowest {len(top)} on {s['host']}:",
            "",
            "| ledger | dm (s) | dct (s) | txn | converge_time (s) | proposers |",
            "|---|---|---|---|---|---|",
        ]
        for i in top:
            conv = f3(i["conv"])
            prop = "-" if i["prop"] is None else str(i["prop"])
            out.append(f"| {i['li']} | {f3(i['dm'])} | {i['dct']} | {i['txn']} | {conv} | {prop} |")
    out += ["", "## last_close samples and correlations (associated samples only)", ""]
    out += DIST_HEAD
    for s in (a, b):
        out.append(dist_row(f"{s['host']} converge_time (s)", s["corr"]["conv"]))
        out.append(dist_row(f"{s['host']} proposers", s["corr"]["prop"], fmt=lambda v: f"{v:g}"))
    out.append("")
    for s in (a, b):
        c, n = s["corr"], s["counts"]
        out.append(
            f"- {s['host']}: samples {n['lc']}, associated {n['lc_assoc']}, skipped {n['skip']}; "
            f"r(dm, converge_time) {f4(c['r_dm_conv'])}, r(dm, txn) {f4(c['r_dm_txn'])}, "
            f"r(converge_time, proposers) {f4(c['r_conv_prop'])}"
        )
        out.append(
            f"- {s['host']}: slow rounds mean converge_time {f3(c['slow_mean_conv'])} s vs other "
            f"{f3(c['rest_mean_conv'])} s; mean txn {f3(c['slow_mean_txn'])} vs {f3(c['rest_mean_txn'])}"
        )
        out.append(f"- {s['host']}: validation_quorum values {json.dumps(s['quorum'])}")
    out += ["", f"## Cross-host arrival delta ({B} UTC arrival - {A} UTC arrival, same ledger)", ""]
    out += DIST_HEAD
    out.append(dist_row("delta (s)", x["delta"]))
    out.append(dist_row("abs delta (s)", x["abs_delta"]))
    out += ["", "## Hash agreement", ""]
    out.append(f"- ledgers compared: {x['both']}; hash disagreements: {len(x['mismatch'])}")
    for li in x["mismatch"][:20]:
        out.append(f"- DISAGREE ledger {li}")
    out += ["", "## Result", ""]
    if r["problems"]:
        out += [f"- PROBLEM {p}" for p in r["problems"]]
        out.append("- RESULT: FAIL")
    else:
        out.append("- RESULT: PASS (no hash disagreement, every run within the mean-span tolerance)")
    return "\n".join(out) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--a", required=True, help="first host's record (validator)")
    p.add_argument("--b", required=True, help="second host's record (sentry)")
    p.add_argument("--report", required=True)
    p.add_argument("--json", required=True)
    a = p.parse_args(argv)
    r = build(a.a, a.b)
    text = report(r)
    with open(a.report, "w") as fh:
        fh.write(text)
    with open(a.json, "w") as fh:
        json.dump(r, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"wrote {os.path.basename(a.report)} and {os.path.basename(a.json)}")
    for line in text.splitlines():
        if line.startswith("- RESULT") or line.startswith("- PROBLEM"):
            print(line[2:])
    return 1 if r["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
