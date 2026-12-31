#!/usr/bin/env python3
"""Schema census and per-file consistency checks for the 17 PR #960 benchmark JSON files (stdlib only).

Usage:
  consist.py census   <json dir>   # key path -> type(s), files present, numeric min/max
  consist.py check    <json dir>   # every invariant on every file, one line each: CONSISTENT / INCONSISTENT
  consist.py controls <json dir>   # one mutated copy per invariant; each must fail exactly that invariant

`check` and `controls` print CHECK ok/FAIL lines for the harness itself and end with "RESULT fails=N"
(exit 0 only if N=0). An INCONSISTENT data row is a finding about the PR's data, not a harness failure;
its count is printed on the RESULT line (inconsistent=N).
"""

import copy
import json
import math
import os
import re
import sys

EXPECTED_FILES = 17
VALIDATORS = [f"validator-{i}" for i in range(6)]
DISTS = ("block_interval", "payment_finality")
ORDER = ("min_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms")
COBALT_COUNTERS = (
    "cobalt_cpu_ms",
    "cobalt_io_wchar",
    "cobalt_io_write_bytes",
    "cobalt_committed_wire_bytes",
    "tcp_bytes_sent_cobalt",
    "cobalt_blocks_committed",
    "cobalt_amendments_listed",
    "cobalt_ratified_slots",
    "cobalt_pruned_slots",
    "cobalt_stored_frames",
    "cobalt_snapshot_bytes",
)
FAULT_COUNTERS = ("flood_frames_sent", "flood_bytes_sent", "flood_reconnects", "equiv_batches_sent")
CPU_TOL_MS = 1e-6  # total_cpu_ms is a float sum of two floats
TPS_REL_TOL = 1e-12


def load_dir(path):
    files = {}
    for name in sorted(os.listdir(path)):
        if name.endswith(".json"):
            with open(os.path.join(path, name), encoding="utf-8") as fh:
                files[name] = json.load(fh)
    return files


# Each invariant: (id, text, fn(name, doc, all_docs) -> None if consistent else reason string)


def i01(name, d, _):
    stem = name[: -len(".json")]
    return None if d.get("scenario") == stem else f"scenario={d.get('scenario')!r} filename stem={stem!r}"


def i02(name, d, _):
    m = re.search(r"_(\d+)tps\.json$", name)
    want = int(m.group(1)) if m else None
    return None if d.get("rate_tps") == want else f"rate_tps={d.get('rate_tps')} filename says {want}"


def i03(name, d, _):
    want = d["rate_tps"] * d["duration_secs"]
    return None if d["offered"] == want else f"offered={d['offered']} rate_tps*duration_secs={want}"


def i04(name, d, _):
    s = d["accepted"] + d["refused"]
    return None if d["offered"] == s else f"offered={d['offered']} accepted+refused={s}"


def i05(name, d, _):
    return (
        None if d["finalized"] <= d["accepted"] else f"finalized={d['finalized']} > accepted={d['accepted']}"
    )


def i06(name, d, _):
    want = d["finalized"] / (d["actual_duration_ms"] / 1000)
    got = d["achieved_final_tps"]
    ok = math.isclose(got, want, rel_tol=TPS_REL_TOL)
    return None if ok else f"achieved_final_tps={got!r} finalized/actual_s={want!r}"


def i07(name, d, _):
    want = d["blocks_produced"] - 1
    c = d["block_interval"]["count"]
    return None if c == want else f"block_interval.count={c} blocks_produced-1={want}"


def i08(name, d, _):
    c = d["payment_finality"]["count"]
    return None if c == d["finalized"] else f"payment_finality.count={c} finalized={d['finalized']}"


def i09(name, d, _):
    for k in DISTS:
        s = d[k]
        vals = [s[o] for o in ORDER]
        if any(a > b for a, b in zip(vals[:-1], vals[1:], strict=True)):
            return f"{k}: {'<='.join(ORDER)} violated: {vals}"
        if not s["min_ms"] <= s["mean_ms"] <= s["max_ms"]:
            return f"{k}: mean_ms={s['mean_ms']} outside [min,max]"
    return None


def i10(name, d, _):
    for v in d["validators"]:
        diff = v["total_cpu_ms"] - v["chain_cpu_ms"] - v["cobalt_cpu_ms"]
        if abs(diff) > CPU_TOL_MS:
            return f"{v['validator']}: total_cpu_ms-chain-cobalt={diff!r}"
    return None


def i11(name, d, _):
    for v in d["validators"]:
        s = v["tcp_bytes_sent_chain"] + v["tcp_bytes_sent_cobalt"]
        if v["tcp_bytes_sent_total"] != s:
            return f"{v['validator']}: tcp_bytes_sent_total={v['tcp_bytes_sent_total']} chain+cobalt={s}"
    return None


def i12(name, d, _):
    names = [v.get("validator") for v in d["validators"]]
    return None if names == VALIDATORS else f"validators={names}"


def i13(name, d, _):
    for v in d["validators"]:
        if v["cobalt_blocks_committed"] > d["blocks_produced"]:
            return (
                f"{v['validator']}: cobalt_blocks_committed={v['cobalt_blocks_committed']} "
                f"> blocks_produced={d['blocks_produced']}"
            )
    return None


def i14(name, d, _):
    if d["cobalt_mode"] != "Off":
        return None
    for v in d["validators"]:
        nz = [k for k in COBALT_COUNTERS if v[k] != 0]
        if nz:
            return f"cobalt_mode=Off but {v['validator']} has nonzero {nz}"
    return None


def i15(name, d, _):
    want = d["duration_secs"] * 1000
    ok = d["actual_duration_ms"] >= want
    return None if ok else f"actual_duration_ms={d['actual_duration_ms']} < duration_secs*1000={want}"


def i16(name, d, _):
    m = re.fullmatch(r"PrunedSlots\((\d+)\)", d["store_kind"])
    want = int(m.group(1)) if m else (0 if d["store_kind"] == "Fresh" else None)
    p = d["prepop_pruned_slots"]
    return None if p == want else f"store_kind={d['store_kind']!r} prepop_pruned_slots={p}"


def i17(name, d, docs):
    commits = sorted({x.get("commit") for x in docs.values()})
    if not re.fullmatch(r"[0-9a-f]{40}", str(d.get("commit"))):
        return f"commit={d.get('commit')!r} is not a 40-hex SHA"
    return None if len(commits) == 1 else f"files carry {len(commits)} different commits"


def i18(name, d, _):
    if d["fault_mode"] != "None":
        return None
    for v in d["validators"]:
        nz = [k for k in FAULT_COUNTERS if v[k] != 0]
        if nz:
            return f"fault_mode=None but {v['validator']} has nonzero {nz}"
    return None


def i19(name, d, _):
    dab = d["fault_mode"] == "DownAndBack"
    vals = (d.get("down_and_back_caught_up_l1"), d.get("down_and_back_caught_up_cobalt"))
    ok = all(isinstance(x, bool) for x in vals) if dab else vals == (None, None)
    return None if ok else f"fault_mode={d['fault_mode']} down_and_back_caught_up_(l1,cobalt)={vals}"


INVARIANTS = [
    ("I01", "scenario == filename stem", i01),
    ("I02", "rate_tps == filename <N>tps", i02),
    ("I03", "offered == rate_tps * duration_secs", i03),
    ("I04", "offered == accepted + refused", i04),
    ("I05", "finalized <= accepted", i05),
    ("I06", "achieved_final_tps == finalized / (actual_duration_ms/1000)", i06),
    ("I07", "block_interval.count == blocks_produced - 1", i07),
    ("I08", "payment_finality.count == finalized", i08),
    ("I09", "min<=p50<=p95<=p99<=max and min<=mean<=max (both distributions)", i09),
    ("I10", "per validator total_cpu_ms == chain_cpu_ms + cobalt_cpu_ms", i10),
    ("I11", "per validator tcp_bytes_sent_total == chain + cobalt", i11),
    ("I12", "validators == validator-0..validator-5 in order", i12),
    ("I13", "per validator cobalt_blocks_committed <= blocks_produced", i13),
    ("I14", "cobalt_mode Off => every cobalt_* counter is 0", i14),
    ("I15", "actual_duration_ms >= duration_secs * 1000", i15),
    ("I16", "store_kind PrunedSlots(N)/Fresh <=> prepop_pruned_slots N/0", i16),
    ("I17", "commit is one 40-hex SHA shared by all files", i17),
    ("I18", "fault_mode None => flood/equivocation counters are 0", i18),
    ("I19", "down_and_back_caught_up_* bool iff fault_mode DownAndBack, else null", i19),
]


def run_invariants(docs):
    """Returns {(inv_id, file): reason or None}."""
    out = {}
    for iid, _, fn in INVARIANTS:
        for name, d in docs.items():
            try:
                out[(iid, name)] = fn(name, d, docs)
            except (KeyError, TypeError, ZeroDivisionError) as e:
                out[(iid, name)] = f"structure error: {type(e).__name__}: {e}"
    return out


# Controls: one mutation per invariant on one file that is CONSISTENT for that invariant in the real data.
# Each mutation breaks only its own invariant; the harness asserts the failing set is exactly {id}.


def _set(path, value):
    def f(d):
        o = d
        for k in path[:-1]:
            o = o[k]
        o[path[-1]] = value

    return f


def _v(i, key, fn):
    def f(d):
        d["validators"][i][key] = fn(d["validators"][i][key])

    return f


def _offered_up(d):  # offered and accepted +1 keeps I04/I05 true, breaks only I03
    d["offered"] += 1
    d["accepted"] += 1


def _refused_up(d):  # refused+1 alone breaks only I04
    d["refused"] += 1


def _finalized_over(
    d,
):  # move one accepted to refused: offered and I03/I04 hold, finalized > accepted breaks only I05
    d["accepted"] -= 1
    d["refused"] += 1


def _swap_validators(d):
    v = d["validators"]
    v[0], v[1] = v[1], v[0]


def _off_counter(d):
    d["validators"][2]["cobalt_stored_frames"] = 1


def _commit_other(d):
    d["commit"] = "0" * 40


def _rate_25(
    d,
):  # 25 tps x 100 s keeps offered=2500 (I03) and actual_duration >= 100 s (I15); breaks only I02
    d["rate_tps"] = 25
    d["duration_secs"] = 100


def _short_run(d):  # actual 124.999 s < 125 s; tps recomputed so I06 holds; breaks only I15
    d["actual_duration_ms"] = 124999
    d["achieved_final_tps"] = d["finalized"] / (d["actual_duration_ms"] / 1000)


def _fault_counter(d):
    d["validators"][3]["flood_reconnects"] = 1


CONTROLS = [
    ("I01", "quiet_20tps.json", _set(["scenario"], "quiet_5tps")),
    ("I02", "quiet_20tps.json", _rate_25),
    ("I03", "quiet_20tps.json", _offered_up),
    ("I04", "quiet_20tps.json", _refused_up),
    ("I05", "quiet_20tps.json", _finalized_over),
    (
        "I06",
        "quiet_20tps.json",
        lambda d: d.__setitem__("achieved_final_tps", d["achieved_final_tps"] * 1.001),
    ),
    ("I07", "quiet_20tps.json", _set(["block_interval", "count"], 519)),
    ("I08", "quiet_20tps.json", _set(["payment_finality", "count"], 2499)),
    ("I09", "quiet_20tps.json", _set(["payment_finality", "p95_ms"], 5000.0)),
    ("I10", "quiet_20tps.json", _v(4, "total_cpu_ms", lambda x: x + 0.5)),
    ("I11", "quiet_20tps.json", _v(5, "tcp_bytes_sent_total", lambda x: x + 1)),
    ("I12", "quiet_20tps.json", _swap_validators),
    ("I13", "quiet_20tps.json", _v(1, "cobalt_blocks_committed", lambda x: x + 1)),
    ("I14", "off_20tps.json", _off_counter),
    ("I15", "quiet_1tps.json", _short_run),
    ("I16", "full_pruned_50_quiet_20tps.json", _set(["prepop_pruned_slots"], 49)),
    ("I17", "quiet_20tps.json", _commit_other),
    ("I18", "quiet_20tps.json", _fault_counter),
    ("I19", "quiet_20tps.json", _set(["down_and_back_caught_up_l1"], False)),
]


def cmd_census(docs):
    paths = {}

    def walk(o, p):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{p}.{k}")
        elif isinstance(o, list):
            for x in o:
                walk(x, p + "[]")
            rec(p, "list", None)
        else:
            rec(p, type(o).__name__, o)

    def rec(p, t, val):
        e = paths.setdefault(p, {"types": set(), "files": set(), "min": None, "max": None, "n": 0})
        e["types"].add(t)
        e["files"].add(cur[0])
        e["n"] += 1
        if t in ("int", "float"):
            e["min"] = val if e["min"] is None else min(e["min"], val)
            e["max"] = val if e["max"] is None else max(e["max"], val)

    cur = [None]
    for name, d in docs.items():
        cur[0] = name
        walk(d, "")
    print(f"files={len(docs)} key_paths={len(paths)}")
    print("path\ttypes\tfiles\tvalues\tmin\tmax")
    for p in sorted(paths):
        e = paths[p]
        mn = "-" if e["min"] is None else repr(e["min"])
        mx = "-" if e["max"] is None else repr(e["max"])
        print(f"{p}\t{','.join(sorted(e['types']))}\t{len(e['files'])}\t{e['n']}\t{mn}\t{mx}")
    partial = [p for p, e in paths.items() if len(e["files"]) != len(docs)]
    mixed = [p for p, e in paths.items() if len(e["types"]) > 1]
    print(f"paths missing from some files: {len(partial)} {sorted(partial)}")
    print(f"paths with mixed types: {len(mixed)} {sorted(mixed)}")
    return 0


def cmd_check(docs):
    fails = 0

    def check(ok, text):
        nonlocal fails
        print(("CHECK ok   " if ok else "CHECK FAIL ") + text)
        fails += 0 if ok else 1

    check(len(docs) == EXPECTED_FILES, f"{EXPECTED_FILES} JSON files loaded (found {len(docs)})")
    res = run_invariants(docs)
    bad = 0
    for iid, text, _ in INVARIANTS:
        rows = [(n, res[(iid, n)]) for n in docs]
        nb = sum(1 for _, r in rows if r is not None)
        bad += nb
        print(f"{iid} {text}: consistent {len(rows) - nb}/{len(rows)}")
        for n, r in rows:
            print(f"  {iid} {n}: {'CONSISTENT' if r is None else 'INCONSISTENT ' + r}")
    struct = sum(1 for r in res.values() if r and r.startswith("structure error"))
    check(struct == 0, f"no structure errors ({struct})")
    check(
        len(res) == len(INVARIANTS) * len(docs),
        f"{len(res)} invariant results = {len(INVARIANTS)} x {len(docs)}",
    )
    print(f"RESULT fails={fails} invariants={len(INVARIANTS)} results={len(res)} inconsistent={bad}")
    return 1 if fails else 0


def cmd_controls(docs):
    fails = 0

    def check(ok, text):
        nonlocal fails
        print(("CHECK ok   " if ok else "CHECK FAIL ") + text)
        fails += 0 if ok else 1

    base = run_invariants(docs)
    ids = [i for i, _, _ in INVARIANTS]
    check(sorted(c[0] for c in CONTROLS) == ids, f"one control per invariant ({len(CONTROLS)}/{len(ids)})")
    for iid, fname, mutate in CONTROLS:
        m = copy.deepcopy(docs)
        before = json.dumps(m[fname], sort_keys=True)
        mutate(m[fname])
        changed = json.dumps(m[fname], sort_keys=True) != before
        res = run_invariants(m)
        newly = sorted({k[0] for k, r in res.items() if r is not None and base[k] is None})
        reason = res[(iid, fname)]
        print(f"control {iid} on {fname}: newly failing {newly}; reason: {reason}")
        check(base[(iid, fname)] is None, f"{iid} control target {fname} is CONSISTENT unmutated")
        check(changed, f"{iid} mutation changed {fname}")
        check(newly == [iid], f"{iid} mutated copy fails exactly {iid}")
    print(f"RESULT fails={fails} controls={len(CONTROLS)}")
    return 1 if fails else 0


def main(argv):
    if len(argv) != 3 or argv[1] not in ("census", "check", "controls"):
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    docs = load_dir(argv[2])
    return {"census": cmd_census, "check": cmd_check, "controls": cmd_controls}[argv[1]](docs)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
