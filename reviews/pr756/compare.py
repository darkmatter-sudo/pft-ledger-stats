#!/usr/bin/env python3
"""Compare fee-sizing benchmark runs of postfiatl1v2 PR #756 with the committed baseline.

Usage: compare.py BASELINE.jsonl RUN.jsonl [RUN.jsonl ...] [--csv OUT.csv] [--tolerance F]

Python standard library only. For every run it checks the row schema and the nearest-rank
percentiles, compares the deterministic fields with the baseline exactly, and reports latency
ratios against the baseline, rank-order agreement (Spearman) of the p50 medians, the run-to-run
spread of each family's p50, and the absolute timings.

Latency is hardware dependent: a ratio outside [1/F, F] is reported as OUTSIDE, never as a
failure. A deterministic-field mismatch is reported as a DISCREPANCY line (a reproduction
finding), also not a failure. The exit code is 0 when every input is well formed and the
comparison ran, 1 when an input is malformed (bad JSON, schema, percentiles, family set),
2 on usage errors.
"""

import argparse
import csv
import json
import math
import statistics
import sys

KEYS = {
    "current_min_fee_atoms",
    "family",
    "p50_ms",
    "p95_ms",
    "payload_bytes",
    "samples",
    "sorted_ns",
    "state_delta_bytes",
    "warmup",
}
DETERMINISTIC = ("payload_bytes", "state_delta_bytes", "current_min_fee_atoms", "warmup", "samples")
REFERENCE = "transparent"  # the report divides every median by this family's median
EXPECTED_ROWS = 14


class InputError(Exception):
    pass


def rank_index(percent, n):
    """0-based index of the nearest-rank percentile, as in measure.rs: ceil(p*n/100) - 1."""
    return math.ceil(percent * n / 100) - 1


def load(path):
    """Read one JSONL file; return {family: row}. Raise InputError on any malformed row."""
    rows = {}
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    for no, line in enumerate(lines, 1):
        where = f"{path}:{no}"
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise InputError(f"{where}: not JSON ({exc.msg})") from None
        if not isinstance(row, dict) or set(row) != KEYS:
            raise InputError(f"{where}: keys {sorted(row) if isinstance(row, dict) else type(row).__name__}")
        ns = row["sorted_ns"]
        n = row["samples"]
        if not isinstance(n, int) or n < 1 or not isinstance(ns, list) or len(ns) != n:
            raise InputError(
                f"{where}: samples={n!r} but {len(ns) if isinstance(ns, list) else '?'} sorted_ns"
            )
        if any(not isinstance(v, int) or v <= 0 for v in ns) or ns != sorted(ns):
            raise InputError(f"{where}: sorted_ns not ascending positive integers")
        for pct, key in ((50, "p50_ms"), (95, "p95_ms")):
            want = ns[rank_index(pct, n)] / 1e6
            if row[key] != want:
                raise InputError(
                    f"{where}: {key}={row[key]} but sample {rank_index(pct, n) + 1}/{n} = {want}"
                )
        if row["family"] in rows:
            raise InputError(f"{where}: duplicate family {row['family']}")
        rows[row["family"]] = dict(row, line=no)
    if len(rows) != EXPECTED_ROWS:
        raise InputError(f"{path}: {len(rows)} rows, expected {EXPECTED_ROWS}")
    if REFERENCE not in rows:
        raise InputError(f"{path}: no {REFERENCE} row")
    return rows


def ranks(values):
    """Average ranks (1-based) of a list, ties share the mean rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return out


def spearman(a, b):
    """Spearman rank correlation = Pearson correlation of the average ranks."""
    ra, rb = ranks(a), ranks(b)
    ma, mb = statistics.fmean(ra), statistics.fmean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return num / den if den else float("nan")


def compare(baseline, runs, tolerance):
    """Return (lines, csv_rows, summary). baseline: {family: row}; runs: list of (name, {family: row})."""
    lines, table = [], []
    fams = sorted(baseline)
    for name, run in runs:
        if sorted(run) != fams:
            raise InputError(
                f"{name}: family set differs from baseline: "
                f"missing {sorted(set(fams) - set(run))} extra {sorted(set(run) - set(fams))}"
            )
    discrepancies = outside = 0
    for fam in fams:
        base = baseline[fam]
        rec = {"family": fam, "baseline_line": base["line"]}
        for key in DETERMINISTIC:
            rec[f"baseline_{key}"] = base[key]
        rec["baseline_p50_ms"] = base["p50_ms"]
        rec["baseline_p95_ms"] = base["p95_ms"]
        rec["baseline_rel_cost"] = round(base["p50_ms"] / baseline[REFERENCE]["p50_ms"], 4)
        p50s = []
        for name, run in runs:
            row = run[fam]
            bad = [f"{k} {base[k]}->{row[k]}" for k in DETERMINISTIC if row[k] != base[k]]
            if bad:
                discrepancies += 1
                lines.append(
                    f"DISCREPANCY {name} {fam} {'; '.join(bad)} "
                    f"(baseline L{base['line']}, run L{row['line']})"
                )
            r50 = row["p50_ms"] / base["p50_ms"]
            r95 = row["p95_ms"] / base["p95_ms"]
            within = 1 / tolerance <= r50 <= tolerance
            flag = "" if within else " OUTSIDE"
            outside += not within
            rec[f"{name}_line"] = row["line"]
            rec[f"{name}_deterministic"] = "match" if not bad else "DIFF:" + ";".join(bad)
            rec[f"{name}_p50_ms"] = row["p50_ms"]
            rec[f"{name}_p95_ms"] = row["p95_ms"]
            rec[f"{name}_p50_ratio"] = round(r50, 4)
            rec[f"{name}_p95_ratio"] = round(r95, 4)
            rec[f"{name}_p50_within_tolerance"] = "yes" if within else "OUTSIDE"
            rec[f"{name}_rel_cost"] = round(row["p50_ms"] / run[REFERENCE]["p50_ms"], 4)
            p50s.append(row["p50_ms"])
            lines.append(
                f"ROW {name} {fam} deterministic={'match' if not bad else 'DIFF'} "
                f"p50={row['p50_ms']:.6f} (base {base['p50_ms']:.6f}, x{r50:.3f}{flag}) "
                f"p95={row['p95_ms']:.6f} (base {base['p95_ms']:.6f}, x{r95:.3f}) "
                f"rel_cost={rec[f'{name}_rel_cost']:.2f} (base {rec['baseline_rel_cost']:.2f})"
            )
        med = statistics.median(p50s)
        rec["runs_p50_median_ms"] = med
        rec["runs_p50_spread_pct"] = round(100 * (max(p50s) - min(p50s)) / med, 2) if med else float("nan")
        lines.append(
            f"SPREAD {fam} p50 min={min(p50s):.6f} median={med:.6f} max={max(p50s):.6f} "
            f"spread={rec['runs_p50_spread_pct']:.2f}% of median over {len(p50s)} runs"
        )
        table.append(rec)
    rhos = []
    for name, run in runs:
        rho = spearman([baseline[f]["p50_ms"] for f in fams], [run[f]["p50_ms"] for f in fams])
        rhos.append(rho)
        base_order = sorted(fams, key=lambda f: baseline[f]["p50_ms"])
        run_order = sorted(fams, key=lambda f: run[f]["p50_ms"])
        moved = [f for f, g in zip(base_order, run_order, strict=True) if f != g]
        lines.append(
            f"RANK {name} spearman_p50={rho:.4f} identical_order={'yes' if not moved else 'no'} "
            f"positions_differing={len(moved)}{' ' + ','.join(moved) if moved else ''}"
        )
    summary = (
        f"COMPARE runs={len(runs)} families={len(fams)} deterministic_discrepancies={discrepancies} "
        f"p50_outside_tolerance={outside} tolerance=x{tolerance:g} "
        f"min_spearman={min(rhos):.4f}"
    )
    lines.append(summary)
    return lines, table, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("baseline")
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--csv")
    ap.add_argument(
        "--tolerance",
        type=float,
        default=2.0,
        help="p50 ratio band [1/F, F] reported as within tolerance (default 2.0)",
    )
    args = ap.parse_args(argv)
    if args.tolerance <= 1:
        ap.error("--tolerance must be > 1")
    try:
        baseline = load(args.baseline)
        runs = [(f"run{i}", load(p)) for i, p in enumerate(args.runs, 1)]
        lines, table, _ = compare(baseline, runs, args.tolerance)
    except (InputError, OSError) as exc:
        print(f"INPUT_ERROR {exc}")
        return 1
    for i, p in enumerate(args.runs, 1):
        print(f"INPUT run{i} = {p}")
    print("\n".join(lines))
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(table[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
