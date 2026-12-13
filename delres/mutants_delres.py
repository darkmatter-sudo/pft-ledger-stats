#!/usr/bin/env python3
"""Controlled mutation check for delres/ (lib_delres.py rules, census, reconciliation).

Each mutant puts one broken line into a temporary copy of the repo and runs tests/test_delres.py
(which includes the negative controls on the committed snapshot). Verdicts:
  CAUGHT       pytest exit 1, a "N failed" summary AND at least one FAILED line; the failing test
               names are printed, so a kill by an unrelated test is visible
  TIMEOUT      the suite hung past --timeout; the whole process group is killed (counts as caught)
  SURVIVED     the suite passed with the mutant in place
  BROKEN       any other outcome (collection/import error, usage error): counts as a failure
  NOT APPLIED  the mutant's text does not occur exactly once (counts as a failure)

The control (unmutated code) runs first from a copy made the same way and must pass with nothing
skipped (so the committed-snapshot controls really ran). Engine from statehash/mutants_statehash.py.

Usage: python3 delres/mutants_delres.py [--timeout 120] [--only M3]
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

LIB = "delres/lib_delres.py"

MUTANTS = [
    ("M1 sequence gap 256", LIB, "SEQ_DELTA = 255  #", "SEQ_DELTA = 256  #"),
    (
        "M2 sequence check >=",
        LIB,
        'if o["Sequence"] + SEQ_DELTA > view_seq:',
        'if o["Sequence"] + SEQ_DELTA >= view_seq:',
    ),
    ("M3 dir limit 1001", LIB, "MAX_DELETABLE_DIR_ENTRIES = 1000  #", "MAX_DELETABLE_DIR_ENTRIES = 1001  #"),
    (
        "M4 dir limit >= in the walk",
        LIB,
        "        if count > MAX_DELETABLE_DIR_ENTRIES:\n            first",
        "        if count >= MAX_DELETABLE_DIR_ENTRIES:\n            first",
    ),
    ("M5 Offer not deletable", LIB, '{"Offer", "SignerList",', '{"SignerList",'),
    ("M6 Escrow deletable", LIB, '"Credential", "Delegate"}', '"Credential", "Delegate", "Escrow"}'),
    ("M7 fee = base reserve", LIB, "if bal < fees[1]:", "if bal < fees[0]:"),
    ("M8 fee check <=", LIB, "if bal < fees[1]:", "if bal <= fees[1]:"),
    ("M9 issued check <", LIB, "if minted != burned:", "if minted < burned:"),
    ("M10 NFT gate ignored", LIB, 'if rules["NonFungibleTokensV1"]:', "if True:"),
    (
        "M11 remint gate ignored",
        LIB,
        'if rules["fixNFTokenRemint"] and o.get(',
        "if o.get(",
    ),
    (
        "M12 V1_1 does not imply V1",
        LIB,
        ' in en or amendment_id("NonFungibleTokensV1_1") in en,',
        " in en,",
    ),
    (
        "M13 signer list ignored",
        LIB,
        'and "RegularKey" not in o and not has_signers):',
        'and "RegularKey" not in o):',
    ),
    (
        "M14 regular key ignored",
        LIB,
        'and "RegularKey" not in o and not has_signers):',
        "and not has_signers):",
    ),
    ("M15 only the root page", LIB, 'n = page.get("IndexNext", 0)', "n = 0"),
    (
        "M16 recoverable keeps the fee",
        LIB,
        '"recoverable": bal - inc if cls == "ELIGIBLE" else 0,',
        '"recoverable": bal if cls == "ELIGIBLE" else 0,',
    ),
    ("M17 locked not capped", LIB, '"locked": min(bal, reserve),', '"locked": reserve,'),
    (
        "M18 escrow not held",
        LIB,
        'held["Escrow.Amount"] += drops(o["Amount"])',
        'held["Escrow.Amount"] += 0',
    ),
    ("M19 untyped objects pass", LIB, "        and not unreconciled\n", "\n"),
    ("M20 last obligation wins", LIB, 'first = first or "BLOCKED_TOO_BIG"', 'first = "BLOCKED_TOO_BIG"'),
    ("M21 view seq = pinned ledger", LIB, "view_seq = ledger_index + 1", "view_seq = ledger_index"),
    (
        "M22 pseudo gate ignored",
        LIB,
        'pseudo = rules.get("LendingProtocol") and any(',
        "pseudo = any(",
    ),
    ("M23 sign bit ignored", LIB, "return n if v & (1 << 62) else -n", "return n"),
]

TESTS = ["tests/test_delres.py"]
APPLY_ONCE = "tests/test_delres.py::test_every_mutant_applies_exactly_once"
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
        # the apply-once test fails under every mutant by design; the engine checks application itself
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS, "--deselect", APPLY_ONCE],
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
    p.add_argument("--only", default=None, help="run only this mutant id (e.g. M3)")
    a = p.parse_args(argv)
    src = Path.cwd()
    print(f"TESTS {' '.join(TESTS)}", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = copy_repo(src, tmp)
        snaps = sorted(p.parent.name for p in (root / "delres" / "data").glob("live-*/snapshot/state.jsonl.gz"))
        rc, last, failed = pytest(root, a.timeout)
    print(f"CONTROL unmutated copy: rc={rc} {last} delres_snapshots_copied={snaps}", flush=True)
    if rc != 0 or " passed" not in last or " skipped" in last or failed or not snaps:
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
