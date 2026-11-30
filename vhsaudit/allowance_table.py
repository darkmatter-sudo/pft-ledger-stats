#!/usr/bin/env python3
"""vhsaudit allowance table: per poll, the VHS `total`, our ledger bucket size(s) at 0 s allowance
(every constant piece inside the calculation-time range from lib_vhsaudit.calc_ranges), and the
smallest widening that gives a bucket of exactly the VHS `total`, with the matching piece.
Same search as measure_allowance.py, printed as a table. Offline, read-only.

  allowance_table.py DIR [POLL ...]     (DIR as for analyze_vhsaudit.py --data; default all polls)
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script dir
import analyze_vhsaudit as A  # noqa: E402
import lib_vhsaudit as L  # noqa: E402

SEARCH_S = 10.0


def pieces(chain, lo, hi):
    """(a, b, size) for every constant bucket piece of [lo, hi]."""
    pts = L.breakpoints(chain, lo, hi)
    out = []
    for a, b in zip(pts, pts[1:], strict=False):
        if b > a:
            i, j = L.bucket(chain, (a + b) / 2)
            out.append((a, b, j - i))
    return out


def main(argv):
    d = argv[1]
    want = {int(x) for x in argv[2:]}
    rec = L.load(A.record_path(d))
    polls = A.load_polls(rec, d)
    chain = L.build_chain(rec)
    ranges, _ = L.calc_ranges([(n, t0, t1, v) for n, t0, t1, v, _, _ in polls])
    print(
        "poll\tvhs_total\trange_lo\trange_hi\twidth_s\tbucket_sizes_at_0s\ttotal_at_0s\twidening_s\tmatch_piece"
    )
    for n, _t0, _t1, vals, _status, _reason in polls:
        if vals is None or (want and n not in want):
            continue
        lo, hi = ranges[n]
        totals = {v["agreement_1h"]["total"] for v in vals}
        if len(totals) != 1:
            raise SystemExit(f"poll {n}: VHS totals differ between validators: {sorted(totals)}")
        total = totals.pop()
        inside = sorted({s for _a, _b, s in pieces(chain, lo, hi)})
        best = None
        for a, b, s in pieces(chain, lo - SEARCH_S, hi + SEARCH_S):
            if s != total:
                continue
            dist = 0.0 if (b > lo and a < hi) else (a - hi if a >= hi else lo - b)
            if best is None or dist < best[0]:
                best = (dist, a, b)
        need = "none" if best is None else f"{best[0]:.3f}"
        piece = "-" if best is None else f"[{best[1]:.3f},{best[2]:.3f}]"
        print(
            f"{n}\t{total}\t{lo:.3f}\t{hi:.3f}\t{hi - lo:.3f}\t{','.join(map(str, inside))}\t"
            f"{'yes' if total in inside else 'no'}\t{need}\t{piece}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
