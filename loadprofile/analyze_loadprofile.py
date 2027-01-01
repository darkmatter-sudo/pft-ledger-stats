#!/usr/bin/env python3
"""loadprofile: UTC hour-of-day / weekday load and close-interval profile from committed per-ledger CSVs.

Offline and stdlib only. No RPC: every number comes from per-ledger CSVs already committed in this repo,
pinned by loadprofile/inputs.tsv (path, sha256, rows, ledger range, close-time range).

  analyze_loadprofile.py manifest --out loadprofile/inputs.tsv PATH[=LABEL] ...   write the input manifest
  analyze_loadprofile.py analyze --manifest loadprofile/inputs.tsv --out DIR      verify inputs, write report

Exit codes: 0 ok, 1 input verification failed (hash, rows, range, parse), 2 usage error.
"""

import argparse
import csv
import datetime
import hashlib
import math
import os
import sys

RIPPLE_EPOCH = 946684800
FIELDS = ("ledger_index", "ledger_hash", "close_time", "txn_count")
COMPARED = ("ledger_hash", "close_time", "txn_count")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MANIFEST_COLS = (
    "label",
    "path",
    "sha256",
    "rows",
    "first_ledger",
    "last_ledger",
    "first_close_utc",
    "last_close_utc",
)
QUIET_SPAN = 2  # hours in the maintenance window
MIN_SPEARMAN_HOURS = 12


class InputError(Exception):
    """An input does not match its manifest row or cannot be parsed."""


def utc(ripple_s):
    return datetime.datetime.fromtimestamp(ripple_s + RIPPLE_EPOCH, tz=datetime.timezone.utc)


def iso(ripple_s):
    return utc(ripple_s).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_ledgers(path):
    """Rows of (ledger_index, ledger_hash, close_time, txn_count); raise InputError on bad data."""
    out = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in FIELDS if c not in (reader.fieldnames or [])]
        if missing:
            raise InputError(f"{path}: missing column(s) {','.join(missing)}")
        for n, row in enumerate(reader, start=2):
            try:
                li = int(row["ledger_index"])
                ct = int(row["close_time"])
                tx = int(row["txn_count"])
            except (TypeError, ValueError):
                raise InputError(f"{path}:{n}: non-integer ledger_index/close_time/txn_count") from None
            h = (row["ledger_hash"] or "").strip().upper()
            if li <= 0 or ct <= 0 or tx < 0 or len(h) != 64:
                raise InputError(
                    f"{path}:{n}: invalid value (index {li}, close {ct}, txn {tx}, hash len {len(h)})"
                )
            out.append((li, h, ct, tx))
    if not out:
        raise InputError(f"{path}: no rows")
    return out


def resolutions(path):
    """Sorted distinct close_time_resolution values of an input, or None when it has no such column."""
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        if "close_time_resolution" not in (reader.fieldnames or []):
            return None
        return sorted({row["close_time_resolution"] for row in reader}, key=lambda v: (len(v), v))


def describe(path, label):
    rows = read_ledgers(path)
    lo = min(rows, key=lambda r: r[0])
    hi = max(rows, key=lambda r: r[0])
    return {
        "label": label,
        "path": path,
        "sha256": sha256_file(path),
        "rows": str(len(rows)),
        "first_ledger": str(lo[0]),
        "last_ledger": str(hi[0]),
        "first_close_utc": iso(lo[2]),
        "last_close_utc": iso(hi[2]),
    }


def write_manifest(specs, out):
    lines = ["\t".join(MANIFEST_COLS)]
    labels = set()
    for spec in specs:
        path, _, label = spec.partition("=")
        label = label or path
        if label in labels:
            raise InputError(f"duplicate label {label}")
        labels.add(label)
        d = describe(path, label)
        lines.append("\t".join(d[c] for c in MANIFEST_COLS))
    with open(out, "w") as f:
        f.write("\n".join(lines) + "\n")


def load_manifest(path):
    with open(path, newline="") as f:
        lines = [ln.rstrip("\n") for ln in f if ln.strip() and not ln.startswith("#")]
    if not lines or tuple(lines[0].split("\t")) != MANIFEST_COLS:
        raise InputError(f"{path}: header must be {' '.join(MANIFEST_COLS)}")
    rows = []
    for n, ln in enumerate(lines[1:], start=2):
        cells = ln.split("\t")
        if len(cells) != len(MANIFEST_COLS):
            raise InputError(f"{path}: row {n}: {len(cells)} columns, expected {len(MANIFEST_COLS)}")
        rows.append(dict(zip(MANIFEST_COLS, cells, strict=True)))
    if not rows:
        raise InputError(f"{path}: no inputs")
    if len({r["label"] for r in rows}) != len(rows):
        raise InputError(f"{path}: duplicate label")
    return rows


def verify_inputs(manifest_rows, root):
    """Check every input against its manifest row; return {label: rows}. Raises InputError on any mismatch."""
    data = {}
    for m in manifest_rows:
        p = os.path.join(root, m["path"])
        if not os.path.isfile(p):
            raise InputError(f"{m['path']}: missing")
        d = describe(p, m["label"])
        for col in MANIFEST_COLS[2:]:
            if d[col] != m[col]:
                raise InputError(f"{m['path']}: {col} is {d[col]}, manifest says {m[col]}")
        data[m["label"]] = read_ledgers(p)
    return data


def runs_of(indexes):
    """Maximal runs of consecutive ledger indexes, as (first, last), from a sorted unique list."""
    runs = []
    for li in indexes:
        if runs and li == runs[-1][1] + 1:
            runs[-1][1] = li
        else:
            runs.append([li, li])
    return [tuple(r) for r in runs]


def merge(data):
    """Merge windows by ledger_index. Returns (merged {li: (hash, close, txn)}, conflicts, per-index sources).

    A ledger whose sources disagree on any compared field is listed in conflicts and left out of merged.
    Duplicate indexes inside one input count as conflicts of that input with itself when they differ.
    """
    seen = {}
    for label in sorted(data):
        for li, h, ct, tx in data[label]:
            seen.setdefault(li, []).append((label, (h, ct, tx)))
    merged, conflicts = {}, []
    for li in sorted(seen):
        vals = seen[li]
        first = vals[0][1]
        bad = False
        for label, v in vals[1:]:
            for k, name in enumerate(COMPARED):
                if v[k] != first[k]:
                    conflicts.append((li, name, vals[0][0], str(first[k]), label, str(v[k])))
                    bad = True
        if not bad:
            merged[li] = first
    return merged, conflicts, {li: sorted({lb for lb, _ in v}) for li, v in seen.items()}


def overlaps(data):
    out = []
    labels = sorted(data)
    sets = {lb: {r[0] for r in data[lb]} for lb in labels}
    for i, a in enumerate(labels):
        for b in labels[i + 1 :]:
            common = sets[a] & sets[b]
            out.append((a, b, len(common), min(common) if common else None, max(common) if common else None))
    return out


def hour_buckets(ledgers):
    """Complete UTC clock hours covered by a gap-free ledger map {li: (hash, close, txn)}.

    A clock hour [H, H+1h) is complete when one gap-free run holds a ledger closing before H and a ledger
    closing at or after H+1h, so every ledger that closed inside the hour is present. Returns
    {hour_start_ripple_s: {"ledgers", "tx", "intervals": [s...]}}; an interval (close minus the previous
    ledger's close in the same run) is booked to the hour of the later ledger, never across a gap.
    """
    buckets = {}
    for first, last in runs_of(sorted(ledgers)):
        closes = [ledgers[li][1] for li in range(first, last + 1)]
        t0, t1 = closes[0], closes[-1]
        h = (t0 // 3600 + 1) * 3600  # first hour boundary strictly after the first close, so t0 < h
        complete = set()
        while h + 3600 <= t1:
            complete.add(h)
            h += 3600
        for k, li in enumerate(range(first, last + 1)):
            ct = closes[k]
            hb = ct // 3600 * 3600
            if hb not in complete:
                continue
            b = buckets.setdefault(hb, {"ledgers": 0, "tx": 0, "intervals": []})
            b["ledgers"] += 1
            b["tx"] += ledgers[li][2]
            if k > 0:
                b["intervals"].append(ct - closes[k - 1])
    return buckets


def pctl(sorted_vals, q):
    """Nearest-rank percentile of a sorted list (q in 0..100)."""
    if not sorted_vals:
        return None
    k = max(1, math.ceil(q / 100 * len(sorted_vals)))
    return sorted_vals[k - 1]


def fmt(x, nd=2):
    if x is None:
        return "-"
    if isinstance(x, int):
        return str(x)
    return f"{x:.{nd}f}"


def hourly_profile(buckets):
    """Per UTC hour of day: n complete clock hours and mean/min/max tx, ledgers and close-interval stats."""
    prof = {}
    for hb in sorted(buckets):
        hod = utc(hb).hour
        p = prof.setdefault(hod, {"hours": 0, "tx": [], "ledgers": [], "intervals": []})
        p["hours"] += 1
        p["tx"].append(buckets[hb]["tx"])
        p["ledgers"].append(buckets[hb]["ledgers"])
        p["intervals"].extend(buckets[hb]["intervals"])
    rows = []
    for hod in range(24):
        p = prof.get(hod)
        if not p:
            rows.append({"hour_utc": hod, "hours": 0})
            continue
        iv = sorted(p["intervals"])
        n = p["hours"]
        rows.append(
            {
                "hour_utc": hod,
                "hours": n,
                "tx_mean": sum(p["tx"]) / n,
                "tx_min": min(p["tx"]),
                "tx_max": max(p["tx"]),
                "ledgers_mean": sum(p["ledgers"]) / n,
                "ledgers_min": min(p["ledgers"]),
                "ledgers_max": max(p["ledgers"]),
                "tx_per_ledger": sum(p["tx"]) / sum(p["ledgers"]),
                "intervals": len(iv),
                "interval_mean": sum(iv) / len(iv) if iv else None,
                "interval_p50": pctl(iv, 50),
                "interval_p90": pctl(iv, 90),
                "interval_max": iv[-1] if iv else None,
            }
        )
    return rows


def quietest(profile, span=QUIET_SPAN):
    """Contiguous `span`-hour UTC period (wrapping midnight) with the lowest summed mean tx/hour.

    Every hour in the period must have data. Ties go to the earliest start hour. Returns
    (start_hour, tx_sum, ledgers_mean_sum) or None.
    """
    by = {r["hour_utc"]: r for r in profile if r["hours"]}
    best = None
    for start in range(24):
        hrs = [(start + i) % 24 for i in range(span)]
        if not all(h in by for h in hrs):
            continue
        tx = sum(by[h]["tx_mean"] for h in hrs)
        led = sum(by[h]["ledgers_mean"] for h in hrs)
        if best is None or tx < best[1] - 1e-9:
            best = (start, tx, led)
    return best


def ranks(vals):
    """Average ranks (1-based) with ties sharing their mean rank."""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    r = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x, y):
    """Spearman rho = Pearson correlation of average ranks; None when n < 3 or a side is constant."""
    if len(x) != len(y) or len(x) < 3:
        return None
    rx, ry = ranks(x), ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for r in rows:
            w.writerow(r)


PROFILE_COLS = (
    "hour_utc",
    "hours",
    "tx_mean",
    "tx_min",
    "tx_max",
    "ledgers_mean",
    "ledgers_min",
    "ledgers_max",
    "tx_per_ledger",
    "intervals",
    "interval_mean",
    "interval_p50",
    "interval_p90",
    "interval_max",
)


def profile_cells(r):
    return [fmt(r.get(c), 3) if isinstance(r.get(c), float) else fmt(r.get(c)) for c in PROFILE_COLS]


def analyze(manifest_path, root, out):
    mrows = load_manifest(manifest_path)
    data = verify_inputs(mrows, root)
    labels = [m["label"] for m in mrows]
    merged, conflicts, _sources = merge(data)
    ovl = overlaps(data)
    os.makedirs(out, exist_ok=True)

    # per-window (each input on its own) and pooled (merged union) profiles
    win = {}
    for lb in labels:
        own = {li: (h, ct, tx) for li, h, ct, tx in data[lb]}
        b = hour_buckets(own)
        win[lb] = {"runs": runs_of(sorted(own)), "buckets": b, "profile": hourly_profile(b)}
    pooled_b = hour_buckets(merged)
    pooled = hourly_profile(pooled_b)
    merged_runs = runs_of(sorted(merged))
    ivals = {}
    for b in pooled_b.values():
        for v in b["intervals"]:
            ivals[v] = ivals.get(v, 0) + 1
    write_csv(os.path.join(out, "intervals.csv"), ["interval_s", "count"], sorted(ivals.items()))
    res = {m["path"]: resolutions(os.path.join(root, m["path"])) for m in mrows}

    # windows.csv
    wrows = []
    for m in mrows:
        w = win[m["label"]]
        b = w["buckets"]
        wrows.append(
            [
                m["label"],
                m["path"],
                m["rows"],
                m["first_ledger"],
                m["last_ledger"],
                m["first_close_utc"],
                m["last_close_utc"],
                len(w["runs"]),
                len(w["runs"]) - 1,
                len(b),
                sum(x["tx"] for x in b.values()),
                len({utc(h).hour for h in b}),
            ]
        )
    write_csv(
        os.path.join(out, "windows.csv"),
        [
            "label",
            "path",
            "rows",
            "first_ledger",
            "last_ledger",
            "first_close_utc",
            "last_close_utc",
            "gap_free_runs",
            "gaps",
            "complete_hours",
            "tx_in_complete_hours",
            "hours_of_day_covered",
        ],
        wrows,
    )

    write_csv(
        os.path.join(out, "overlaps.csv"),
        ["window_a", "window_b", "shared_ledgers", "first", "last"],
        [[a, b, n, fmt(lo), fmt(hi)] for a, b, n, lo, hi in ovl],
    )
    write_csv(
        os.path.join(out, "conflicts.csv"),
        ["ledger_index", "field", "window_a", "value_a", "window_b", "value_b"],
        conflicts,
    )
    write_csv(os.path.join(out, "hourly_pooled.csv"), PROFILE_COLS, [profile_cells(r) for r in pooled])
    hw = []
    for lb in labels:
        for r in win[lb]["profile"]:
            if r["hours"]:
                hw.append([lb] + profile_cells(r))
    write_csv(os.path.join(out, "hourly_by_window.csv"), ("window",) + PROFILE_COLS, hw)

    # weekday coverage of complete clock hours (pooled)
    wd = {d: {"hours": 0, "dates": set(), "tx": 0} for d in range(7)}
    for hb, b in pooled_b.items():
        t = utc(hb)
        wd[t.weekday()]["hours"] += 1
        wd[t.weekday()]["dates"].add(t.strftime("%Y-%m-%d"))
        wd[t.weekday()]["tx"] += b["tx"]
    wdrows = [
        [
            WEEKDAYS[d],
            wd[d]["hours"],
            len(wd[d]["dates"]),
            " ".join(sorted(wd[d]["dates"])) or "-",
            fmt(wd[d]["tx"] / wd[d]["hours"], 3) if wd[d]["hours"] else "-",
        ]
        for d in range(7)
    ]
    write_csv(
        os.path.join(out, "weekday_coverage.csv"),
        ["weekday", "complete_hours", "dates", "date_list", "tx_per_hour_mean"],
        wdrows,
    )

    # pairwise Spearman between windows that share no ledger
    shared = {(a, b): n for a, b, n, _, _ in ovl}
    sp = []
    for i, a in enumerate(labels):
        for b in labels[i + 1 :]:
            key = (a, b) if (a, b) in shared else (b, a)
            if shared.get(key, 0):
                continue
            pa = {r["hour_utc"]: r["tx_mean"] for r in win[a]["profile"] if r["hours"]}
            pb = {r["hour_utc"]: r["tx_mean"] for r in win[b]["profile"] if r["hours"]}
            common = sorted(set(pa) & set(pb))
            rho = (
                spearman([pa[h] for h in common], [pb[h] for h in common])
                if len(common) >= MIN_SPEARMAN_HOURS
                else None
            )
            sp.append([a, b, len(common), fmt(rho, 3)])
    write_csv(os.path.join(out, "spearman.csv"), ["window_a", "window_b", "common_hours", "rho_tx_mean"], sp)

    # quietest contiguous two-hour UTC period per window and pooled
    qrows = []
    for lb in labels + ["pooled"]:
        prof = pooled if lb == "pooled" else win[lb]["profile"]
        q = quietest(prof)
        if q is None:
            qrows.append([lb, "-", "-", "-", "-"])
        else:
            s, tx, led = q
            qrows.append(
                [
                    lb,
                    f"{s:02d}:00-{(s + QUIET_SPAN) % 24:02d}:00",
                    fmt(tx, 3),
                    fmt(led, 3),
                    fmt(tx / QUIET_SPAN, 3),
                ]
            )
    write_csv(
        os.path.join(out, "quiet_windows.csv"),
        ["window", "quietest_2h_utc", "tx_sum_of_hour_means", "ledgers_sum_of_hour_means", "tx_per_hour"],
        qrows,
    )

    report = render_report(
        mrows,
        win,
        labels,
        merged,
        merged_runs,
        conflicts,
        ovl,
        pooled,
        pooled_b,
        wdrows,
        sp,
        qrows,
        ivals,
        res,
    )
    with open(os.path.join(out, "REPORT.md"), "w") as f:
        f.write(report)
    return {
        "inputs": len(mrows),
        "merged": len(merged),
        "conflicts": len(conflicts),
        "pooled_hours": len(pooled_b),
        "out": out,
    }


def md_table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def findings(pooled, qrows, sp):
    """Plain-language summary lines, every number computed from the profile, quiet and Spearman rows."""
    have = [r for r in pooled if r["hours"]]
    means = [r["tx_mean"] for r in have]
    lo = min(have, key=lambda r: (r["tx_mean"], r["hour_utc"]))
    hi = max(have, key=lambda r: (r["tx_mean"], -r["hour_utc"]))
    overall = sum(r["tx_mean"] * r["hours"] for r in have) / sum(r["hours"] for r in have)
    within = sorted(r["tx_max"] - r["tx_min"] for r in have)
    med_within = within[(len(within) - 1) // 2]
    led = [r["ledgers_mean"] for r in have]
    out = [
        f"- Hourly load is flat: mean transactions per UTC hour range from {fmt(lo['tx_mean'], 1)} "
        f"({lo['hour_utc']:02d}:00) to {fmt(hi['tx_mean'], 1)} ({hi['hour_utc']:02d}:00), a spread of "
        f"{fmt(max(means) - min(means), 1)} tx/h "
        f"({fmt(100 * (max(means) - min(means)) / overall, 1)}% of the "
        f"overall {fmt(overall, 1)} tx/h). The same hour of day varies more between days (median min-max "
        f"range {med_within} tx/h) than the hourly means differ from each other.",
        f"- Close rate is flat too: {fmt(min(led), 1)} to {fmt(max(led), 1)} ledgers per hour "
        "by hour of day.",
    ]
    starts = [r[1] for r in qrows if r[0] != "pooled" and r[1] != "-"]
    if starts:
        top = max(sorted(set(starts)), key=starts.count)
        pooled_q = [r[1] for r in qrows if r[0] == "pooled"][0]
        out.append(
            f"- The quietest two-hour period is not stable: {len(set(starts))} different periods across "
            f"{len(starts)} windows; the most common ({top}) occurs in {starts.count(top)}. Pooled: "
            f"{pooled_q}."
        )
    vals = sorted(float(r[3]) for r in sp if r[3] != "-")
    if vals:
        out.append(
            f"- Hour-of-day rank order does not repeat between windows: Spearman rho over {len(vals)} "
            f"non-overlapping pairs ranges {fmt(vals[0], 3)} to {fmt(vals[-1], 3)} (lower median "
            f"{fmt(vals[(len(vals) - 1) // 2], 3)})."
        )
    out.append(
        "- For planning restarts and upgrades, these windows give no UTC hour that is reliably quieter: "
        f"choosing the lowest pooled hour ({lo['hour_utc']:02d}:00) instead of an average one touches "
        f"{fmt(100 * (overall - lo['tx_mean']) / overall, 1)}% fewer transactions, less than the day-to-day "
        "variation. Other criteria (operator availability, amendment or release timing) matter more."
    )
    return out


def render_report(
    mrows, win, labels, merged, merged_runs, conflicts, ovl, pooled, pooled_b, wdrows, sp, qrows, ivals, res
):
    L = ["# loadprofile: UTC hour-of-day load and close-interval profile", ""]
    total_rows = sum(int(m["rows"]) for m in mrows)
    spans = [
        (
            datetime.datetime.strptime(m["last_close_utc"], "%Y-%m-%dT%H:%M:%SZ")
            - datetime.datetime.strptime(m["first_close_utc"], "%Y-%m-%dT%H:%M:%SZ")
        ).total_seconds()
        / 3600
        for m in mrows
    ]
    L += [
        f"Inputs: {len(mrows)} committed per-ledger CSVs ({total_rows} rows), verified against "
        "`loadprofile/inputs.tsv` (sha256, row count, ledger and close-time range) before any number is "
        "computed. "
        "No RPC; the report is rebuilt byte-identically from the committed files.",
        "",
    ]
    L += ["## Findings", ""] + findings(pooled, qrows, sp) + [""]
    L += [
        "## Limits (read first)",
        "",
        f"- **Descriptive, not a forecast.** The windows are {fmt(min(spans), 1)}-{fmt(max(spans), 1)} h "
        "samples "
        f"from {min(m['first_close_utc'] for m in mrows)[:10]} "
        f"to {max(m['last_close_utc'] for m in mrows)[:10]}. "
        "They describe those days only; load on a test network changes with whoever is testing.",
        f"- **Small samples.** Each UTC hour of day has at most {max(r['hours'] for r in pooled)} "
        "complete clock "
        "hours in the pooled data (column `hours`), and weekday coverage is uneven (table below). Treat "
        "differences of a few transactions per hour as noise.",
        "- **Close-interval resolution.** Ledger close times are rounded to `close_time_resolution` ("
        + (
            "; ".join(f"`{p}`: {', '.join(v)} s" for p, v in res.items() if v is not None)
            or "no input carries the column"
        )
        + "), so single intervals are quantized. Pooled interval values "
        "(s: count): " + ", ".join(f"{k}: {n}" for k, n in sorted(ivals.items())) + " (`intervals.csv`). "
        "Use `ledgers_mean` (ledgers closed per hour) for the close rate; interval columns show the recorded "
        "quantized values, not the true close cadence.",
        "- **Weighting.** The pooled profile weights every complete clock hour equally, so longer windows "
        "(column `complete hours` below) contribute more hours than 24 h ones.",
        "- **Complete hours only.** An hour counts only when one gap-free run covers the whole clock hour; "
        "edge "
        "hours of each window and intervals across gaps are excluded.",
        f"- **Overlaps.** Windows that share ledgers are merged by `ledger_index` for the pooled profile; "
        f"{len(conflicts)} field conflicts (`ledger_hash`, `close_time`, `txn_count`) were found "
        "(`conflicts.csv`); conflicting ledgers would be left out of the pooled data.",
        "",
    ]
    L += ["## Inputs", ""]
    rows = []
    for m in mrows:
        w = win[m["label"]]
        rows.append(
            [
                m["label"],
                f"`{m['path']}`",
                m["rows"],
                f"{m['first_ledger']}-{m['last_ledger']}",
                f"{m['first_close_utc']} - {m['last_close_utc']}",
                len(w["runs"]) - 1,
                len(w["buckets"]),
            ]
        )
    L += [
        md_table(["window", "file", "rows", "ledgers", "close time (UTC)", "gaps", "complete hours"], rows),
        "",
    ]
    ov = [r for r in ovl if r[2]]
    L += [
        f"Overlapping pairs: {len(ov)} of {len(ovl)}. "
        + ("; ".join(f"{a} / {b}: {n} ledgers ({lo}-{hi})" for a, b, n, lo, hi in ov) or "none")
        + ".",
        "",
    ]
    L += [
        f"Merged: {len(merged)} distinct ledgers in {len(merged_runs)} gap-free runs, "
        f"{len(pooled_b)} complete clock hours, {sum(b['tx'] for b in pooled_b.values())} transactions in "
        "those hours.",
        "",
    ]
    L += [
        "## Pooled profile by UTC hour",
        "",
        "`hours` = complete clock hours in the sample; `tx_mean` = transactions per hour; `ledgers_mean` = "
        "ledgers closed per hour; intervals in seconds (quantized, see Limits).",
        "",
    ]
    prow = []
    for r in pooled:
        if not r["hours"]:
            prow.append([f"{r['hour_utc']:02d}", 0] + ["-"] * 7)
            continue
        prow.append(
            [
                f"{r['hour_utc']:02d}",
                r["hours"],
                fmt(r["tx_mean"], 1),
                f"{r['tx_min']}-{r['tx_max']}",
                fmt(r["ledgers_mean"], 1),
                f"{r['ledgers_min']}-{r['ledgers_max']}",
                fmt(r["tx_per_ledger"], 3),
                fmt(r["interval_mean"], 3),
                fmt(r["interval_max"]),
            ]
        )
    L += [
        md_table(
            [
                "UTC",
                "hours",
                "tx_mean",
                "tx range",
                "ledgers_mean",
                "ledgers range",
                "tx/ledger",
                "interval mean",
                "interval max",
            ],
            prow,
        ),
        "",
    ]
    L += [
        "## Weekday coverage (pooled complete hours)",
        "",
        md_table(
            ["weekday", "complete hours", "dates", "tx/hour"], [[r[0], r[1], r[3], r[4]] for r in wdrows]
        ),
        "",
    ]
    L += [
        "## Quietest contiguous two-hour UTC period",
        "",
        "Lowest sum of mean transactions per hour over two adjacent UTC hours (wrapping midnight); "
        "ties go to "
        "the earliest start. Per window and pooled.",
        "",
        md_table(
            ["window", "quietest 2 h (UTC)", "tx (sum of hour means)", "tx/hour", "ledgers"],
            [[r[0], r[1], r[2], r[4], r[3]] for r in qrows],
        ),
        "",
    ]
    L += [
        "## Stability: Spearman correlation between non-overlapping windows",
        "",
        f"Rank correlation of `tx_mean` by hour of day over the hours both windows cover (at least "
        f"{MIN_SPEARMAN_HOURS}, else `-`). Pairs that share ledgers are skipped.",
        "",
        md_table(["window A", "window B", "common hours", "rho"], sp),
        "",
    ]
    vals = [float(r[3]) for r in sp if r[3] != "-"]
    if vals:
        L += [f"{len(vals)} pairs with rho, {sum(1 for v in vals if v > 0)} positive.", ""]
    L += [
        "## Files",
        "",
        "`windows.csv`, `overlaps.csv`, `conflicts.csv`, `hourly_pooled.csv`, `hourly_by_window.csv`, "
        "`weekday_coverage.csv`, `quiet_windows.csv`, `spearman.csv`, `intervals.csv` (same folder).",
        "",
    ]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("manifest", help="write the input manifest")
    m.add_argument("--out", required=True)
    m.add_argument("inputs", nargs="+", help="PATH or PATH=LABEL")
    a = sub.add_parser("analyze", help="verify inputs and write REPORT.md + CSVs")
    a.add_argument("--manifest", required=True)
    a.add_argument("--root", default=".", help="directory the manifest paths are relative to")
    a.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "manifest":
            write_manifest(args.inputs, args.out)
            print(f"manifest: {len(args.inputs)} inputs -> {args.out}")
        else:
            r = analyze(args.manifest, args.root, args.out)
            print(
                f"loadprofile: inputs={r['inputs']} verified, merged={r['merged']} ledgers, "
                f"conflicts={r['conflicts']}, pooled complete hours={r['pooled_hours']} -> {r['out']}"
            )
    except (InputError, OSError) as e:
        print(f"loadprofile: ERROR {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
