#!/usr/bin/env python3
"""Native-PFT fee burn and ledger cadence over time, from extracted header points (offline, stdlib only).

Inputs: POINTS (extract_points.py output) and optional FRESH (fresh_point.json: a current validated
header read from the own node and the public RPC, already compared there). Every consecutive pair of
distinct points is an interval with burn = total_coins(a) - total_coins(b) drops, dt = close_time delta,
dl = ledger_index delta. An interval with burn < 0 (total_coins went UP) is flagged NONMONOTONIC.

Intervals with dt <= DENSE_MAX_S (1 h) are "dense" and are bucketed by the UTC day / ISO week of their
start; day and week rates use only dense intervals (burn * 86400 / covered seconds), with coverage shown.
Longer intervals are "gaps": they are reported one by one with their average rate and never spread over
days. Close times are rounded to the network's close_time_resolution (10 s), so single-ledger rates are
not meaningful; rates are reported per day/week/gap.

Writes OUT/REPORT.md, OUT/analysis.json, OUT/intervals.csv (every interval with its inputs) and, with
--charts (needs matplotlib), OUT/burn.png. Prints INPUT/INTERVAL/DAY/WEEK/GAP/TOP lines with inputs.
Exit 0 iff no NONMONOTONIC interval and the point/span minimums hold.

Usage: ./analyze_burntrend.py --points points.json [--fresh fresh_point.json] --out DIR [--charts]
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone

RIPPLE_EPOCH = 946684800
DENSE_MAX_S = 3600
TOP_MIN_S = 3600  # rank interval rates only over >= 1 h, where 10 s close-time rounding is < 0.3%
MIN_POINTS = 100
MIN_SPAN_DAYS = 45
DROPS_PER_PFT = 1_000_000


def iso(t):
    return datetime.fromtimestamp(t + RIPPLE_EPOCH, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def day_of(t):
    return iso(t)[:10]


def week_of(t):
    y, w, _ = datetime.fromtimestamp(t + RIPPLE_EPOCH, tz=timezone.utc).isocalendar()
    return f"{y}-W{w:02d}"


def rate_per_day(burn, dt):
    """drops/day, exact rational rounded half-up to 0.1 drop; None when dt == 0."""
    if dt <= 0:
        return None
    return round(burn * 86400 / dt, 1)


def load_points(points_path, fresh_path):
    """-> (sorted points, fresh-or-None). A fresh point must agree with any committed point it repeats."""
    with open(points_path, encoding="utf-8") as f:
        doc = json.load(f)
    pts = {p["ledger_index"]: p for p in doc["points"]}
    fresh = None
    if fresh_path:
        with open(fresh_path, encoding="utf-8") as f:
            fresh = json.load(f)
        p = {"ledger_index": fresh["ledger_index"], "close_time": fresh["close_time"],
             "total_coins": fresh["total_coins"], "ledger_hash": fresh["ledger_hash"],
             "source": "fresh:" + os.path.basename(fresh_path), "blob": None, "n_files": 1}
        old = pts.get(p["ledger_index"])
        if old and (old["total_coins"], old["close_time"]) != (p["total_coins"], p["close_time"]):
            raise SystemExit(f"fresh point {p['ledger_index']} disagrees with committed {old['source']}")
        pts.setdefault(p["ledger_index"], p)
    return [pts[k] for k in sorted(pts)], doc, fresh


def intervals(points):
    out = []
    for a, b in zip(points, points[1:], strict=False):
        dl = b["ledger_index"] - a["ledger_index"]
        dt = b["close_time"] - a["close_time"]
        burn = a["total_coins"] - b["total_coins"]
        out.append({
            "li_a": a["ledger_index"], "li_b": b["ledger_index"], "t_a": a["close_time"], "t_b": b["close_time"],
            "tc_a": a["total_coins"], "tc_b": b["total_coins"], "dl": dl, "dt": dt, "burn": burn,
            "kind": "dense" if dt <= DENSE_MAX_S else "gap", "nonmonotonic": burn < 0,
            "rate_day": rate_per_day(burn, dt), "mean_close_s": round(dt / dl, 3) if dl else None,
        })
    return out


def bucket(ivs, keyf):
    """Aggregate dense intervals by key of their start time."""
    agg = {}
    for iv in ivs:
        if iv["kind"] != "dense":
            continue
        k = keyf(iv["t_a"])
        a = agg.setdefault(k, {"key": k, "n": 0, "burn": 0, "dt": 0, "dl": 0, "li_first": iv["li_a"]})
        a["n"] += 1
        a["burn"] += iv["burn"]
        a["dt"] += iv["dt"]
        a["dl"] += iv["dl"]
        a["li_last"] = iv["li_b"]
    rows = []
    for k in sorted(agg):
        a = agg[k]
        a["rate_day"] = rate_per_day(a["burn"], a["dt"])
        a["mean_close_s"] = round(a["dt"] / a["dl"], 3) if a["dl"] else None
        a["coverage_h"] = round(a["dt"] / 3600, 2)
        rows.append(a)
    return rows


def analyse(points):
    ivs = intervals(points)
    first, last = points[0], points[-1]
    span_s = last["close_time"] - first["close_time"]
    total_burn = first["total_coins"] - last["total_coins"]
    days = bucket(ivs, day_of)
    weeks = bucket(ivs, week_of)
    gaps = [iv for iv in ivs if iv["kind"] == "gap"]
    dense = [iv for iv in ivs if iv["kind"] == "dense"]
    dense_burn = sum(iv["burn"] for iv in dense)
    dense_dt = sum(iv["dt"] for iv in dense)
    long_ivs = [iv for iv in ivs if iv["dt"] >= TOP_MIN_S]
    top_iv = sorted(long_ivs, key=lambda iv: (-iv["rate_day"], iv["li_a"]))[:5]
    singles = sorted([iv for iv in ivs if iv["dl"] == 1], key=lambda iv: (-iv["burn"], iv["li_a"]))
    top_ledgers = singles[:5]
    max_single = singles[0]["burn"] if singles else None
    ties = sum(1 for iv in singles if iv["burn"] == max_single)
    top_days = sorted([d for d in days if d["dt"] >= 6 * 3600], key=lambda d: (-d["rate_day"], d["key"]))[:5]
    return {
        "n_points": len(points), "n_intervals": len(ivs), "n_dense": len(dense), "n_gaps": len(gaps),
        "first": {k: first[k] for k in ("ledger_index", "close_time", "total_coins", "source")},
        "last": {k: last[k] for k in ("ledger_index", "close_time", "total_coins", "source")},
        "span_s": span_s, "span_days": round(span_s / 86400, 2), "total_burn": total_burn,
        "total_dl": last["ledger_index"] - first["ledger_index"],
        "overall_rate_day": rate_per_day(total_burn, span_s),
        "overall_mean_close_s": round(span_s / (last["ledger_index"] - first["ledger_index"]), 3),
        "dense_burn": dense_burn, "dense_dt": dense_dt, "dense_rate_day": rate_per_day(dense_burn, dense_dt),
        "gap_burn": total_burn - dense_burn,
        "nonmonotonic": [iv for iv in ivs if iv["nonmonotonic"]],
        "days": days, "weeks": weeks, "gaps": gaps,
        "top_intervals": top_iv, "top_ledgers": top_ledgers, "top_days": top_days,
        "n_single_ledgers": len(singles), "max_single_burn": max_single, "max_single_ties": ties,
        "intervals": ivs,
    }


def pft(drops):
    return f"{drops / DROPS_PER_PFT:.6f}"


def report_md(a, doc, fresh):
    L = []
    w = L.append
    w("# burntrend: native-PFT fee burn and ledger cadence, Post Fiat testnet")
    w("")
    w(f"Generated offline by `burntrend/analyze_burntrend.py` from header points extracted at repo commit "
      f"`{doc['commit']}` (`extract_points.py`)" + (" plus one fresh point (`fresh_point.json`)." if fresh else "."))
    w("All amounts are exact integers in drops (1 PFT = 1,000,000 drops). Rates use only the stated inputs.")
    w("")
    w("## Summary")
    w("")
    w("| quantity | value | inputs |")
    w("|---|---:|---|")
    f, la = a["first"], a["last"]
    w(f"| points (distinct ledgers) | {a['n_points']} | {len(doc['files'])} committed files"
      + (" + 1 fresh" if fresh else "") + " |")
    w(f"| conflicts between sources | {len(doc['conflicts'])} | extract_points.py |")
    w(f"| span | {a['span_days']} d | {f['ledger_index']} @ {iso(f['close_time'])} -> "
      f"{la['ledger_index']} @ {iso(la['close_time'])} ({a['span_s']} s) |")
    w(f"| total burn | {a['total_burn']} drops ({pft(a['total_burn'])} PFT) | {f['total_coins']} - "
      f"{la['total_coins']} |")
    w(f"| average burn rate | {a['overall_rate_day']} drops/day | {a['total_burn']} * 86400 / {a['span_s']} |")
    w(f"| average ledger interval | {a['overall_mean_close_s']} s | {a['span_s']} s / {a['total_dl']} ledgers |")
    w(f"| dense coverage (intervals <= {DENSE_MAX_S} s) | {a['n_dense']} intervals, "
      f"{round(a['dense_dt'] / 86400, 2)} d, {a['dense_burn']} drops | rate {a['dense_rate_day']} drops/day |")
    w(f"| gap intervals (> {DENSE_MAX_S} s) | {a['n_gaps']}, {a['gap_burn']} drops | listed below |")
    w(f"| non-monotonic intervals (total_coins rose) | {len(a['nonmonotonic'])} | every interval checked |")
    w("")
    w("## Weekly (dense intervals only, bucketed by ISO week of interval start)")
    w("")
    w("| week | covered h | ledgers | burn drops | burn drops/day | mean ledger interval s |")
    w("|---|---:|---:|---:|---:|---:|")
    for r in a["weeks"]:
        w(f"| {r['key']} | {r['coverage_h']} | {r['dl']} | {r['burn']} | {r['rate_day']} | {r['mean_close_s']} |")
    w("")
    w("## Daily (dense intervals only, bucketed by UTC day of interval start)")
    w("")
    w("| day | covered h | ledgers | burn drops | burn drops/day | mean ledger interval s |")
    w("|---|---:|---:|---:|---:|---:|")
    for r in a["days"]:
        w(f"| {r['key']} | {r['coverage_h']} | {r['dl']} | {r['burn']} | {r['rate_day']} | {r['mean_close_s']} |")
    w("")
    w("## Gap intervals (between sampled windows; average rate only)")
    w("")
    w("| from ledger | to ledger | from | to | hours | ledgers | burn drops | drops/day | mean ledger interval s |")
    w("|---:|---:|---|---|---:|---:|---:|---:|---:|")
    for g in a["gaps"]:
        w(f"| {g['li_a']} | {g['li_b']} | {iso(g['t_a'])} | {iso(g['t_b'])} | {round(g['dt'] / 3600, 2)} | "
          f"{g['dl']} | {g['burn']} | {g['rate_day']} | {g['mean_close_s']} |")
    w("")
    w(f"## Top 5 intervals by burn rate (intervals of at least {TOP_MIN_S} s)")
    w("")
    w("| from ledger | to ledger | from | hours | burn drops | drops/day | total_coins from -> to |")
    w("|---:|---:|---|---:|---:|---:|---|")
    for iv in a["top_intervals"]:
        w(f"| {iv['li_a']} | {iv['li_b']} | {iso(iv['t_a'])} | {round(iv['dt'] / 3600, 2)} | {iv['burn']} | "
          f"{iv['rate_day']} | {iv['tc_a']} -> {iv['tc_b']} |")
    w("")
    w("## Top 5 single ledgers by burn (consecutive points, 1 ledger apart)")
    w("")
    w(f"{a['n_single_ledgers']} single-ledger intervals; {a['max_single_ties']} of them tie at the maximum "
      f"{a['max_single_burn']} drops, so this list shows the first 5 of the ties by ledger index.")
    w("")
    w("| ledger | close time | burn drops | total_coins before -> after |")
    w("|---:|---|---:|---|")
    for iv in a["top_ledgers"]:
        w(f"| {iv['li_b']} | {iso(iv['t_b'])} | {iv['burn']} | {iv['tc_a']} -> {iv['tc_b']} |")
    w("")
    w("## Top 5 days by burn rate (days with >= 6 h dense coverage)")
    w("")
    w("| day | covered h | burn drops | burn drops/day |")
    w("|---|---:|---:|---:|")
    for d in a["top_days"]:
        w(f"| {d['key']} | {d['coverage_h']} | {d['burn']} | {d['rate_day']} |")
    w("")
    w("## Non-monotonic intervals")
    w("")
    if a["nonmonotonic"]:
        for iv in a["nonmonotonic"]:
            w(f"- {iv['li_a']} -> {iv['li_b']}: total_coins {iv['tc_a']} -> {iv['tc_b']} (+{-iv['burn']})")
    else:
        w("None: total_coins never increased between any two consecutive points.")
    w("")
    w("## Sources")
    w("")
    w("| file | blob | points |")
    w("|---|---|---:|")
    for x in doc["files"]:
        w(f"| `{x['path']}` | `{x['blob'][:12]}` | {x['points']} |")
    if fresh:
        w(f"| fresh point (own node == public RPC, {fresh['fetched_utc']}) | ledger {fresh['ledger_index']} | 1 |")
    w("")
    return "\n".join(L)


def write_csv(path, ivs):
    cols = ["li_a", "li_b", "t_a", "t_b", "tc_a", "tc_b", "dl", "dt", "burn", "kind", "nonmonotonic",
            "rate_day", "mean_close_s"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        wr.writeheader()
        for iv in ivs:
            wr.writerow({c: iv[c] for c in cols})


def chart(path, points, a):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t0 = points[0]["total_coins"]
    xs = [datetime.fromtimestamp(p["close_time"] + RIPPLE_EPOCH, tz=timezone.utc) for p in points]
    ys = [(t0 - p["total_coins"]) / DROPS_PER_PFT for p in points]
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 7), sharex=True)
    ax1.plot(xs, ys, ".", markersize=2)
    ax1.set_ylabel("cumulative burn since first point (PFT)")
    ax1.set_title("Post Fiat testnet native-PFT fee burn (total_coins decline)")
    dx = [datetime.strptime(d["key"], "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc) for d in a["days"]]
    ax2.plot(dx, [d["rate_day"] for d in a["days"]], "o", markersize=4, label="day (dense intervals)")
    for g in a["gaps"]:
        ga = datetime.fromtimestamp(g["t_a"] + RIPPLE_EPOCH, tz=timezone.utc)
        gb = datetime.fromtimestamp(g["t_b"] + RIPPLE_EPOCH, tz=timezone.utc)
        ax2.plot([ga, gb], [g["rate_day"], g["rate_day"]], "-", color="grey", linewidth=1)
    ax2.plot([], [], "-", color="grey", label="gap interval average")
    ax2.set_ylabel("burn rate (drops/day)")
    ax2.legend(loc="upper left")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=110, metadata={"Software": None})
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--points", required=True)
    ap.add_argument("--fresh")
    ap.add_argument("--out", required=True)
    ap.add_argument("--charts", action="store_true")
    a_ = ap.parse_args()
    points, doc, fresh = load_points(a_.points, a_.fresh)
    a = analyse(points)
    os.makedirs(a_.out, exist_ok=True)
    print(f"INPUT points={a_.points} commit={doc['commit']} committed_points={len(doc['points'])} "
          f"conflicts={len(doc['conflicts'])} fresh={'none' if not fresh else fresh['ledger_index']}")
    f, la = a["first"], a["last"]
    print(f"SPAN first={f['ledger_index']}@{iso(f['close_time'])} tc={f['total_coins']} "
          f"last={la['ledger_index']}@{iso(la['close_time'])} tc={la['total_coins']} "
          f"span_s={a['span_s']} span_days={a['span_days']}")
    print(f"TOTAL burn={f['total_coins']}-{la['total_coins']}={a['total_burn']} "
          f"rate_day={a['total_burn']}*86400/{a['span_s']}={a['overall_rate_day']} "
          f"mean_close_s={a['span_s']}/{a['total_dl']}={a['overall_mean_close_s']}")
    print(f"DENSE n={a['n_dense']} burn={a['dense_burn']} dt={a['dense_dt']} "
          f"rate_day={a['dense_rate_day']} GAPS n={a['n_gaps']} burn={a['gap_burn']}")
    for r in a["weeks"]:
        print(f"WEEK {r['key']} ledgers={r['li_first']}..{r['li_last']} n={r['n']} burn={r['burn']} dt={r['dt']} "
              f"dl={r['dl']} rate_day={r['burn']}*86400/{r['dt']}={r['rate_day']} "
              f"mean_close_s={r['dt']}/{r['dl']}={r['mean_close_s']}")
    for r in a["days"]:
        print(f"DAY {r['key']} ledgers={r['li_first']}..{r['li_last']} n={r['n']} burn={r['burn']} dt={r['dt']} "
              f"dl={r['dl']} rate_day={r['burn']}*86400/{r['dt']}={r['rate_day']} "
              f"mean_close_s={r['dt']}/{r['dl']}={r['mean_close_s']}")
    for g in a["gaps"]:
        print(f"GAP {g['li_a']}->{g['li_b']} {iso(g['t_a'])}->{iso(g['t_b'])} burn={g['tc_a']}-{g['tc_b']}="
              f"{g['burn']} dt={g['dt']} dl={g['dl']} rate_day={g['rate_day']} mean_close_s={g['mean_close_s']}")
    for iv in a["top_intervals"]:
        print(f"TOP_INTERVAL {iv['li_a']}->{iv['li_b']} burn={iv['tc_a']}-{iv['tc_b']}={iv['burn']} "
              f"dt={iv['dt']} dl={iv['dl']} rate_day={iv['burn']}*86400/{iv['dt']}={iv['rate_day']}")
    print(f"TOP_LEDGER_TIES single_ledgers={a['n_single_ledgers']} max_burn={a['max_single_burn']} "
          f"ties={a['max_single_ties']}")
    for iv in a["top_ledgers"]:
        print(f"TOP_LEDGER {iv['li_b']} burn={iv['tc_a']}-{iv['tc_b']}={iv['burn']}")
    for d in a["top_days"]:
        print(f"TOP_DAY {d['key']} burn={d['burn']} dt={d['dt']} rate_day={d['rate_day']}")
    for iv in a["nonmonotonic"]:
        print(f"NONMONOTONIC {iv['li_a']}->{iv['li_b']} tc {iv['tc_a']}->{iv['tc_b']}")
    write_csv(os.path.join(a_.out, "intervals.csv"), a["intervals"])
    slim = {k: v for k, v in a.items() if k != "intervals"}
    with open(os.path.join(a_.out, "analysis.json"), "w", encoding="utf-8") as fh:
        json.dump(slim, fh, sort_keys=True, indent=1)
        fh.write("\n")
    with open(os.path.join(a_.out, "REPORT.md"), "w", encoding="utf-8") as fh:
        fh.write(report_md(a, doc, fresh))
    if a_.charts:
        chart(os.path.join(a_.out, "burn.png"), points, a)
        print("CHART burn.png")
    checks = [("points", a["n_points"] >= MIN_POINTS, f"{a['n_points']}>={MIN_POINTS}"),
              ("span", a["span_s"] >= MIN_SPAN_DAYS * 86400, f"{a['span_days']}d>={MIN_SPAN_DAYS}d"),
              ("monotonic", not a["nonmonotonic"], f"nonmonotonic={len(a['nonmonotonic'])}"),
              ("conflicts", not doc["conflicts"], f"conflicts={len(doc['conflicts'])}")]
    fails = 0
    for name, ok, detail in checks:
        print(f"CHECK {'ok' if ok else 'FAIL'} {name} {detail}")
        fails += not ok
    print(f"ANALYSIS fails={fails}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
