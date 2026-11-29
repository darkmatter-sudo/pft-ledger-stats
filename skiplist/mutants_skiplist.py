#!/usr/bin/env python3
"""Controlled mutation check for skiplist/ (keylets, sequence rules, checks, RPC client, report).

Each mutant puts one broken line into a temporary copy of the repo and runs tests/test_skiplist.py
(real recorded LedgerHashes objects in tests/fixtures/skiplist/record.jsonl). Verdicts:
  CAUGHT       pytest exit 1 with at least one failed test (the summary line says "failed")
  TIMEOUT      the suite hung past --timeout; the whole process group is killed (counts as caught)
  SURVIVED     the suite passed with the mutant in place
  BROKEN       any other outcome (collection/import error, usage error): counts as a failure
  NOT APPLIED  the mutant's text does not occur exactly once (counts as a failure)

The control (unmutated code) runs from a copy made the same way and in the same place as the
mutants. (Harness copied from hashverify/mutants_hashverify.py; only the mutant table and test
list differ.)

Usage: .venv/bin/python skiplist/mutants_skiplist.py [--timeout 120] [--only K1]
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

SK, REP = "skiplist/pft_skiplist.py", "skiplist/report_skiplist.py"
MUTANTS = [
    # keylets
    (
        "K1 keylet: namespace 'S' instead of 's'",
        SK,
        'NS_SKIP = struct.pack(">H", ord("s"))',
        'NS_SKIP = struct.pack(">H", ord("S"))',
    ),
    (
        "K2 keylet: namespace little-endian",
        SK,
        'NS_SKIP = struct.pack(">H", ord("s"))',
        'NS_SKIP = struct.pack("<H", ord("s"))',
    ),
    ("K3 keylet: page shift 15", SK, "PAGE_SHIFT = 16\n", "PAGE_SHIFT = 15\n"),
    (
        "K4 keylet: page number little-endian",
        SK,
        'struct.pack(">I", seq >> PAGE_SHIFT)',
        'struct.pack("<I", seq >> PAGE_SHIFT)',
    ),
    (
        "K5 keylet: page key from the raw sequence",
        SK,
        'struct.pack(">I", seq >> PAGE_SHIFT)',
        'struct.pack(">I", seq)',
    ),
    # sequence rules
    (
        "S1 seq: recent last = N",
        SK,
        "        want_last, want_n = at - 1, min(RECENT_MAX, at - 1)\n",
        "        want_last, want_n = at, min(RECENT_MAX, at - 1)\n",
    ),
    (
        "S2 seq: page 0 starts at ledger 0",
        SK,
        "    return max(page << PAGE_SHIFT, FLAG)\n",
        "    return page << PAGE_SHIFT\n",
    ),
    (
        "S3 seq: page newest flag may equal T",
        SK,
        "    newest = min((at - 1), (page << PAGE_SHIFT) + (1 << PAGE_SHIFT) - 1)\n",
        "    newest = min(at, (page << PAGE_SHIFT) + (1 << PAGE_SHIFT) - 1)\n",
    ),
    (
        "S4 seq: count rule not checked",
        SK,
        "    if last != want_last or len(hashes) != want_n:\n",
        "    if last != want_last:\n",
    ),
    (
        "S5 seq: flag-ledger rule not checked",
        SK,
        '    if kind == "page" and (last % FLAG or last >> PAGE_SHIFT != ident):\n',
        "    if False:\n",
    ),
    (
        "S6 seq: entries mapped newest first",
        SK,
        "    return [last - step * (n - 1 - i) for i in range(n)]\n",
        "    return [last - step * i for i in range(n)]\n",
    ),
    ("S7 seq: entries past T not flagged", SK, "    if future:\n", "    if False:\n"),
    # checks
    ("C1 check: entry hash not compared", SK, "        elif comp != h:\n", "        elif False:\n"),
    (
        "C2 check: header reported hash not compared",
        SK,
        '        if comp != hdr["ledger_hash"].upper():\n',
        "        if False:\n",
    ),
    (
        "C3 check: object index not compared",
        SK,
        '    if str(ans.get("index", "")).upper() != index:\n',
        "    if False:\n",
    ),
    (
        "C4 check: entry type not compared",
        SK,
        '    if node.get("LedgerEntryType") != "LedgerHashes":\n',
        "    if False:\n",
    ),
    (
        "C5 check: answer ledger not compared",
        SK,
        '    if int(ans.get("ledger_index") or -1) != at:\n',
        "    if False:\n",
    ),
    (
        "C6 check: history floor ignored",
        SK,
        '        if seq < floor:\n            rows.append((seq, "OUT_OF_HISTORY"))\n',
        '        if seq < floor - 1000:\n            rows.append((seq, "OUT_OF_HISTORY"))\n',
    ),
    (
        "C7 check: disagreement per entry dropped",
        SK,
        '            f.append(("DISAGREE", f"{kind}:{ident}", f"entry {i} local {x} public {y}"))\n',
        "            pass\n",
    ),
    (
        "C8 check: count difference not a disagreement",
        SK,
        '        f.append(("DISAGREE", f"{kind}:{ident}", "LastLedgerSequence/count differ"))\n        return f\n',
        "        return f\n",
    ),
    (
        "C9 check: missing page accepted",
        SK,
        '        f.append(("SEQ_RULE", f"{kind}:{ident}", f"ledger_entry error {ans[\'error\']}"))\n',
        "        pass\n",
    ),
    # RPC client
    (
        "R1 rpc: limiter never waits",
        SK,
        "        if self.next is not None and now < self.next:\n",
        "        if False:\n",
    ),
    ("R2 rpc: write methods allowed", SK, "        if method not in METHODS:\n", "        if False:\n"),
    ("R3 rpc: no retry on slowDown", SK, 'RETRY = {"slowDown", ', 'RETRY = {"slowDownX", '),
    (
        "R4 rpc: pruned header not detected",
        SK,
        '                if seq < floor:\n                    return {"pruned": True, "floor": floor}\n',
        '                if False:\n                    return {"pruned": True, "floor": floor}\n',
    ),
    (
        "R7 rpc: hole in history taken as pruned",
        SK,
        "        return min(lo for lo, _ in spans)\n",
        "        return max(lo for lo, _ in spans)\n",
    ),
    ("R5 rpc: gap floor not enforced", SK, '    if a.cmd != "report" and a.gap < 0.5:\n', "    if False:\n"),
    (
        "R6 rpc: tamper hash not applied",
        SK,
        '        node["Hashes"][-1] = flip(node["Hashes"][-1])\n',
        "        pass\n",
    ),
    (
        "R8 rpc: script dir not on sys.path (-I)",
        SK,
        "sys.path.insert(0, HERE)  # python3 -I",
        "sys.path.insert(0, HERE + '/x')  # python3 -I",
    ),
    # report
    ("P1 report: pins not compared", REP, '    if lng["meta"] != meta:\n', "    if False:\n"),
]
TESTS = ["tests/" + p.name for p in sorted(Path("tests").glob("test_skiplist*.py"))]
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
    last = (out.strip().splitlines() or ["?"])[-1]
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
    p.add_argument("--only", default=None, help="run only this mutant id (e.g. C7)")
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
