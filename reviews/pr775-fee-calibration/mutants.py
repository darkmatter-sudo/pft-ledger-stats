#!/usr/bin/env python3
"""Hand-made corruptions of the PR #775 inputs; each must make check.py fail on the intended check.

Usage: mutants.py <clean tree> <scratch dir>
For every mutant: copy the clean tree, replace one exact string (it must occur exactly once), run
check.py on the copy, and compare with the clean run. A mutant is KILLED when check.py exits 1 AND at
least one line matching the mutant's `expect` pattern turned MISMATCH/FAIL. Prints one MUTANT line per
mutant with every check line that flipped, and ends with "MUTANTS killed=K/N".
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
J = "benchmarks/fee-sizing/provisional-shapes-20261215.jsonl"
DOC = "docs/status/fee-schedule-v1-provisional-measurements-20261215.md"
SPEC = "docs/specs/fee-schedule-v1.md"

# id, file, old, new, expect (regex over flipped lines), description
MUTANTS = [
    ("M1", J, "[1452457,1452637,", "[1452637,1452457,", r"^STRUCT fastpay_certificate .* sorted_ns non-decreasing",
     "swap the two smallest wall-clock samples of fastpay_certificate (unsorted series, p50/p95 unchanged)"),
    ("M2", J, '"cpu_p50_ms":226.117622', '"cpu_p50_ms":226.117623', r"^PCT +orchard_8 cpu_p50_ms",
     "orchard_8 reported CPU p50 off by 1 ns"),
    ("M3", J, ',257006787,', ',', r"^STRUCT orchard_8 .* cpu_sorted_ns: 39 ",
     "drop one CPU sample (rank 38 value) from orchard_8"),
    ("M4", "benchmarks/fee-sizing/measure.rs", "(percent * SAMPLES).div_ceil(100) - 1", "(percent * SAMPLES) / 100",
     r"^DEF +nearest-rank index", "percentile index without ceil/-1 (rank 21/39 instead of 20/38)"),
    ("M5", "crates/types/src/core_chain.rs", "FEE_V1_FASTPAY_VOTE_VERIFY_FEE_ATOMS: u64 = 16;",
     "FEE_V1_FASTPAY_VOTE_VERIFY_FEE_ATOMS: u64 = 15;", r"^CONST +FASTPAY_VOTE_VERIFY_FEE_ATOMS ",
     "Rust per-vote fee 16 -> 15 (spec and Lean unchanged)"),
    ("M6", "formal/lean/fee-schedule-v1/FeeScheduleV1/Schedule.lean", "| .fastPayUnwrap => 41472",
     "| .fastPayUnwrap => 41216", r"^STATEB +fastPayUnwrap ", "Lean canonical unwrap state bytes 41,472 -> 41,216"),
    ("M7", DOC, "| 6.680604 / 6.720884 | 6.674737 / 6.715158 | 38 | 565 | 667 |",
     "| 6.680604 / 6.720884 | 6.674737 / 6.715158 | 38 | 565 | 666 |", r"^FLOOR +fastpay_certificate_compact_17 calibrated v1",
     "report table: Active cert 17/25 calibrated floor 667 -> 666"),
    ("M8", J, '"payload_bytes":178635', '"payload_bytes":178700', r"^FLOOR +fastpay_certificate_compact_17 payload",
     "JSONL payload of the 17-vote certificate 178,635 -> 178,700 B (byte fee 349 -> 350)"),
    ("M9", SPEC, "`626 × 22 = 13,772`", "`625 × 22 = 13,750`", r"^CLAIM +H41 ",
     "spec 2-action native target 626 x 22 = 13,772 -> 625 x 22 = 13,750"),
    ("M10", DOC, "Adding 12 active votes costs 111,662 B", "Adding 12 active votes costs 111,626 B", r"^CLAIM +H06 ",
     "report: 12-vote growth 111,662 -> 111,626 B"),
    ("M11", "formal/lean/fee-schedule-v1/FeeScheduleV1/Types.lean", "orchardBundleProofMinFee := 14000",
     "orchardBundleProofMinFee := 13000", r"^CONST +ORCHARD_BUNDLE_PROOF_MIN_FEE_ATOMS ",
     "Lean bundle minimum 14,000 -> 13,000 (also moves the 1/2-action floors)"),
    ("M12", J, '"cpu_p95_ms":876.249625', '"cpu_p95_ms":876.249626', r"^PCT +asset_orchard_primary_redeem cpu_p95_ms",
     "redeem reported CPU p95 off by 1 ns (feeds the 79,005 / 82,383 / 82,390 claims)"),
]


def run(tree):
    p = subprocess.run([sys.executable, "-I", "-B", str(HERE / "check.py"), str(tree)], capture_output=True, text=True)
    return p.returncode, p.stdout.splitlines()


def verdicts(out):
    """The check lines of a check.py run (STRUCT/DEF/PCT/FLOOR/CLAIM/CONST/STATEB)."""
    return [ln for ln in out if re.match(r"^(STRUCT|DEF|PCT|FLOOR|CLAIM|CONST|STATEB) ", ln)]


def bad(line):
    return line.endswith(" MISMATCH") or line.endswith(" FAIL")


def main():
    if len(sys.argv) != 3:
        print("usage: mutants.py <clean tree> <scratch dir>", file=sys.stderr)
        return 2
    clean, scratch = Path(sys.argv[1]), Path(sys.argv[2])
    rc0, out0 = run(clean)
    base = verdicts(out0)
    print(f"clean run: exit {rc0}, {len(base)} check lines, {sum(map(bad, base))} MISMATCH/FAIL")
    if rc0 != 0:
        print("MUTANTS clean run is not green")
        return 1
    killed = 0
    for mid, rel, old, new, expect, desc in MUTANTS:
        tree = scratch / mid
        shutil.copytree(clean, tree)
        f = tree / rel
        text = f.read_text(encoding="utf-8")
        n = text.count(old)
        if n != 1:
            print(f"MUTANT {mid} SETUP-ERROR '{old}' occurs {n} times in {rel}")
            continue
        f.write_text(text.replace(old, new), encoding="utf-8")
        rc, out = run(tree)
        lines = verdicts(out)
        flipped = [ln for ln in lines if bad(ln)]
        hit = [ln for ln in flipped if re.search(expect, ln)]
        ok = rc == 1 and bool(hit)
        killed += ok
        result = [ln for ln in out if ln.startswith("RESULT")]
        print(f"MUTANT {mid} {'KILLED' if ok else 'SURVIVED'} exit={rc} flipped={len(flipped)} {desc}")
        print(f"  edit {rel}: '{old}' -> '{new}'")
        print(f"  expect /{expect}/ matched {len(hit)} line(s); {result[0] if result else 'no RESULT line'}")
        for ln in flipped:
            print(f"  flipped: {ln}")
        shutil.rmtree(tree)
    print(f"MUTANTS killed={killed}/{len(MUTANTS)}")
    return 0 if killed == len(MUTANTS) else 1


if __name__ == "__main__":
    sys.exit(main())
