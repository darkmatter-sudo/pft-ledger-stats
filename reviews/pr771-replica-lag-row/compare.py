"""Compare harness.py output of the base and head trees (postfiatl1v2 PR #771 review).

Usage: python3 -I compare.py <scratch> <baseline-20261215.jsonl>
  reads <scratch>/{base,head}.{matrix,edges}.jsonl
Prints CASE / EDGE / TOTAL lines and CHECK ok|FAIL lines; exit 1 if any CHECK fails.
"""

import json
import sys

LAG = "replica_lag_blocks"
fails = 0


def check(what, ok):
    global fails
    print(f"CHECK {'ok  ' if ok else 'FAIL'} {what}")
    fails += 0 if ok else 1


def strict_loads(line):
    def reject(token):
        raise ValueError(f"non-standard JSON constant {token}")

    return json.loads(line, parse_constant=reject)


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def others(rec):
    return [r for r in rec["rows"] or [] if r["benchmark_id"] != "replica-lag"]


def matrix(scratch):
    base, head = (load(f"{scratch}/{t}.matrix.jsonl") for t in ("base", "head"))
    check(
        "both revisions ran 120 cases in the same order",
        len(base) == len(head) == 120
        and all(
            (b["replicas"], b["validators"], b["max_replica_lag"])
            == (h["replicas"], h["validators"], h["max_replica_lag"])
            for b, h in zip(base, head, strict=False)
        ),
    )
    totals = {"unchanged": 0, "no-row-to-row": 0, "other": 0}
    unchanged_with_sample = 0
    for b, h in zip(base, head, strict=True):
        before, after = b["replica_lag"], h["replica_lag"]
        if b["exception"] or h["exception"]:
            kind = "other"
        elif before == after and before is not None:
            kind = "unchanged"
            unchanged_with_sample += before["summary"]["sample_count"] >= 1
        elif before is None and after is not None:
            m = after["metrics"]
            expected = {LAG: None, "replica_count": len(h["replicas"]), "replica_ready": False, "samples": []}
            ok = (
                after["summary"] == {"sample_count": 0}
                and all(m[k] == v for k, v in expected.items())
                and (
                    m.get("targets") == {f"{LAG}_max": 5}
                    and "meets_target" in m
                    and m["meets_target"] is None
                    if h["max_replica_lag"] is not None
                    else {"targets", "meets_target"}.isdisjoint(m)
                )
            )
            kind = "no-row-to-row" if ok else "other"
        else:
            kind = "other"
        if others(b) != others(h) or b["stderr"] != h["stderr"]:
            kind = "other"
        totals[kind] += 1
        a = after["metrics"] if after else None
        print(
            f"CASE {h['case']:3d} validators={h['validators']:4s} max={h['max_replica_lag']!s:4s} "
            f"replicas={','.join(h['replicas']):17s} base={'row' if before else 'none'} "
            f"head={'row' if after else 'none'} class={kind} stderr_lines={len(h['stderr'])}"
            + (
                f" head_lag={a[LAG]} ready={a['replica_ready']} samples={after['summary']['sample_count']}"
                f" meets={a.get('meets_target', 'absent')}"
                if a
                else ""
            )
            + (
                f" exception_base={b['exception']} exception_head={h['exception']}"
                if b["exception"] or h["exception"]
                else ""
            )
        )
    exc = (sum(1 for r in base if r["exception"]), sum(1 for r in head if r["exception"]))
    print(
        f"TOTAL cases=120 exceptions_base={exc[0]} exceptions_head={exc[1]} unchanged={totals['unchanged']} "
        f"unchanged_with_sample={unchanged_with_sample} no_row_to_row={totals['no-row-to-row']} "
        f"other={totals['other']}"
    )
    print("TOTAL PR #771 claim: 36 unchanged (>=1 usable sample) / 84 no row -> row")
    check("zero exceptions at base and head", exc == (0, 0))
    check(
        "zero 'other' classifications (other rows and stderr identical, no other value change)",
        totals["other"] == 0,
    )
    check(
        "unchanged = 36 and every unchanged row has >= 1 sample",
        totals["unchanged"] == 36 == unchanged_with_sample,
    )
    check("no-row-to-row = 84", totals["no-row-to-row"] == 84)
    check(
        "base writes no replica-lag row with 0 samples (assertion-red for every changed case)",
        all(b["replica_lag"] is None or b["replica_lag"]["summary"]["sample_count"] >= 1 for b in base),
    )


def edges(scratch, baseline_path):
    with open(baseline_path, encoding="utf-8") as f:
        baseline = [strict_loads(line) for line in f]
    base_ids = [r["benchmark_id"] for r in baseline]
    print(f"BASELINE rows={len(baseline)} benchmark_ids={base_ids}")
    print(f"BASELINE replica-lag rows={base_ids.count('replica-lag')}")
    top_keys = {tuple(sorted(r)) for r in baseline}
    print(f"BASELINE top-level key sets={sorted(top_keys)}")
    out = {}
    for tree in ("base", "head"):
        for rec in load(f"{scratch}/{tree}.edges.jsonl"):
            rows = []
            bad = 0
            for line in rec["stdout_lines"]:
                try:
                    rows.append(strict_loads(line))
                except ValueError:
                    bad += 1
            text = "\n".join(rec["stdout_lines"])
            lag = next((r for r in rows if r["benchmark_id"] == "replica-lag"), None)
            out[tree, rec["edge"]] = (rec, rows, lag)
            m = lag["metrics"] if lag else None
            shown = (
                (
                    {
                        k: m[k]
                        for k in (LAG, "replica_count", "replica_ready", "targets", "meets_target")
                        if k in m
                    }
                    | {"sample_count": lag["summary"]["sample_count"]}
                )
                if lag
                else None
            )
            print(
                f"EDGE {tree} {rec['edge']} argv={' '.join(rec['argv_extra']) or '-'} "
                f"exception={rec['exception']} lines={len(rows)} json_strict_bad={bad} "
                f"ids={[r['benchmark_id'] for r in rows]} replica_lag={json.dumps(shown, sort_keys=True)} "
                f"stderr={rec['stderr']}"
            )
            check(
                f"{tree} {rec['edge']}: no exception, >=1 line, every line json.loads (no NaN/Infinity)",
                rec["exception"] is None
                and rows
                and bad == 0
                and all(t not in text for t in ("NaN", "Infinity")),
            )

    def get(tree, name):
        return out[tree, name][2]

    for tree in ("base", "head"):
        check(f"{tree} empty replicas list -> no replica-lag row", get(tree, "empty-replicas-list") is None)
        check(f"{tree} missing replicas key -> no replica-lag row", get(tree, "missing-replicas-key") is None)
        r = get(tree, "lag0-ready")["metrics"]
        check(
            f"{tree} lag 0 ready -> lag 0, ready true, meets_target true",
            (r[LAG], r["replica_ready"], r["meets_target"]) == (0, True, True),
        )
        r = get(tree, "lag0-ready-max0")["metrics"]
        check(
            f"{tree} --max-replica-lag 0 with lag 0 -> meets_target true (0 <= 0)",
            (r[LAG], r["targets"], r["meets_target"]) == (0, {f"{LAG}_max": 0}, True),
        )
        r = get(tree, "lagging-max0")["metrics"]
        check(f"{tree} --max-replica-lag 0 with lag 7 -> meets_target false", r["meets_target"] is False)
        r = get(tree, "ready-plus-nulllag-ready-true-max0")["metrics"]
        check(
            f"{tree} 2 replicas (lag 0 + null lag/ready true), max 0 -> lag 0, ready false, meets null",
            (r[LAG], r["replica_ready"], r["meets_target"], r["replica_count"]) == (0, False, None, 2),
        )
    for name in (
        "nulllag-unready-max0",
        "down-max0",
        "nulllag-plus-ready-true",
        "nulllag-plus-ready-true-nomax",
    ):
        check(f"base {name} -> no replica-lag row", get("base", name) is None)
        lag = get("head", name)
        m = lag["metrics"] if lag else {}
        has_max = bool(out["head", name][0]["argv_extra"])
        check(
            f"head {name} -> row lag null, ready false, sample_count 0, "
            + ("meets_target null" if has_max else "no targets/meets_target"),
            lag is not None
            and lag["summary"] == {"sample_count": 0}
            and (m[LAG], m["replica_ready"], m["samples"]) == (None, False, [])
            and (
                m.get("meets_target", "absent") is None
                if has_max
                else {"targets", "meets_target"}.isdisjoint(m)
            ),
        )
    empty, full = get("head", "nulllag-plus-ready-true"), get("head", "lag0-ready")
    print(f"KEYS empty-sample row top-level={sorted(empty)}")
    print(f"KEYS empty-sample metrics={sorted(empty['metrics'])} summary={sorted(empty['summary'])}")
    print(
        f"KEYS 1-sample row (same flags) metrics={sorted(full['metrics'])} summary={sorted(full['summary'])}"
    )
    check(
        "empty-sample row top-level keys == every baseline-20261215.jsonl row's top-level keys",
        top_keys == {tuple(sorted(empty))},
    )
    check(
        "empty-sample row metrics keys == the 1-sample replica-lag row's metrics keys (same flags)",
        sorted(empty["metrics"]) == sorted(full["metrics"]),
    )
    check(
        "empty-sample row summary keys == the 1-sample row's summary keys",
        sorted(empty["summary"]) == sorted(full["summary"]),
    )


if __name__ == "__main__":
    matrix(sys.argv[1])
    edges(sys.argv[1], sys.argv[2])
    print(f"COMPARE fails={fails}")
    sys.exit(1 if fails else 0)
