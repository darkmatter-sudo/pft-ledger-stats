#!/usr/bin/env python3
"""Controlled mutation check for roundtime/ (interval math, percentiles, thresholds, hash
mismatches, gaps, mean-span tolerance, lc association, collector guards).

Each mutant puts one broken line into a temporary copy of the repo and runs tests/test_roundtime.py
(real two-host records in tests/fixtures/roundtime/). Verdicts:
  CAUGHT       pytest exit 1 with at least one failed test (the summary line says "failed")
  TIMEOUT      the suite hung past --timeout; the whole process group is killed (counts as caught)
  SURVIVED     the suite passed with the mutant in place
  BROKEN       any other outcome (collection/import error, usage error): counts as a failure
  NOT APPLIED  the mutant's text does not occur exactly once (counts as a failure)

The control (unmutated code) runs from a copy made the same way and in the same place as the
mutants. Every CAUGHT line ends with the kill reason: the first failing test names.
(Harness copied from skiplist/mutants_skiplist.py; the mutant table, the test list and the kill
reasons differ.)

Usage: .venv/bin/python roundtime/mutants_roundtime.py [--timeout 120] [--only I1]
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

LIB, AN, CO = "roundtime/lib_roundtime.py", "roundtime/analyze_roundtime.py", "roundtime/collect_roundtime.py"
MUTANTS = [
    # interval math
    (
        "I1 interval: dm from UTC clock, not monotonic",
        LIB,
        '"dm": e["m"] - p["m"]',
        '"dm": e["t"] - p["t"] + 0.001',
    ),
    ("I2 interval: dm sign flipped", LIB, '"dm": e["m"] - p["m"]', '"dm": p["m"] - e["m"]'),
    (
        "I3 interval: spans connections",
        LIB,
        'if p is not None and (p["s"], p["c"]) == (e["s"], e["c"]):',
        "if p is not None:",
    ),
    (
        "I4 interval: spans sessions",
        LIB,
        'if p is not None and (p["s"], p["c"]) == (e["s"], e["c"]):',
        'if p is not None and p["c"] == e["c"]:',
    ),
    (
        "I5 interval: duplicate ledger overwrites",
        LIB,
        '            if e["li"] in ledgers:\n',
        "            if False:\n",
    ),
    (
        "I6 interval: missing count off by one",
        LIB,
        "missing = (order[-1] - order[0] + 1 - len(order))",
        "missing = (order[-1] - order[0] - len(order))",
    ),
    # percentiles
    (
        "P1 percentile: rank rounds down",
        LIB,
        "k = max(1, (p * len(v) + 99) // 100)",
        "k = max(1, (p * len(v)) // 100)",
    ),
    ("P2 percentile: unsorted input", LIB, "    v = sorted(values)\n", "    v = list(values)\n"),
    ("P3 percentile: off-by-one index", LIB, "    return v[k - 1]\n", "    return v[min(k, len(v) - 1)]\n"),
    (
        "P4 pearson: no constant-series guard",
        LIB,
        "    if sxx == 0 or syy == 0:\n        return None\n",
        "    if sxx == 0 and syy == 0:\n        return None\n",
    ),
    # thresholds
    (
        "T1 slow: strict > threshold",
        LIB,
        'slow = [i for i in hv["intervals"] if i["dm"] >= thr]',
        'slow = [i for i in hv["intervals"] if i["dm"] > thr]',
    ),
    ("T2 slow: factor 2", LIB, "SLOW_FACTOR = 1.5\n", "SLOW_FACTOR = 2.0\n"),
    (
        "T3 slow: threshold from mean",
        LIB,
        "thr = SLOW_FACTOR * percentile(dms, 50)",
        "thr = SLOW_FACTOR * mean(dms)",
    ),
    ("T4 slow: absolute counts strict", LIB, "sum(1 for d in dms if d >= t)", "sum(1 for d in dms if d > t)"),
    (
        "T5 corr: slow/rest split swapped",
        LIB,
        'rest = [(i, s) for i, s in pairs if i["li"] not in slow_set]',
        'rest = [(i, s) for i, s in pairs if i["li"] in slow_set]',
    ),
    # hash mismatches
    (
        "H1 hash: never compared",
        LIB,
        'mism = [li for li in both if la[li]["lh"].upper() != lb[li]["lh"].upper()]',
        "mism = []",
    ),
    (
        "H2 hash: case-sensitive compare",
        LIB,
        'mism = [li for li in both if la[li]["lh"].upper() != lb[li]["lh"].upper()]',
        'mism = [li for li in both if la[li]["lh"] != lb[li]["lh"]]',
    ),
    ("H3 hash: mismatch not a problem", AN, '    if x["mismatch"]:\n', "    if False:\n"),
    (
        "H4 hash: DISAGREE lines not listed",
        AN,
        '        out.append(f"- DISAGREE ledger {li}")',
        "        pass",
    ),
    # gaps / coverage
    (
        "G1 gap: same-connection skip labelled reconnect",
        CO,
        'reason = "stream_skip" if self.c_seen else self.jump',
        "reason = self.jump",
    ),
    (
        "G2 gap: skip not recorded",
        CO,
        "        if self.prev_li is not None and li > self.prev_li + 1:\n",
        "        if False:\n",
    ),
    (
        "G3 gap: older/duplicate ledger accepted",
        CO,
        "        if self.prev_li is not None and li <= self.prev_li:\n",
        "        if False:\n",
    ),
    (
        "G4 gap: restart labelled reconnect",
        CO,
        'self.jump = "restart" if self.c == 1 and self.resumed else "reconnect"',
        'self.jump = "reconnect"',
    ),
    (
        "G5 coverage: neither = missing on either host",
        LIB,
        "[x for x in range(lo, hi + 1) if x not in la and x not in lb]",
        "[x for x in range(lo, hi + 1) if x not in la or x not in lb]",
    ),
    (
        "G6 coverage: only-one outside overlap kept",
        LIB,
        "(lambda xs: [x for x in xs if lo <= x <= hi])",
        "(lambda xs: list(xs))",
    ),
    (
        "G7 report: gaps not listed",
        AN,
        "                out.append(f\"- {s['host']} gaps {k}: {v['ranges']} range(s), {v['ledgers']} ledger(s)\")",
        "                pass",
    ),
    # tolerance
    (
        "S1 span: tolerance ignores resolution",
        LIB,
        "        tol = res + SPAN_SLACK_S\n",
        "        tol = 10 + SPAN_SLACK_S\n",
    ),
    ("S2 span: one-sided check", LIB, '"ok": abs(span_m - span_ct) <= tol', '"ok": span_m - span_ct <= tol'),
    (
        "S3 span: strict <",
        LIB,
        '"ok": abs(span_m - span_ct) <= tol',
        '"ok": abs(span_m - span_ct) < tol - 0.005',
    ),
    ("S4 span: failure not a problem", AN, "        if bad:\n", "        if False:\n"),
    ("S5 span: slack 20 s", LIB, "SPAN_SLACK_S = 2.0", "SPAN_SLACK_S = 20.0"),
    # lc association and collector guards
    ("A1 assoc: flag trusted alone", LIB, 'if e["assoc"] and e["lcl"] == e["after"]:', 'if e["assoc"]:'),
    ("A2 assoc: collector marks every sample", CO, '"assoc": lcl == after,', '"assoc": True,'),
    ("A3 assoc: superseded sample not counted", CO, "            self.skipped += 1\n", "            pass\n"),
    ("C1 collector: allowlist off", CO, "        if cmd not in ALLOWED_COMMANDS:\n", "        if False:\n"),
    (
        "C2 collector: limiter never waits",
        CO,
        "        return max(0.0, self.last + self.gap - self.clock())",
        "        return 0.0",
    ),
    ("C3 collector: 0.5 s gap", CO, "MIN_GAP_S = 1.0\n", "MIN_GAP_S = 0.5\n"),
    (
        "C4 collector: torn tail kept",
        CO,
        '        if data.endswith(b"\\n"):\n            return 0\n',
        "        return 0\n",
    ),
    (
        "C5 collector: resume moves the window end",
        CO,
        '                end = o["end"] if end is None else end',
        '                end = o["end"]',
    ),
    ("C6 collector: --hours 0 accepted", CO, "    if a.hours <= 0:\n", "    if a.hours < 0:\n"),
    (
        "R1 report: inputs named by full path",
        AN,
        '{"name": os.path.basename(p), "sha256"',
        '{"name": p, "sha256"',
    ),
    (
        "R2 report: script dir not on sys.path (-I)",
        AN,
        "sys.path.insert(0, HERE)  # python3 -I",
        "sys.path.insert(0, HERE + '/x')  # python3 -I",
    ),
]
TESTS = ["tests/test_roundtime.py"]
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
