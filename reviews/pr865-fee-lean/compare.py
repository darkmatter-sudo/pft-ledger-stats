#!/usr/bin/env python3
"""Compare Rust and Lean-model outputs row by row. Usage: compare.py INPUTS RUST_OUT LEAN_OUT MISMATCHES NONE_EDGES

Expected Rust value = the model's number when it fits in u64, else None (null). For minimum_fee_v1 the Rust also
returns None when canonical_state_bytes overflows; such rows are listed as None-edges with the model's fee.
"""
import json
import sys
from collections import Counter

U64 = 2**64 - 1
PAIRS = [("minimum_fee_v1", "minimumFee"), ("tx_proof_units_v1", "txProofUnits"),
         ("canonical_state_bytes", "canonicalStateBytes")]


def load(path):
    return [json.loads(line) for line in open(path)]


def main():
    inputs, rust, lean = (load(p) for p in sys.argv[1:4])
    assert len(inputs) == len(rust) == len(lean), (len(inputs), len(rust), len(lean))
    mism, edges = open(sys.argv[4], "w"), open(sys.argv[5], "w")
    n_mism, n_edge, fams, schemes, kinds = 0, Counter(), set(), set(), Counter()
    for i, r, l in zip(inputs, rust, lean):
        assert i["id"] == r["id"] == l["id"]
        fams.add(i["family"]); schemes.add(i["sig_scheme"]); kinds[i["case"].split(":")[0]] += 1
        state_ok = l["canonicalStateBytes"] <= U64
        for rk, lk in PAIRS:
            model = l[lk]
            expect = model if model <= U64 else None
            # The theorem minimum_fee_v1_exact: None exactly when state bytes OR the fee pass u64::MAX.
            if rk == "minimum_fee_v1" and not state_ok:
                expect = None
            if r[rk] != expect:
                n_mism += 1
                mism.write(json.dumps({"id": i["id"], "fn": rk, "rust": r[rk], "model": model, "expected": expect}) + "\n")
            if r[rk] is None:
                why = "model>u64" if model > U64 else "state_bytes>u64, model fee fits u64"
                n_edge[(rk, i["family"], why)] += 1
                edges.write(json.dumps({"id": i["id"], "fn": rk, "family": i["family"], "rust": None, "model": model,
                                        "model_state_bytes": l["canonicalStateBytes"], "why": why}) + "\n")
    print(f"inputs={len(inputs)} families={len(fams)} schemes={len(schemes)} cases={dict(kinds)}")
    print(f"comparisons={3 * len(inputs)} mismatches={n_mism}")
    for (fn, fam, why), c in sorted(n_edge.items()):
        print(f"NONE_EDGE fn={fn} family={fam} why={why!r} rows={c}")
    return 1 if n_mism else 0


if __name__ == "__main__":
    sys.exit(main())
