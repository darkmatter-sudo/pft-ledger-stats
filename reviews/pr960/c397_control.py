#!/usr/bin/env python3
"""Targeted mutated-copy controls for claim C397 (doc:56, fault_max_flood_20tps Listed/Ratified "2 / 2").

Usage: c397_control.py <json dir> <evidence doc> <pr962 body>
Runs rederive.run_all on the real data and on three mutated in-memory copies of fault_max_flood_20tps.json:
  M0 none                                   -> C397 MISMATCH, derived 1 (baseline)
  M1 validator-4 cobalt_ratified_slots 1->2 -> C397 MATCH, derived 2   (the honest minimum is what moves it)
  M2 validator-5 cobalt_ratified_slots 0->7 -> C397 MISMATCH, derived 1 (the faulty validator-5 is excluded)
  M3 validator-3 cobalt_ratified_slots 2->0 -> C397 MISMATCH, derived 0 (min, not mean/median/mode)
Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0. Stdlib only.
"""

import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rederive  # noqa: E402

SCEN = "fault_max_flood_20tps"
CASES = [
    ("M0", None, None, "MISMATCH", "1"),
    ("M1", 4, 2, "MATCH", "2"),
    ("M2", 5, 7, "MISMATCH", "1"),
    ("M3", 3, 0, "MISMATCH", "0"),
]


def c397(D, doc, pr):
    rows, fails = rederive.run_all(D, doc, pr)
    r = [x for x in rows if x["id"] == "C397"]
    return (r[0] if len(r) == 1 else None), fails


def main(argv):
    if len(argv) != 4:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    D = rederive.load_dir(argv[1])
    doc, pr = rederive.read_lines(argv[2]), rederive.read_lines(argv[3])
    print(f"fault_mode={D[SCEN]['fault_mode']!r}")
    fails = 0
    for name, idx, new, want_cls, want_derived in CASES:
        D2 = copy.deepcopy(D)
        if idx is not None:
            D2[SCEN]["validators"][idx]["cobalt_ratified_slots"] = new
        xs = [v["cobalt_ratified_slots"] for v in D2[SCEN]["validators"]]
        r, hf = c397(D2, doc, pr)
        if r is None or hf:
            print(f"CHECK FAIL {name}: C397 row not found or harness failures {hf}")
            fails += 1
            continue
        print(
            f"{name} ratified per validator {xs}: C397 doc:{r['line']} printed {r['doc']}"
            f" derived {r['derived']} cls {r['cls']} path {r['path']}"
        )
        ok = r["cls"] == want_cls and r["derived"] == want_derived and r["item"] == "ratified"
        print(("CHECK ok   " if ok else "CHECK FAIL ") + f"{name} C397 = {want_cls} derived {want_derived}")
        fails += 0 if ok else 1
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
