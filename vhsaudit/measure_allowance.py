#!/usr/bin/env python3
"""vhsaudit allowance measurement: for every poll, the smallest widening of its calculation-time range
(lib_vhsaudit.calc_ranges) for which some calculation time gives a bucket of exactly the VHS `total`
(0 = a time inside the range already does). Bucket size only, no per-validator value. Offline.

  measure_allowance.py DIR        (DIR as for analyze_vhsaudit.py --data)
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script dir
import analyze_vhsaudit as A  # noqa: E402
import lib_vhsaudit as L  # noqa: E402

SEARCH_S = 10.0


def main(argv):
    d = argv[1]
    rec = L.load(A.record_path(d))
    polls = A.load_polls(rec, d)
    chain = L.build_chain(rec)
    ranges, _ = L.calc_ranges([(n, t0, t1, v) for n, t0, t1, v, _, _ in polls])
    need = {}
    for n, _t0, _t1, vals, _status, _reason in polls:
        if vals is None:
            continue
        lo, hi = ranges[n]
        totals = {v["agreement_1h"]["total"] for v in vals}
        if len(totals) != 1:
            raise SystemExit(f"poll {n}: VHS totals differ between validators: {sorted(totals)}")
        total = totals.pop()
        pts = L.breakpoints(chain, lo - SEARCH_S, hi + SEARCH_S)
        best = None
        for a, b in zip(pts, pts[1:], strict=False):
            if b <= a:
                continue
            i, j = L.bucket(chain, (a + b) / 2)
            if j - i != total:
                continue
            dist = 0.0 if (b > lo and a < hi) else (a - hi if a >= hi else lo - b)
            best = dist if best is None else min(best, dist)
        need[n] = best
        if best:
            print(f"poll {n}: range width {hi - lo:.3f} s, VHS total {total}, widening needed {best:.3f} s")
    got = [v for v in need.values() if v is not None]
    print(
        f"polls {len(need)}; no size match within {SEARCH_S:.0f} s: {len(need) - len(got)}; "
        f"exact inside range: {sum(v == 0 for v in got)}; widened: {sum(v > 0 for v in got)}; "
        f"max widening {max(got, default=0):.3f} s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
