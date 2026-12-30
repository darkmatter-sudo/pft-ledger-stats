#!/usr/bin/env python3
"""Named source mutants of check_spec.py, each run against the fixture tests.

A mutant is KILLED only when the suite reports at least one assertion failure
and no errors (an import/runtime crash is reported as CRASHED, not killed).
Every failing test is printed with its full assertion message.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "check_spec.py")

MUTANTS = [
    ("range_exclusive_end", "range(lo, hi + 1)", "range(lo, hi)"),
    ("anchor_check_skipped",
     "elif anchor and full and anchor not in heading_slugs(",
     "elif False and anchor and full and anchor not in heading_slugs("),
    ("anchor_symbol_ignored", "elif symbol and not any(", "elif False and symbol and not any("),
    ("definition_accepts_mentions", r'DEF_LINE = re.compile(r"^\*\*(COB|FPAY)', r'DEF_LINE = re.compile(r"^.*?(COB|FPAY)'),
    ("path_always_found", '"FOUND" if git_ok(repo, "cat-file"', '"FOUND" if True or git_ok(repo, "cat-file"'),
    ("ident_scope_any_dir", 'return path.startswith("crates/")', "return True"),
    ("slug_dedupe_off", 'out.add(base if n == 0 else f"{base}_{n}")', "out.add(base)"),
]


def run(name, old, new):
    src = open(SRC).read()
    if src.count(old) != 1:
        print(f"MUTANT {name}: SITE NOT UNIQUE ({src.count(old)} matches) -> INVALID")
        return "INVALID"
    with tempfile.TemporaryDirectory(prefix="pr917-mutant-") as tmp:
        path = os.path.join(tmp, "check_spec.py")
        with open(path, "w") as f:
            f.write(src.replace(old, new))
        env = dict(os.environ, CHECK_SPEC=path, COLUMNS="400")
        p = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", os.path.join(HERE, "tests")],
            capture_output=True, text=True, env=env, cwd=HERE,
        )
    out = p.stderr
    failed = [l for l in out.splitlines() if l.startswith("FAIL: ")]
    errors = [l for l in out.splitlines() if l.startswith("ERROR: ")]
    reasons = [l for l in out.splitlines() if l.startswith("AssertionError")]
    if p.returncode != 0 and failed and not errors:
        verdict = "KILLED"
    elif errors:
        verdict = "CRASHED"
    else:
        verdict = "SURVIVED"
    tail = out.strip().splitlines()[-1] if out.strip() else "no output"
    print(f"MUTANT {name}: rc={p.returncode} failures={len(failed)} errors={len(errors)} [{tail}] -> {verdict}")
    for f, r in zip(failed, reasons):
        print(f"  {f[6:]} :: {r}")
    for e in errors:
        print(f"  {e}")
    return verdict


def main():
    verdicts = [run(*m) for m in MUTANTS]
    killed = verdicts.count("KILLED")
    print(f"MUTANTS total={len(verdicts)} killed={killed} other={len(verdicts) - killed}")
    return 0 if killed == len(verdicts) else 1


if __name__ == "__main__":
    sys.exit(main())
