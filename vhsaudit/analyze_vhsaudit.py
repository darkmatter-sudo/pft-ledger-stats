#!/usr/bin/env python3
"""vhsaudit analyzer: recompute every VHS `agreement_1h` answer of a recorded window from your own
node's validation stream and classify each (poll, validator) row. Offline and deterministic: no
network code, inputs named by basename, no wall-clock values printed, so the same inputs give
byte-identical REPORT.md, rows.csv, validators.csv and results.json.

  analyze_vhsaudit.py --data DIR --report REPORT.md [--out DIR] [--chart chart.png]

DIR holds record.ndjson[.gz], vhs/poll-NNN.json and vl/vl-NNN.json (as packed by run_window.sh).
"""

import argparse
import csv
import hashlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script dir
import lib_vhsaudit as L  # noqa: E402

ALLOW_S = 2.0  # first-seen allowance between VHS's node connections and ours, see README
SENSITIVITY_S = (0.0, 2.0, 5.0)
CLASSES = ("match", "within-tolerance", "mismatch", "not-observed")


def iso(t):
    from datetime import datetime, timezone

    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_path(d):
    for name in ("record.ndjson.gz", "record.ndjson"):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    raise SystemExit(f"no record.ndjson[.gz] in {d}")


def sha256_file(p):
    with open(p, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def load_polls(rec, d):
    """[(n, t0, t1, validators or None, status, reason)] for every scheduled poll."""
    s0 = rec["sessions"][0]
    by_n = {o["n"]: o for o in rec["vhs"]}
    skips = {o["n"]: o for o in rec["skips"]}
    out = []
    for n in range(s0["polls"]):
        o = by_n.get(n)
        if o is None:
            reason = skips[n]["reason"] if n in skips else "not made"
            out.append((n, None, None, None, None, reason))
            continue
        vals, reason = None, None
        if o["status"] == 200 and o.get("file"):
            with open(os.path.join(d, o["file"]), "rb") as fh:
                body = fh.read()
            if hashlib.sha256(body).hexdigest() != o["sha256"]:
                reason = "body sha256 mismatch"
            else:
                try:
                    vals = json.loads(body)["validators"]
                except (ValueError, KeyError):
                    reason = "body not a validators answer"
        else:
            reason = o.get("err") or f"HTTP {o['status']}"
        out.append((n, o["t0"], o["t1"], vals, o["status"], reason))
    return out


def load_vls(rec, d):
    """{n: (master key set, sequence, expiration, sha256)} for every stored VL body."""
    out = {}
    for o in rec["vl"]:
        if o["status"] == 200 and o.get("file"):
            with open(os.path.join(d, o["file"]), "rb") as fh:
                body = fh.read()
            keys, seq, exp = L.vl_master_keys(json.loads(body))
            out[o["n"]] = (keys, seq, exp, hashlib.sha256(body).hexdigest())
    return out


def vkey(v):
    return v.get("master_key") or v["signing_key"]


def recompute(chain, rng, total, sk, allow, cache):
    """(best (total, missed, missed list, c*), lo_m, hi_m, feasible count, family window) or None
    when no calculation time in rng (+-allow) gives a bucket of `total` ledgers."""
    ck = (rng, total, allow)
    if ck not in cache:
        lo, hi = rng
        f = L.feasible_times(chain, lo, hi, total)
        if not f and allow:
            f = L.feasible_times(chain, lo - allow, hi + allow, total)
        fam = []
        if f:
            pts = L.breakpoints(chain, f[0] - allow, f[-1] + allow)
            for a, b in zip(pts, pts[1:], strict=False):
                c = (a + b) / 2 if b > a else a
                i, j = L.bucket(chain, c)
                if abs((j - i) - total) <= 1:
                    fam.append(c)
            fam = sorted(set(fam) | set(f))
        cache[ck] = (f, fam)
    f, fam = cache[ck]
    if not f:
        return None
    c = f[(len(f) - 1) // 2]
    t, m, miss = L.missed_for(chain, c, sk)
    ms = [L.missed_for(chain, x, sk)[1] for x in fam]
    return (t, m, miss, c), min(ms), max(ms), len(f), (fam[0], fam[-1])


def analyse(rec, polls, vls, allow=ALLOW_S):
    chain = L.build_chain(rec)
    cov = L.coverage(rec)
    blinds = L.blind_intervals(rec)
    first_t, last_t = L.observed_span(rec)
    ranges, phase_ok = L.calc_ranges([(n, t0, t1, v) for n, t0, t1, v, _, _ in polls])
    last_vals = None
    rows = []
    cache = {}
    for n, _t0, _t1, vals, _status, reason in polls:
        if vals is None:
            ref = last_vals or next((p[3] for p in polls if p[3] is not None), [])
            for v in ref:
                rows.append(
                    {
                        "poll": n,
                        "key": vkey(v),
                        "sk": v["signing_key"],
                        "domain": v.get("domain"),
                        "vhs_missed": None,
                        "vhs_total": None,
                        "vhs_score": None,
                        "our_missed": None,
                        "our_total": None,
                        "lo": None,
                        "hi": None,
                        "cls": "not-observed",
                        "why": f"poll failed: {reason}",
                        "c": None,
                        "miss": [],
                    }
                )
            continue
        last_vals = vals
        rng = ranges[n]
        for v in vals:
            a = v["agreement_1h"]
            row = {
                "poll": n,
                "key": vkey(v),
                "sk": v["signing_key"],
                "domain": v.get("domain"),
                "vhs_missed": a["missed"],
                "vhs_total": a["total"],
                "vhs_score": a["score"],
                "our_missed": None,
                "our_total": None,
                "lo": None,
                "hi": None,
                "c": None,
                "miss": [],
                "incomplete": a.get("incomplete"),
            }
            r = recompute(chain, rng, a["total"], v["signing_key"], allow, cache)
            if r is None:
                c = (rng[0] + rng[1]) / 2
                t, m, _ = L.missed_for(chain, c, v["signing_key"])
                wlo, whi = rng[0] - L.AGREEMENT_S - L.FIRST_SEEN_AGE_S - allow, rng[1] + allow
                bl = L.overlaps_blind(wlo, whi, blinds)
                if bl or first_t is None or wlo < first_t or whi > last_t:
                    row.update(
                        cls="not-observed", why="bucket window not fully recorded", our_total=t, our_missed=m
                    )
                else:
                    row.update(
                        cls="mismatch",
                        why="no calculation time in range gives the VHS total",
                        our_total=t,
                        our_missed=m,
                        c=c,
                    )
                rows.append(row)
                continue
            (t, m, miss, c), lo_m, hi_m, nf, (flo, fhi) = r
            wlo, whi = flo - L.AGREEMENT_S - L.FIRST_SEEN_AGE_S, fhi
            row.update(our_total=t, our_missed=m, lo=lo_m, hi=hi_m, c=c, miss=miss, feasible=nf)
            bl = L.overlaps_blind(wlo, whi, blinds)
            if bl or first_t is None or wlo < first_t or whi > last_t:
                row.update(cls="not-observed", why="bucket window not fully recorded")
            else:
                row.update(cls=L.classify(a["missed"], a["total"], (t, m), lo_m, hi_m), why="")
            rows.append(row)
    return {
        "rows": rows,
        "chain_len": len(chain[0]),
        "forks": chain[3],
        "coverage": cov,
        "blinds": blinds,
        "ranges": ranges,
        "phase_ok": phase_ok,
        "first_t": first_t,
        "last_t": last_t,
        "chain": chain,
    }


def counts(rows):
    c = {k: 0 for k in CLASSES}
    for r in rows:
        c[r["cls"]] += 1
    return c


def unl_check(polls, vls):
    """Per poll: VHS `unl` flag vs membership in the latest VL fetched at or before the poll."""
    out = []
    for n, _, _, vals, _, _ in polls:
        if vals is None:
            continue
        prior = [k for k in vls if k <= n]
        if not prior:
            continue
        keys, seq, _, _ = vls[max(prior)]
        vhs_unl = {vkey(v) for v in vals if v.get("unl")}
        listed = {vkey(v) for v in vals}
        out.append(
            {
                "poll": n,
                "vl_n": max(prior),
                "vl_seq": seq,
                "vhs_unl": len(vhs_unl),
                "vl": len(keys),
                "both": len(vhs_unl & keys),
                "vhs_only": sorted(vhs_unl - keys),
                "vl_only": sorted(keys - vhs_unl),
                "vl_not_in_vhs": sorted(keys - listed),
            }
        )
    return out


def signing_check(rec, polls):
    """VHS signing_key vs (a) the node's `manifest` answer after the first/last poll and (b) the
    master -> signing key pairs seen in the validation stream, at the first and the last valid poll."""
    mf = {}
    for o in rec["mfs"]:
        mf.setdefault(o["n"], {})[o["mk"]] = o.get("sk")
    stream = {}
    for sk, mks in rec["keymap"].items():
        for mk in mks:
            stream.setdefault(mk, set()).add(sk)
    valid = [p for p in polls if p[3] is not None]
    out = []
    for p in (valid[:1] + valid[-1:]) if valid else []:
        n, vals = p[0], p[3]
        near = min(mf, key=lambda k: abs(k - n)) if mf else None
        res = {
            "poll": n,
            "mf_n": near,
            "agree_mf": 0,
            "differ_mf": [],
            "unknown_mf": 0,
            "agree_stream": 0,
            "differ_stream": [],
            "not_in_stream": 0,
        }
        for v in vals:
            mk, sk = v.get("master_key"), v["signing_key"]
            m = mf.get(near, {}).get(mk) if near is not None else None
            if m is None:
                res["unknown_mf"] += 1
            elif m == sk:
                res["agree_mf"] += 1
            else:
                res["differ_mf"].append(mk)
            s = stream.get(mk)
            if not s:
                res["not_in_stream"] += 1
            elif sk in s:
                res["agree_stream"] += 1
            else:
                res["differ_stream"].append(mk)
        out.append(res)
    return out


def current_check(rec, polls):
    """VHS current_index/ledger_hash of each validator vs the node's record of that validation."""
    tally = {
        "consistent": 0,
        "hash_not_validated": 0,
        "not_seen_before_record": 0,
        "not_seen": 0,
        "hash_differs": 0,
        "no_current_index": 0,
    }
    lags = []
    first_li = min(rec["ledgers"]) if rec["ledgers"] else None
    for _n, t0, _, vals, _, _ in polls:
        if vals is None:
            continue
        for v in vals:
            if v.get("current_index") is None or not v.get("ledger_hash"):
                tally["no_current_index"] += 1
                continue
            li, h = int(v["current_index"]), v["ledger_hash"][:16]
            mine = rec["vals"].get(v["signing_key"], {})
            got = mine.get(h)
            if got is None:
                same_idx = [x for x, (i2, _) in mine.items() if i2 == li]
                if same_idx:
                    tally["hash_differs"] += 1
                elif first_li is None or li < first_li:
                    tally["not_seen_before_record"] += 1
                else:
                    tally["not_seen"] += 1
                continue
            lv = rec["ledgers"].get(li)
            if lv is not None and lv[0][:16] == h:
                tally["consistent"] += 1
                lags.append(round(t0 - got[1], 3))
            else:
                tally["hash_not_validated"] += 1
    return tally, lags


def sensitivity(rec, polls, vls):
    return {a: counts(analyse(rec, polls, vls, allow=a)["rows"]) for a in SENSITIVITY_S}


def per_validator(rows):
    out = {}
    for r in rows:
        e = out.setdefault(
            r["key"],
            {"key": r["key"], "domain": r["domain"] or "", **{k: 0 for k in CLASSES}, "max_abs_dmissed": 0},
        )
        e[r["cls"]] += 1
        if r["cls"] != "not-observed" and r["our_missed"] is not None and r["vhs_missed"] is not None:
            e["max_abs_dmissed"] = max(e["max_abs_dmissed"], abs(r["our_missed"] - r["vhs_missed"]))
    return [out[k] for k in sorted(out)]


def write_csv(path, rows, fields):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    with open(path, "w") as fh:
        fh.write(buf.getvalue())


def derivations(res, seed_text, k=5):
    """k seeded random classified rows with everything needed to re-derive them by hand."""
    cand = [(r["poll"], r["key"]) for r in res["rows"] if r["c"] is not None]
    pick = set(L.seeded_sample(cand, k, seed_text))
    rows = res["chain"][1]
    out = []
    for r in res["rows"]:
        if (r["poll"], r["key"]) not in pick:
            continue
        i, j = L.bucket(res["chain"], r["c"])
        out.append(
            {
                "poll": r["poll"],
                "key": r["key"],
                "sk": r["sk"],
                "c": r["c"],
                "range": res["ranges"][r["poll"]],
                "first_li": rows[i][1] if j > i else None,
                "last_li": rows[j - 1][1] if j > i else None,
                "total": j - i,
                "missed": r["our_missed"],
                "miss": r["miss"],
                "vhs_missed": r["vhs_missed"],
                "vhs_total": r["vhs_total"],
                "cls": r["cls"],
                "lo": r["lo"],
                "hi": r["hi"],
            }
        )
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True)
    p.add_argument("--report", required=True)
    p.add_argument("--out", default=None, help="directory for rows.csv, validators.csv, results.json")
    p.add_argument("--chart", default=None)
    a = p.parse_args(argv)
    rp = record_path(a.data)
    rec = L.load(rp)
    polls = load_polls(rec, a.data)
    vls = load_vls(rec, a.data)
    res = analyse(rec, polls, vls)
    out = a.out or os.path.dirname(os.path.abspath(a.report))
    os.makedirs(out, exist_ok=True)
    import report_vhsaudit as R

    seed = sha256_file(rp)
    ctx = {
        "record": os.path.basename(rp),
        "record_sha256": seed,
        "polls": polls,
        "res": res,
        "counts": counts(res["rows"]),
        "sens": sensitivity(rec, polls, vls),
        "unl": unl_check(polls, vls),
        "signing": signing_check(rec, polls),
        "current": current_check(rec, polls),
        "perval": per_validator(res["rows"]),
        "deriv": derivations(res, seed),
        "rec": rec,
        "vls": vls,
    }
    write_csv(
        os.path.join(out, "rows.csv"),
        res["rows"],
        [
            "poll",
            "key",
            "domain",
            "vhs_total",
            "vhs_missed",
            "vhs_score",
            "our_total",
            "our_missed",
            "lo",
            "hi",
            "cls",
            "why",
        ],
    )
    write_csv(
        os.path.join(out, "validators.csv"), ctx["perval"], ["key", "domain", *CLASSES, "max_abs_dmissed"]
    )
    with open(os.path.join(out, "results.json"), "w") as fh:
        json.dump(R.results(ctx), fh, indent=1, sort_keys=True)
        fh.write("\n")
    with open(a.report, "w") as fh:
        fh.write(R.markdown(ctx))
    if a.chart:
        R.chart(ctx, a.chart)
    ok = R.verdict(ctx)
    print(f"RESULT: {'PASS' if ok else 'FAIL'} rows={len(res['rows'])} {ctx['counts']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
