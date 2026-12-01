#!/usr/bin/env python3
"""Controlled mutation check for memattr/ (statistics, epoch splitting, warm-up, classification
thresholds and rule order, object bounds, sample parsing).

Each mutant puts one broken line into a temporary copy of the repo and runs tests/test_memattr.py
(real history/live fixtures in tests/fixtures/memattr/). Verdicts:
  CAUGHT       pytest exit 1 with at least one failed test (the summary line says "failed")
  TIMEOUT      the suite hung past --timeout; the whole process group is killed (counts as caught)
  SURVIVED     the suite passed with the mutant in place
  BROKEN       any other outcome (collection/import error, usage error): counts as a failure
  NOT APPLIED  the mutant's text does not occur exactly once (counts as a failure)

The control (unmutated code) runs from a copy made the same way and in the same place as the
mutants. Every CAUGHT line ends with the kill reason: the first failing test names.
(Harness copied from roundtime/mutants_roundtime.py; the mutant table and the test list differ.)

Usage: .venv/bin/python memattr/mutants_memattr.py [--timeout 120] [--only S1]
       (from the repo root; exit 0 = control passed and every mutant caught)
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

AN = "memattr/analyze_memattr.py"
MUTANTS = [
    # statistics
    (
        "S1 theil-sen: even count takes the upper middle only",
        AN,
        "(slopes[m // 2 - 1] + slopes[m // 2]) / 2",
        "slopes[m // 2]",
    ),
    ("S2 thin: drops the first point", AN, "    return points[::k]\n", "    return points[k - 1 :: k]\n"),
    ("S3 thin: bound 4000", AN, "THIN_MAX = 400\n", "THIN_MAX = 4000\n"),
    ("S4 ranks: ties not averaged", AN, "        avg = (i + j) / 2 + 1\n", "        avg = i + 1\n"),
    (
        "S5 spearman: no constant-series guard",
        AN,
        "    if not va or not vb:\n",
        "    if not va and not vb:\n",
    ),
    # epochs
    ("E1 restart jitter 60 s", AN, "RESTART_JITTER_S = 600\n", "RESTART_JITTER_S = 60\n"),
    ("E2 drop rule 20 %", AN, "DROP_FRACTION = 0.30\n", "DROP_FRACTION = 0.20\n"),
    (
        "E3 drop rule also where uptime exists",
        AN,
        "if b not in uptime and current[a] > 0",
        "if current[a] > 0",
    ),
    ("E4 warm-up 1 h", AN, "WARMUP_S = 6 * 3600\n", "WARMUP_S = 1 * 3600\n"),
    # classification
    ("C1 no-growth threshold 0.24", AN, "NO_GROWTH_MIB_DAY = 24.0\n", "NO_GROWTH_MIB_DAY = 0.24\n"),
    (
        "C2 FILE/KERNEL boundary exclusive",
        AN,
        'res["FK"] >= FK_SHARE * res["G"]',
        'res["FK"] > FK_SHARE * res["G"]',
    ),
    ("C3 tracked share 1.5", AN, "TRACKED_SHARE = 0.5\n", "TRACKED_SHARE = 1.5\n"),
    (
        "C4 tracked without the rho condition",
        AN,
        'and res["rho"] is not None and res["rho"] >= TRACKED_RHO:',
        ":",
    ),
    ("C5 history minimum 143", AN, "MIN_N_HISTORY = 144\n", "MIN_N_HISTORY = 143\n"),
    (
        "C6 T_hi from lower bounds",
        AN,
        "hi = tracked_series(objects, ts_fit, 1)",
        "hi = tracked_series(objects, ts_fit, 0)",
    ),
    ("C7 no object-count guard", AN, "    if len(aligned) < min_n:\n", "    if False:\n"),
    # bounds and parsing
    ("B1 ST fields at the default bound", AN, "        return (16, 128)\n", "        return OTHER_BOUNDS\n"),
    ("P1 smaps/status kB not scaled", AN, "int(m2.group(2)) * 1024", "int(m2.group(2)) * 1"),
]
TESTS = ["tests/test_memattr.py"]
IGNORE = shutil.ignore_patterns(".venv", ".git", "data", "__pycache__", "logs", ".ruff_cache", "*.png")


def pytest(root, timeout):
    """(verdict-input, summary line). Kills the whole process group on timeout."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS],
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return "timeout", f"tests did not finish in {timeout} s"
    lines = out.strip().splitlines() or ["?"]
    failed = [ln.split()[1].split("::")[-1] for ln in lines if ln.startswith("FAILED ")]
    last = lines[-1] + (" | killed by: " + ", ".join(failed[:3]) if failed else "")
    return proc.returncode, last


def verdict(rc, last):
    if rc == "timeout":
        return "TIMEOUT"
    if rc == 0:
        return "SURVIVED"
    if rc == 1 and " failed" in last:
        return "CAUGHT"
    return "BROKEN"


def copy_repo(src, tmp):
    root = Path(tmp) / "repo"
    shutil.copytree(src, root, ignore=IGNORE)
    return root


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--only", default=None, help="run only this mutant id (e.g. I1)")
    a = p.parse_args(argv)
    src = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        rc, last = pytest(copy_repo(src, tmp), a.timeout)
    print(f"CONTROL unmutated copy: rc={rc} {last}", flush=True)
    if rc != 0 or " passed" not in last:
        print("RESULT: FAIL control did not pass")
        return 1
    todo = [m for m in MUTANTS if a.only is None or m[0].split()[0] == a.only]
    counts = {}
    for name, path, old, new in todo:
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_repo(src, tmp)
            f = root / path
            text = f.read_text()
            if text.count(old) != 1:
                v, last = "NOT APPLIED", f"count {text.count(old)}"
            else:
                f.write_text(text.replace(old, new))
                rc, last = pytest(root, a.timeout)
                v = verdict(rc, last)
        counts[v] = counts.get(v, 0) + 1
        print(f"{v} {name}: {last} ({time.monotonic() - t0:.1f}s)", flush=True)
    caught = counts.get("CAUGHT", 0) + counts.get("TIMEOUT", 0)
    bad = len(todo) - caught
    print(f"MUTANTS {len(todo)} caught={caught} " + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"RESULT: {'PASS' if bad == 0 else 'FAIL'} ({bad} not caught)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
