#!/usr/bin/env python3
"""Spec-vs-code checker for postfiatorg/postfiatl1v2 PR #965 (docs/specs/ledger-state-by-key-v1.md).

Read-only: runs `git grep` / `git show` / `git diff` against a local clone at the pinned base and head.
Nothing is built and nothing upstream is changed.

  specclaims.py claims   <clone> <claims.tsv>    classify every row, print evidence file:line, RESULT fails=N
  specclaims.py tests    <clone>                 every test-table name at base and head, found/missing counts
  specclaims.py controls <clone> <controls.tsv>  deliberately wrong rows; each must FAIL with its reason

claims.tsv columns: id, kind (claim|rule), class, anchor, checks, note.
  claim classes: SUPPORTED, CONTRADICTED, NOT-FOUND; rule classes: implemented, partial, ahead-of-code.
  anchor: text that must occur in the spec at the head pin (its line number is printed).
  checks: ' ;; '-separated, each REV~PATHSPECS~EXPECT~PATTERN, REV base|head, PATHSPECS comma-separated,
    EXPECT present|absent (git grep -E -n PATTERN) or lastarg=None (every call matching PATTERN followed
    by '(' passes None as its last argument; at least one call) or testfn (PATTERN = a test name;
    present/absent decided by `fn NAME(` outside the spec file; use EXPECT testfn-present/testfn-absent).
Class rules: implemented needs >=1 present-kind check (present, lastarg=None, testfn-present); SUPPORTED may
rest on present or absent checks (a claim can state an absence, e.g. "None exists yet"); NOT-FOUND and
ahead-of-code need >=1 absent check; partial needs both kinds; CONTRADICTED needs >=1 present check (the
contrary code). Every check must hold, else the row FAILs.
"""

import re
import subprocess
import sys

BASE = "8287d3884db6763f35c2c62394a06934049b47aa"
HEAD = "116f0920264b59ce5db7ef191c4123d9179fff80"
SPEC = "docs/specs/ledger-state-by-key-v1.md"
REVS = {"base": BASE, "head": HEAD}
CLASSES = {
    "claim": {"SUPPORTED", "CONTRADICTED", "NOT-FOUND"},
    "rule": {"implemented", "partial", "ahead-of-code"},
}
TABLE_HEADER = "| Rule and step | Test to write | It passes when |"
KNOWN_TEST = "witnessed_corrupt_final_requires_bound_external_reconciliation"  # spec R8 row cites it


def git(repo, *args):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if p.returncode not in (0, 1):
        raise RuntimeError(f"git {' '.join(args[:2])} rc={p.returncode}: {p.stderr.strip()}")
    return p.stdout


def grep(repo, rev, pattern, paths):
    out = git(repo, "grep", "-n", "-E", "-e", pattern, REVS[rev], "--", *paths)
    hits = []
    for line in out.splitlines():
        _, path, num, text = line.split(":", 3)
        hits.append((path, int(num), text.strip()))
    return hits


def last_args(repo, rev, func_re, paths):
    """Every call matching func_re followed by '(' in the pathspec: (path, line, last top-level argument)."""
    calls = []
    for path in sorted({h[0] for h in grep(repo, rev, func_re + r"\(", paths)}):
        src = git(repo, "show", f"{REVS[rev]}:{path}")
        for m in re.finditer(func_re + r"\(", src):
            i, depth, start, args = m.end(), 1, m.end(), []
            while depth and i < len(src):
                c = src[i]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    depth -= 1
                if (c == "," and depth == 1) or depth == 0:
                    args.append(src[start:i].strip())
                    start = i + 1
                i += 1
            args = [a for a in args if a]
            calls.append((path, src.count("\n", 0, m.start()) + 1, args[-1] if args else ""))
    return calls


def test_fn(repo, rev, name):
    return test_fns(repo, rev, [name])[name]


def test_fns(repo, rev, names):
    """`fn NAME` definitions anywhere in the tree except the spec itself, one git grep for all names."""
    alt = "|".join(re.escape(n) for n in names)
    hits = grep(repo, rev, rf"fn ({alt})([^a-z0-9_]|$)", [".", f":(exclude){SPEC}"])
    return {n: [h for h in hits if re.search(rf"fn {re.escape(n)}([^a-z0-9_]|$)", h[2])] for n in names}


def run_check(repo, spec):
    """Return (ok, kind, lines) for one REV~PATHSPECS~EXPECT~PATTERN check."""
    rev, paths, expect, pattern = spec.split("~", 3)
    if rev not in REVS:
        return False, "?", [f"bad rev {rev!r}"]
    paths = paths.split(",")
    if expect in ("present", "absent"):
        hits = grep(repo, rev, pattern, paths)
        lines = [f"{rev} {p}:{n}: {t[:150]}" for p, n, t in hits[:8]]
        if len(hits) > 8:
            lines.append(f"... {len(hits) - 8} more")
        ok = bool(hits) if expect == "present" else not hits
        lines.insert(0, f"{expect} /{pattern}/ in {','.join(paths)} @{rev}: {len(hits)} hit(s)")
        return ok, expect, lines
    if expect == "lastarg=None":
        calls = last_args(repo, rev, pattern, paths)
        bad = [c for c in calls if c[2] != "None"]
        lines = [
            f"lastarg=None /{pattern}(/ in {','.join(paths)} @{rev}: "
            f"{len(calls)} call(s), {len(bad)} not None"
        ]
        lines += [f"{rev} {p}:{n}: last argument {a!r}" for p, n, a in calls]
        return bool(calls) and not bad, "present", lines
    if expect in ("testfn-present", "testfn-absent"):
        hits = test_fn(repo, rev, pattern)
        lines = [f"{expect} fn {pattern} @{rev}: {len(hits)} hit(s)"]
        lines += [f"{rev} {p}:{n}: {t[:150]}" for p, n, t in hits]
        ok = bool(hits) if expect == "testfn-present" else not hits
        return ok, expect.split("-")[1], lines
    return False, "?", [f"bad expect {expect!r}"]


def check_row(repo, row, spec_lines):
    """Return (reason or None, evidence lines). reason is None when the row holds."""
    rid, kind, cls, anchor, checks = row[:5]
    out = []
    if kind not in CLASSES:
        return f"{rid}: unknown kind {kind!r}", out
    if cls not in CLASSES[kind]:
        return f"{rid}: class {cls!r} is not a {kind} class", out
    at = [i for i, line in enumerate(spec_lines, 1) if anchor in line]
    if not at:
        return f"{rid}: anchor not in {SPEC} at head", out
    out.append(f'spec {SPEC}:{at[0]} @head: "{anchor}"')
    kinds, failed = [], []
    for spec in checks.split(" ;; "):
        ok, k, lines = run_check(repo, spec)
        kinds.append(k)
        out += [("  ok   " if ok else "  FAIL ") + lines[0]] + ["       " + x for x in lines[1:]]
        if not ok:
            failed.append(lines[0])
    if failed:
        return f"{rid}: check failed: {failed[0]}", out
    need = {
        "SUPPORTED": (),
        "implemented": ("present",),
        "CONTRADICTED": ("present",),
        "NOT-FOUND": ("absent",),
        "ahead-of-code": ("absent",),
        "partial": ("present", "absent"),
    }[cls]
    missing = [k for k in need if k not in kinds]
    if missing:
        return f"{rid}: class {cls} needs a {missing[0]} check", out
    return None, out


def read_tsv(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        for n, line in enumerate(f, 2):
            if line.strip():
                cells = line.rstrip("\n").split("\t")
                if len(cells) != len(header):
                    raise SystemExit(f"{path}:{n}: {len(cells)} cells, header has {len(header)}")
                rows.append(cells)
    return header, rows


def spec_at(repo, rev):
    return git(repo, "show", f"{REVS[rev]}:{SPEC}").splitlines()


def cmd_claims(repo, tsv):
    _, rows = read_tsv(tsv)
    spec_lines = spec_at(repo, "head")
    fails, counts = 0, {}
    for row in rows:
        reason, out = check_row(repo, row, spec_lines)
        print(f"\n### {row[0]} [{row[1]} {row[2]}] {row[5]}")
        print("\n".join(out))
        if reason:
            fails += 1
            print(f"CHECK FAIL {reason}")
        else:
            print(f"CHECK ok   {row[0]} {row[1]} {row[2]}")
            counts[(row[1], row[2])] = counts.get((row[1], row[2]), 0) + 1
    print()
    for kind in ("claim", "rule"):
        parts = [f"{c}={counts.get((kind, c), 0)}" for c in sorted(CLASSES[kind])]
        total = sum(1 for r in rows if r[1] == kind)
        print(f"COUNT {kind}s={total} " + " ".join(parts))
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


def table_rows(lines):
    """(spec line, rule cell, test names) for each row of the 'Tests that put this section in force' table."""
    start = lines.index(TABLE_HEADER)
    rows = []
    for n in range(start + 2, len(lines)):
        if not lines[n].startswith("|"):
            break
        cells = [c.strip() for c in lines[n].strip("|").split("|")]
        rows.append((n + 1, cells[0], re.findall(r"`([a-z0-9_]+)`", cells[1])))
    return rows


def cmd_tests(repo):
    head_rows = table_rows(spec_at(repo, "head"))
    base_names = {t for _, _, ts in table_rows(spec_at(repo, "base")) for t in ts}
    added = {
        line[1:]
        for line in git(repo, "diff", "-U0", BASE, HEAD, "--", SPEC).splitlines()
        if line.startswith("+|")
    }
    head_lines = spec_at(repo, "head")
    all_names = sorted({t for _, _, ts in head_rows for t in ts})
    defs = {rev: test_fns(repo, rev, all_names + [KNOWN_TEST]) for rev in ("base", "head")}
    fails, names, changed, found = 0, [], [], {"base": 0, "head": 0}
    for rev in ("base", "head"):  # presence control: the same lookup must find a test that exists
        hits = defs[rev][KNOWN_TEST]
        where = "; ".join(f"{p}:{ln}" for p, ln, _ in hits) or "-"
        ok = len(hits) == 1
        fails += not ok
        print(
            f"CHECK {'ok  ' if ok else 'FAIL'} presence control fn {KNOWN_TEST} @{rev}: "
            f"{len(hits)} hit(s) {where}"
        )
    for n, rule, tests in head_rows:
        is_changed = head_lines[n - 1] in added
        for t in tests:
            names.append(t)
            if is_changed:
                changed.append(t)
            res = {}
            for rev in ("base", "head"):
                hits = defs[rev][t]
                res[rev] = hits
                found[rev] += bool(hits)
            where = "; ".join(f"{p}:{ln}" for p, ln, _ in res["head"]) or "-"
            label = "changed row" if is_changed else "unchanged row"
            new = "" if t in base_names else ", name new in this PR"
            state = (
                "FOUND" if res["head"] or res["base"] else "MISSING (planned: spec says 'None exists yet')"
            )
            print(
                f"TEST {t} [{rule}] spec:{n} ({label}{new}) base={len(res['base'])} head={len(res['head'])} "
                f"{state} {where}"
            )
    print(
        f"\nCOUNT table names={len(names)} unique={len(set(names))} changed-row names={len(changed)} "
        f"({', '.join(changed)})"
    )
    print(
        f"COUNT found at base={found['base']} head={found['head']} "
        f"missing at base={len(names) - found['base']} head={len(names) - found['head']}"
    )
    if not changed:
        print("CHECK FAIL no changed test-table rows parsed from the PR diff")
        fails += 1
    else:
        print(f"CHECK ok   {len(changed)} changed-row names parsed from `git diff {BASE[:8]} {HEAD[:8]}`")
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


def cmd_controls(repo, tsv):
    header, rows = read_tsv(tsv)
    spec_lines = spec_at(repo, "head")
    fails = 0
    for row in rows:
        want = row[header.index("expect_reason")]
        reason, out = check_row(repo, row, spec_lines)
        print(f"\n### control {row[0]} [{row[1]} {row[2]}] {row[5]}")
        print("\n".join(out))
        if reason is None:
            fails += 1
            print(f"CHECK FAIL control {row[0]} passed; it must FAIL")
        elif want not in reason:
            fails += 1
            print(f"CHECK FAIL control {row[0]} failed for another reason: {reason} (expected '{want}')")
        else:
            print(f"CONTROL FAIL {reason}")
            print(f"CHECK ok   control {row[0]} FAILs for the expected reason ('{want}')")
    print(f"\nCOUNT controls={len(rows)} failed-as-expected={len(rows) - fails}")
    print(f"RESULT fails={fails}")
    return 1 if fails else 0


def main(argv):
    if len(argv) >= 3 and argv[1] == "claims" and len(argv) == 4:
        return cmd_claims(argv[2], argv[3])
    if len(argv) == 3 and argv[1] == "tests":
        return cmd_tests(argv[2])
    if len(argv) == 4 and argv[1] == "controls":
        return cmd_controls(argv[2], argv[3])
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
