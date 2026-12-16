"""Self-test for mutants.py: every mutant's old text occurs once in the head monitor script, the new
text differs, and the mutated script still compiles.

Usage: python3 -I -B tests/test_mutants.py <head tree>
"""

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
mod = runpy.run_path(str(HERE / "mutants.py"))
script = Path(sys.argv[1]) / "scripts" / "testnet-monitor-snapshot"
text = script.read_text(encoding="utf-8")
bad = 0
for mid, old, new, _ in mod["MUTANTS"]:
    n = text.count(old)
    mutated = text.replace(old, new)
    try:
        compile(mutated, str(script), "exec")
        compiled = True
    except SyntaxError:
        compiled = False
    ok = n == 1 and old != new and compiled
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {mid} occurrences={n} differs={old != new} compiles={compiled}")
print(f"selftest bad={bad}")
sys.exit(1 if bad else 0)
