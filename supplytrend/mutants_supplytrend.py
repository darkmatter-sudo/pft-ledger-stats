#!/usr/bin/env python3
"""Controlled mutation check for supplytrend/ (lib, inventory, verify, analyze).

Each mutant puts one broken line into a temporary copy of the repo and runs tests/test_supplytrend.py.
Verdicts:
  CAUGHT       pytest exit 1, a "N failed" summary AND at least one FAILED line; the failing test
               names are printed, so a kill by an unrelated test is visible
  TIMEOUT      the suite hung past --timeout; the whole process group is killed (counts as caught)
  SURVIVED     the suite passed with the mutant in place
  BROKEN       any other outcome (collection/import error, usage error): counts as a failure
  NOT APPLIED  the mutant's text does not occur exactly once (counts as a failure)

The control (unmutated code) runs first from a copy made the same way and in the same place as the
mutants and must pass. Every copy gets its own temporary directory; the repo's top-level raw data/
is left out, the committed binary fixture tests/fixtures/dirgraph/8733429 is kept. (Engine copied
from statehash/mutants_statehash.py.)

Usage: python3 supplytrend/mutants_supplytrend.py [--timeout 120] [--only S1]
       (from the repo root; exit 0 = control passed and every mutant caught)
"""

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LIB = "supplytrend/lib_supplytrend.py"
INV = "supplytrend/inventory_supplytrend.py"
VER = "supplytrend/verify_supplytrend.py"
ANA = "supplytrend/analyze_supplytrend.py"

MUTANTS = [
    (
        "S1 supply sum omits escrow",
        LIB,
        "        return self.account_sum + self.escrow + self.paychan\n",
        "        return self.account_sum + self.paychan\n",
    ),
    (
        "S2 channel holds Amount, not Amount - Balance",
        LIB,
        ' - _int(r.get("Balance", "0"), "PayChannel.Balance")',
        "",
    ),
    (
        "S3 native amount keeps the sign bit",
        LIB,
        "    return v & ((1 << 62) - 1)\n",
        "    return v\n",
    ),
    (
        "M1 reserve not capped at the balance",
        LIB,
        "    locked = sum(min(b, base + inc * oc) for _, b, oc in h.accounts)\n",
        "    locked = sum(base + inc * oc for _, b, oc in h.accounts)\n",
    ),
    (
        "M2 Gini rank off by one",
        LIB,
        "    weighted = sum((i + 1) * v for i, v in enumerate(sorted_vals))\n",
        "    weighted = sum(i * v for i, v in enumerate(sorted_vals))\n",
    ),
    (
        "M3 top-N share from the smallest accounts",
        LIB,
        "    desc = bals[::-1]\n",
        "    desc = bals\n",
    ),
    (
        "M4 band lower edge exclusive",
        LIB,
        "        sel = [b for b in bals if b >= lo * DROPS and (hi is None or b < hi * DROPS)]\n",
        "        sel = [b for b in bals if b > lo * DROPS and (hi is None or b < hi * DROPS)]\n",
    ),
    (
        "M5 created/deleted accounts swapped",
        LIB,
        "    created = sorted(set(ca) - set(pa))\n",
        "    created = sorted(set(pa) - set(ca))\n",
    ),
    (
        "V1 header check ignores disagreeing records",
        VER,
        "bool(agree) and not disagree,",
        "bool(agree),",
    ),
    (
        "V2 header records compare ledger_hash only",
        VER,
        '("ledger_hash", "total_coins", "close_time_iso") if k in rec',
        '("ledger_hash",) if k in rec',
    ),
    (
        "V3 SHAMap root check always ok",
        VER,
        '("shamap_root", root == e["account_hash"],',
        '("shamap_root", True,',
    ),
    (
        "I1 conflict check ignores content",
        INV,
        "        if len(keys) > 1 or not same_content:\n",
        "        if len(keys) > 1:\n",
    ),
    (
        "A1 analyzer keeps excluded snapshots",
        ANA,
        '        if status[e["ledger_index"]]["status"] != "VERIFIED":\n',
        '        if status[e["ledger_index"]]["status"] == "SKIP":\n',
    ),
]

TESTS = ["tests/test_supplytrend.py"]
SKIP_NAMES = {".venv", ".git", "__pycache__", "logs", ".ruff_cache", "charts", ".pytest_cache"}


def ignore(src_root):
    """copytree filter: SKIP_NAMES and *.png everywhere, `data` only at the repo root (raw, private)."""
    top = os.path.abspath(src_root)

    def fn(d, names):
        out = {n for n in names if n in SKIP_NAMES or n.endswith(".png")}
        if os.path.abspath(d) == top and "data" in names:
            out.add("data")
        return out

    return fn


def pytest(root, timeout):
    """(rc or 'timeout', summary line, failed test names). Kills the whole process group on timeout."""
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
        return "timeout", f"tests did not finish in {timeout} s", []
    last = (out.strip().splitlines() or ["?"])[-1]
    failed = sorted(set(re.findall(r"^FAILED (\S+?)(?: - |$)", out, re.M)))
    return proc.returncode, last, failed


def verdict(rc, last, failed):
    if rc == "timeout":
        return "TIMEOUT"
    if rc == 0:
        return "SURVIVED"
    if rc == 1 and re.search(r"\b\d+ failed\b", last) and failed:
        return "CAUGHT"
    return "BROKEN"


def copy_repo(src, tmp):
    root = Path(tmp) / "repo"
    shutil.copytree(src, root, ignore=ignore(src))
    return root


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--only", default=None, help="run only this mutant id (e.g. S1)")
    a = p.parse_args(argv)
    src = Path.cwd()
    print(f"TESTS {' '.join(TESTS)}", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = copy_repo(src, tmp)
        has_fix = (root / "tests" / "fixtures" / "dirgraph" / "8733429" / "state.jsonl.gz").exists()
        rc, last, failed = pytest(root, a.timeout)
    print(f"CONTROL unmutated copy: rc={rc} {last} binary_fixture_copied={has_fix}", flush=True)
    if rc != 0 or " passed" not in last or failed or not has_fix:
        print("RESULT: FAIL control did not pass")
        return 1
    todo = [m for m in MUTANTS if a.only is None or m[0].split()[0] == a.only]
    counts = {}
    for name, path, old, new in todo:
        t0 = time.monotonic()
        failed = []
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_repo(src, tmp)
            f = root / path
            text = f.read_text()
            if text.count(old) != 1:
                v, last = "NOT APPLIED", f"count {text.count(old)}"
            else:
                f.write_text(text.replace(old, new))
                rc, last, failed = pytest(root, a.timeout)
                v = verdict(rc, last, failed)
        counts[v] = counts.get(v, 0) + 1
        kills = ", ".join(x.split("::")[-1] for x in failed[:4]) + (" ..." if len(failed) > 4 else "")
        print(f"{v} {name}: {last}{' | ' + kills if kills else ''} ({time.monotonic() - t0:.1f}s)", flush=True)
    caught = counts.get("CAUGHT", 0) + counts.get("TIMEOUT", 0)
    bad = len(todo) - caught
    print(f"MUTANTS {len(todo)} caught={caught} " + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"RESULT: {'PASS' if bad == 0 else 'FAIL'} ({bad} not caught)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
