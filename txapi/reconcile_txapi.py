"""Reconcile collected account_tx pages and tx lookups against the ledger-scan ground truth (offline).

  reconcile_txapi.py DIR [--json OUT]   findings + per-server/limit/direction tables -> reconcile.json
  reconcile_txapi.py DIR --negative     plant three defects (dropped row -> MISSING, repeated row across a
                                        page boundary -> DUPLICATE, swapped rows -> ORDER) into copies of one
                                        real paging run and require each to be found with its class (and the
                                        unplanted copy to be clean); exit 1 otherwise

Only the last complete attempt of each paging run (a `done` record) is used; a run with no `done` record
is reported as INCOMPLETE. Exit status of the default mode is 0 even when discrepancies exist (they are
data); it is 1 only when the input is incomplete or inconsistent (truth gap, broken parent chain,
segment outside a server's complete_ledgers, incomplete run).
"""

import argparse
import copy
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_txapi as L  # noqa: E402

COLS = ("runs", "pages", "returned", "expected", "rows_below_min", "rows_above_max", *L.CLASSES)


def load(d):
    with open(os.path.join(d, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    truth = L.load_truth(os.path.join(d, "truth.jsonl"))
    runs, starts, done = defaultdict(list), {}, {}
    for r in L.read_jsonl(os.path.join(d, "pages.jsonl")):
        k = (r["server"], r["seg"], r["account"], r["limit"], r["fwd"])
        if r["kind"] == "start":
            starts[k] = r["attempt"]
            runs[(k, r["attempt"])] = []
        elif r["kind"] == "page":
            runs[(k, r["attempt"])].append(r)
        else:
            done[k] = (r["attempt"], r.get("stop", "end"))
    complete = {k: (runs[(k, a)], stop) for k, (a, stop) in done.items()}
    lookups = L.read_jsonl(os.path.join(d, "lookups.jsonl"))
    segs = L.read_jsonl(os.path.join(d, "segments.jsonl"))
    req_path = os.path.join(d, "requests.json")
    requests = json.load(open(req_path, encoding="utf-8")) if os.path.exists(req_path) else {}
    return plan, truth, complete, starts, lookups, segs, requests


def integrity(plan, truth, complete, starts, segs):
    """Input problems that make the audit incomplete (not API discrepancies)."""
    errs = []
    lo, hi = plan["window"]
    missing = [li for li in range(lo, hi + 1) if li not in truth]
    if missing:
        errs.append(f"truth gap: {len(missing)} ledgers missing (first {missing[0]})")
    for li in range(lo + 1, hi + 1):
        if li in truth and li - 1 in truth and truth[li]["parent_hash"] != truth[li - 1]["ledger_hash"]:
            errs.append(f"parent chain broken at {li}")
    for s in segs:
        if not s["inside"]:
            errs.append(f"{s['server']} segment {s['seg']} outside complete_ledgers {s['complete']}")
    want = {
        (srv, i, a["account"], lim, fwd)
        for srv in ("own", "public")
        for i in range(len(plan["segments"]))
        for a in plan["accounts"]
        for lim in plan["limits"]
        for fwd in (True, False)
    }
    inc = sorted(want - set(complete), key=str)
    if inc:
        errs.append(f"INCOMPLETE paging runs: {len(inc)} (first {inc[0]})")
    return errs


def reconcile(plan, truth, complete, lookups):
    tidx = L.truth_index(truth)
    findings, table, warned = [], defaultdict(Counter), Counter()
    for k in sorted(complete, key=lambda k: (k[0], k[1], k[2], k[3], not k[4])):
        server, seg, account, limit, fwd = k
        lo, hi = plan["segments"][seg]
        pages, stop = complete[k]
        f, st = L.reconcile_run(k, pages, truth, tidx, lo, hi, stop)
        t = table[(server, limit, "fwd" if fwd else "back")]
        t["runs"] += 1
        t["pages"] += len(pages)
        warned[server] += sum(1 for p in pages if p.get("warning"))
        t["returned"] += st["returned"]
        t["expected"] += st["expected"]
        t["rows_below_min"] += st["below"]
        t["rows_above_max"] += st["above"]
        t[f"stop_{stop}"] += 1
        for x in f:
            t[x["class"]] += 1
        findings.extend(f)
    lk = defaultdict(Counter)
    for r in lookups:
        t = lk[r["server"]]
        t["lookups"] += 1
        t["warnings"] += bool(r.get("warning"))
        for cls, detail in L.reconcile_lookup(r, tidx):
            t[cls] += 1
            findings.append(
                {
                    "class": cls,
                    "server": r["server"],
                    "seg": r["seg"],
                    "account": None,
                    "limit": None,
                    "dir": "tx",
                    "detail": detail,
                }
            )
    for srv, n in warned.items():
        lk[srv]["account_tx_warnings"] += n
    return findings, table, lk


def summary(plan, truth, complete, lookups, segs, requests, errs):
    findings, table, lk = reconcile(plan, truth, complete, lookups)
    lo, hi = plan["window"]
    txs = [t for li in range(lo, hi + 1) if li in truth for t in truth[li]["txs"]]
    sampled = {a["account"] for a in plan["accounts"]}
    rows = []
    for (server, limit, d), c in sorted(table.items(), key=lambda x: (x[0][0], x[0][1], x[0][2] != "fwd")):
        rows.append(
            {
                "server": server,
                "limit": limit,
                "dir": d,
                **{k: c.get(k, 0) for k in COLS},
                "stops": ", ".join(f"{k[5:]} {v}" for k, v in sorted(c.items()) if k.startswith("stop_")),
            }
        )
    return {
        "window": [lo, hi],
        "window_hashes": {str(lo): truth.get(lo, {}).get("ledger_hash"), str(hi): truth.get(hi, {}).get("ledger_hash")},
        "close_times": [truth.get(lo, {}).get("close_time_iso"), truth.get(hi, {}).get("close_time_iso")],
        "seed": plan["seed"],
        "segments": plan["segments"],
        "truth": {
            "ledgers": sum(1 for li in range(lo, hi + 1) if li in truth),
            "txs": len(txs),
            "types": dict(sorted(Counter(t["type"] for t in txs).items())),
            "accounts_affected": len({a for t in txs for a in t["affected"]}),
            "sampled_accounts_with_tx": len(sampled & {a for t in txs for a in t["affected"]}),
            "sampled_pairs": sum(len(sampled & set(t["affected"])) for t in txs),
        },
        "accounts": {
            "sampled": len(plan["accounts"]),
            "by_stratum": dict(Counter(a["stratum"] for a in plan["accounts"])),
        },
        "segment_checks": [{k: s[k] for k in ("server", "seg", "range", "complete", "inside")} for s in segs],
        "table": rows,
        "lookups": {
            s: {k: c.get(k, 0) for k in ("lookups", "MISSING", "META", "warnings")} for s, c in sorted(lk.items())
        },
        "warned_pages": {s: c.get("account_tx_warnings", 0) for s, c in sorted(lk.items())},
        "totals": dict(sorted(Counter(f["class"] for f in findings).items())),
        "findings": findings,
        "requests": requests,
        "caps": {s: plan["servers"][s]["cap"] for s in plan["servers"]},
        "rates": {s: plan["servers"][s]["rate"] for s in plan["servers"]},
        "plan_requests": plan.get("plan_requests"),
        "input_errors": errs,
    }


def negative(plan, truth, complete):
    """Plant three defects into copies of one real run; each must be found as its class."""
    tidx = L.truth_index(truth)

    def in_seq(k):
        lo, hi = plan["segments"][k[1]]
        return [r for p in complete[k][0] if p.get("seq", True) for r in p["rows"] if lo <= r[1] <= hi]

    cands = [k for k in sorted(complete, key=str) if k[3] == 1 and k[4] and len(in_seq(k)) >= 3]
    if not cands:
        print("NEGATIVE FAIL no limit-1 forward run with >= 3 in-range rows to plant into")
        return 1
    k = cands[0]
    lo, hi = plan["segments"][k[1]]
    pages, stop = complete[k]
    probe = [p for p in pages if not p.get("seq", True)]
    seq = [p for p in pages if p.get("seq", True)]
    base, _ = L.reconcile_run(k, pages, truth, tidx, lo, hi, stop)
    base_cls = sorted({x["class"] for x in base})
    print(
        f"NEGATIVE base run {k[0]} seg {k[1]} {k[2]} limit {k[3]} fwd pages={len(pages)} (probe {len(probe)}) "
        f"in-range rows={len(in_seq(k))} base classes={base_cls}"
    )
    if {"MISSING", "DUPLICATE", "ORDER"} & set(base_cls):
        print("NEGATIVE FAIL base run already has a planted class; cannot attribute planted findings")
        return 1

    def repage(rows):
        """Re-cut rows into the run's sequence page sizes, markers pointing at each next row (as the server would)."""
        out, i = [], 0
        for n, p in enumerate(seq):
            q = copy.deepcopy(p)
            size = len(p["rows"]) if n < len(seq) - 1 else len(rows) - i
            q["rows"] = rows[i : i + size]
            i += size
            nxt = rows[i] if i < len(rows) else None
            q["marker"] = {"ledger": nxt[1], "seq": nxt[2]} if nxt is not None and n < len(seq) - 1 else None
            out.append(q)
        return probe + [p for p in out if p["rows"] or p is out[0]]

    rows = [r for p in seq for r in p["rows"]]
    plants = {
        "MISSING": repage(rows[:1] + rows[2:]),  # drop the 2nd row
        "DUPLICATE": repage(rows[:2] + rows[1:]),  # 2nd row again at the next page boundary
        "ORDER": repage(rows[:1] + [rows[2], rows[1]] + rows[3:]),  # swap rows 2 and 3
    }
    fails = 0
    for cls, pp in plants.items():
        f, _ = L.reconcile_run(k, pp, truth, tidx, lo, hi, stop)
        classes = sorted({x["class"] for x in f})
        ok = cls in classes
        print(
            f"NEGATIVE {'PASS' if ok else 'FAIL'} planted={cls} found={classes} "
            f"details={[x['detail'] for x in f if x['class'] == cls][:2]}"
        )
        fails += not ok
    print(f"NEGATIVE RESULT {3 - fails}/3 planted defects detected")
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("--json")
    ap.add_argument("--negative", action="store_true")
    a = ap.parse_args(argv)
    plan, truth, complete, starts, lookups, segs, requests = load(a.dir)
    if a.negative:
        return negative(plan, truth, complete)
    errs = integrity(plan, truth, complete, starts, segs)
    s = summary(plan, truth, complete, lookups, segs, requests, errs)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1, sort_keys=True)
            f.write("\n")
    print(
        f"WINDOW {s['window'][0]}-{s['window'][1]} ledgers={s['truth']['ledgers']} txs={s['truth']['txs']} "
        f"sampled={s['accounts']['sampled']} pairs={s['truth']['sampled_pairs']}"
    )
    for r in s["table"]:
        print("TABLE " + " ".join(f"{k}={r[k]}" for k in ("server", "limit", "dir", *COLS)))
    for srv, c in s["lookups"].items():
        print(f"LOOKUPS server={srv} " + " ".join(f"{k}={v}" for k, v in c.items()))
    for f in s["findings"]:
        print(
            f"FINDING {f['class']} {f['server']} seg={f['seg']} {f['account']} limit={f['limit']} {f['dir']} "
            f"{f['detail']}"
        )
    for e in errs:
        print(f"INPUT_ERROR {e}")
    print(f"RESULT discrepancies={sum(s['totals'].values())} {s['totals']} input_errors={len(errs)}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
