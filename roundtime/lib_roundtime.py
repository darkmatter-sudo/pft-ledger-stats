"""Pure analysis functions for roundtime records (Python 3 stdlib only, no I/O except load()).

Terms
  interval   two ledgers li-1, li that the same collector session AND connection both saw:
             dm  = monotonic arrival gap (s), the measured round time
             dct = close_time gap (s), rounded by the network to close_time_resolution
  run        a maximal stretch of consecutive ledgers inside one session + connection
  slow round an interval with dm >= SLOW_FACTOR x that host's median dm
"""

import gzip
import json
import math

SLOW_FACTOR = 1.5
SLOW_ABS_S = (4.0, 6.0, 10.0)
SPAN_SLACK_S = 2.0  # mean-span tolerance per run = close_time_resolution + SPAN_SLACK_S
PCTS = (50, 90, 95, 99)
TOP_SLOW = 10


def load(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def percentile(values, p):
    """Nearest-rank percentile (p integer 1..100) of a non-empty list; deterministic."""
    if not values:
        return None
    v = sorted(values)
    k = max(1, (p * len(v) + 99) // 100)
    return v[k - 1]


def mean(values):
    return sum(values) / len(values) if values else None


def pearson(xs, ys):
    """Pearson r, or None when fewer than 3 pairs or a series is constant."""
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def dist(values):
    if not values:
        return {"n": 0}
    d = {"n": len(values), "min": min(values), "mean": mean(values), "max": max(values)}
    for p in PCTS:
        d[f"p{p}"] = percentile(values, p)
    return d


def host_view(events):
    """Per-host facts from one record: ledgers, intervals, runs, lc samples, gaps, sessions."""
    host, ledgers, lc, gaps, res = None, {}, {}, [], {}
    counts = {"session": 0, "conn": 0, "disc": 0, "stop": 0, "lc": 0, "lc_assoc": 0, "skip": 0, "dup": 0}
    for e in events:
        ev = e["ev"]
        if ev == "session":
            counts["session"] += 1
            host = host or e["host"]
        elif ev == "conn":
            counts["conn"] += 1
            res[(e["s"], e["c"])] = e["res"]
        elif ev == "ledger":
            if e["li"] in ledgers:
                counts["dup"] += 1
                continue
            ledgers[e["li"]] = e
        elif ev == "lc":
            counts["lc"] += 1
            if e["assoc"] and e["lcl"] == e["after"]:
                counts["lc_assoc"] += 1
                lc.setdefault(e["after"], e)
        elif ev == "skip":
            counts["skip"] += e["n"]
        elif ev == "gap":
            gaps.append(e)
        elif ev in ("disc", "stop"):
            counts[ev] += 1
    order = sorted(ledgers)
    intervals, runs, cur = [], [], []
    for li in order:
        e = ledgers[li]
        p = ledgers.get(li - 1)
        if p is not None and (p["s"], p["c"]) == (e["s"], e["c"]):
            intervals.append({"li": li, "dm": e["m"] - p["m"], "dct": e["ct"] - p["ct"], "txn": e["txn"]})
            cur.append(li)
        else:
            if len(cur) > 1:
                runs.append(cur)
            cur = [li]
    if len(cur) > 1:
        runs.append(cur)
    missing = (order[-1] - order[0] + 1 - len(order)) if order else 0
    return {
        "host": host,
        "ledgers": ledgers,
        "order": order,
        "intervals": intervals,
        "runs": runs,
        "lc": lc,
        "gaps": gaps,
        "res": res,
        "counts": counts,
        "missing": missing,
    }


def span_checks(hv):
    """Mean-span check per run: |span(m) - span(ct)| <= res + SPAN_SLACK_S."""
    out = []
    for run in hv["runs"]:
        a, b = hv["ledgers"][run[0]], hv["ledgers"][run[-1]]
        res = hv["res"].get((a["s"], a["c"]), 10)
        n = len(run) - 1
        span_m, span_ct = b["m"] - a["m"], b["ct"] - a["ct"]
        tol = res + SPAN_SLACK_S
        out.append(
            {
                "from": run[0],
                "to": run[-1],
                "intervals": n,
                "mean_dm": span_m / n,
                "mean_dct": span_ct / n,
                "diff_s": span_m - span_ct,
                "tol_s": tol,
                "ok": abs(span_m - span_ct) <= tol,
            }
        )
    return out


def slow_rounds(hv):
    """Threshold, slow intervals (with lc sample when associated) and absolute-threshold counts."""
    dms = [i["dm"] for i in hv["intervals"]]
    if not dms:
        return {"threshold_s": None, "slow": [], "abs": {}}
    thr = SLOW_FACTOR * percentile(dms, 50)
    slow = [i for i in hv["intervals"] if i["dm"] >= thr]
    absn = {f"{t:g}": sum(1 for d in dms if d >= t) for t in SLOW_ABS_S}
    return {"threshold_s": thr, "slow": slow, "abs": absn}


def correlations(hv, slow_set):
    """Pearson r of round time vs converge_time / txn count, converge_time vs proposers, plus the
    mean converge_time and txn count of slow vs other rounds (associated samples only)."""
    pairs = [(i, hv["lc"][i["li"]]) for i in hv["intervals"] if i["li"] in hv["lc"]]
    pairs = [(i, s) for i, s in pairs if s["conv"] is not None and s["prop"] is not None]
    dm = [i["dm"] for i, _ in pairs]
    conv = [s["conv"] for _, s in pairs]
    prop = [s["prop"] for _, s in pairs]
    txn = [i["txn"] for i, _ in pairs]
    slow = [(i, s) for i, s in pairs if i["li"] in slow_set]
    rest = [(i, s) for i, s in pairs if i["li"] not in slow_set]
    return {
        "n": len(pairs),
        "r_dm_conv": pearson(dm, conv),
        "r_dm_txn": pearson(dm, txn),
        "r_conv_prop": pearson(conv, prop),
        "slow_n": len(slow),
        "slow_mean_conv": mean([s["conv"] for _, s in slow]),
        "rest_mean_conv": mean([s["conv"] for _, s in rest]),
        "slow_mean_txn": mean([i["txn"] for i, _ in slow]),
        "rest_mean_txn": mean([i["txn"] for i, _ in rest]),
        "conv": dist(conv),
        "prop": dist(prop),
    }


def quorum_values(hv):
    """{quorum value: number of associated samples}, sorted by value."""
    q = {}
    for s in hv["lc"].values():
        q[s["q"]] = q.get(s["q"], 0) + 1
    return dict(sorted(q.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)))


def cross(a, b):
    """Cross-host facts: both/only-one counts (overall and inside the overlap), arrival delta
    t_b - t_a (UTC clocks) and hash disagreements."""
    la, lb = a["ledgers"], b["ledgers"]
    both = sorted(set(la) & set(lb))
    only_a = sorted(set(la) - set(lb))
    only_b = sorted(set(lb) - set(la))
    if a["order"] and b["order"]:
        lo, hi = max(a["order"][0], b["order"][0]), min(a["order"][-1], b["order"][-1])
    else:
        lo, hi = None, None
    inside = (lambda xs: [x for x in xs if lo <= x <= hi]) if lo is not None else (lambda xs: [])
    deltas = [lb[li]["t"] - la[li]["t"] for li in both]
    mism = [li for li in both if la[li]["lh"].upper() != lb[li]["lh"].upper()]
    return {
        "both": len(both),
        "only_a": len(only_a),
        "only_b": len(only_b),
        "overlap": [lo, hi],
        "overlap_ledgers": (hi - lo + 1) if lo is not None and hi >= lo else 0,
        "only_a_in_overlap": inside(only_a),
        "only_b_in_overlap": inside(only_b),
        "neither_in_overlap": (
            [x for x in range(lo, hi + 1) if x not in la and x not in lb] if lo is not None else []
        ),
        "delta": dist(deltas),
        "abs_delta": dist([abs(d) for d in deltas]),
        "mismatch": mism,
    }
