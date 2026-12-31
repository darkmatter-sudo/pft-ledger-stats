"""Result tables of the PR #964 review, rebuilt from the committed stage outputs only (no network, no build).

Inputs (all inside this folder): map.tsv (item map, map_pr964.py), logs/redgreen.tsv (redgreen.sh step 3),
logs/counts.tsv (tests.sh) and logs/06-mutants.log (mutants.sh). Output: one Markdown file with the item,
red-green, test-count and edge/mutant tables, headed by the sha256 of every input. The output is a pure
function of the inputs, so fresh-clone.sh re-runs this script on an anonymous clone and compares the hash
of its output with the committed results.md.
Usage: python3 tables_pr964.py <review folder> <out.md>
Prints CHECK ok/FAIL lines and ends with "RESULT fails=N"; exit 0 only if N=0.
"""

import hashlib
import re
import sys

INPUTS = ["map.tsv", "logs/redgreen.tsv", "logs/counts.tsv", "logs/06-mutants.log"]
VERDICTS = {"ASSERT-RED", "COMPILE-RED", "GREEN-AT-BASE", "HARNESS", "TIMING-AT-BASE"}
# PASS-60S: only the 5 s until() deadline at head (3 tries), passed with the 60 s deadline build
HEAD_GREEN = {"PASS", "PASS-60S"}

fails = 0


def check(ok, text):
    global fails
    print(("CHECK ok   " if ok else "CHECK FAIL ") + text)
    if not ok:
        fails += 1


def read(folder, name):
    with open(f"{folder}/{name}", encoding="utf-8") as f:
        return f.read()


def tsv(text):
    lines = [ln.split("\t") for ln in text.splitlines() if ln.strip()]
    return lines[0], lines[1:]


def item_map(text):
    head, rows = tsv(text)
    col = {h: i for i, h in enumerate(head)}
    out = [
        "| Item | Source | Kind | Role | Function / test | Head file:line | Target | At base |",
        "|" + " --- |" * 8,
    ]
    tests = {}
    for r in rows:
        out.append(
            "| %s | %s | %s | %s | `%s` | `%s` | %s | %s |"
            % (
                r[col["item"]],
                r[col["source"]],
                r[col["kind"]],
                r[col["role"]],
                r[col["what"]],
                r[col["head_file:line"]],
                r[col["target"]],
                r[col["at_base"]],
            )
        )
        if r[col["role"]].startswith("test"):
            tests[r[col["what"]]] = (r[col["item"]], r[col["kind"]])
    items = sorted({r[col["item"]] for r in rows})
    return out, tests, items


def redgreen(text, tests):
    rows = [ln.split() for ln in text.splitlines()[1:] if ln.strip()]
    out = ["| Item | Kind | Result | Base | Head | Test |", "|" + " --- |" * 6]
    tally = {}
    bad = []
    for r in rows:
        if len(r) != 4 or r[0] not in VERDICTS:
            bad.append(" ".join(r))
            continue
        verdict, base, headr, name = r
        short = name.rsplit("::", 1)[-1]
        item, kind = tests.get(short, ("-", "other PR test"))
        if kind == "test-only":
            verdict_shown = verdict + " (test-only item)"
        else:
            verdict_shown = verdict
        out.append("| %s | %s | %s | %s | %s | `%s` |" % (item, kind, verdict_shown, base, headr, name))
        tally[verdict] = tally.get(verdict, 0) + 1
        if headr not in HEAD_GREEN:
            bad.append("head not PASS: " + name)
    check(
        not bad,
        "redgreen.tsv: %d rows, every row well-formed and green at head%s"
        % (len(rows), "; " + "; ".join(bad) if bad else ""),
    )
    named = {r[3].rsplit("::", 1)[-1] for r in rows if len(r) == 4}
    missing = sorted(set(tests) - named)
    check(
        not missing,
        "every mapped regression test has a red-green row%s"
        % ((": missing " + " ".join(missing)) if missing else ""),
    )
    out.append("")
    out.append("Summary: " + ", ".join("%s %d" % (k, tally[k]) for k in sorted(tally)) + ".")
    if any(len(r) == 4 and (r[0] == "TIMING-AT-BASE" or r[2] == "PASS-60S") for r in rows):
        out.append("")
        out.append(
            "TIMING-AT-BASE / PASS-60S: the run hit only the network tests' until() 5 s wall-clock deadline"
            " (tests.rs:92, 3 tries alone); no fail-before claim is made for it, and PASS-60S means it passed"
            " with the review-only build whose only change is that deadline (5 s -> 60 s, timing.sh)."
        )
    return out


def counts(text):
    head, rows = tsv(text)
    want = [
        "suite",
        "binary",
        "filter",
        "listed",
        "passed",
        "failed",
        "timing_only",
        "pr_claim",
        "added_after_claim",
        "removed_after_claim",
        "wall_s",
    ]
    check(head == want, "counts.tsv header has the 11 expected columns")
    out = ["| " + " | ".join(want) + " |", "|" + " --- |" * len(want)]
    for r in rows:
        out.append("| " + " | ".join(r) + " |")
        ok = len(r) == len(want) and r[3].isdigit() and r[4].isdigit() and r[5].isdigit()
        ok = ok and int(r[3]) == int(r[4]) + int(r[5])
        check(ok, "counts %s: listed = passed + failed (%s)" % (r[0], " ".join(r[3:6])))
    return out


def edge_no(name):
    return int(re.match(r"review_edge_e(\d+)_", name).group(1))


def mutants(text):
    whys, kills, edges, controls = {}, {}, {}, {}
    surv_pr, surv_all = set(), set()
    for ln in text.splitlines():
        m = re.match(r"^### (M\d+): (.*)$", ln)
        if m:
            whys[m.group(1)] = m.group(2)
        m = re.match(r"^  (M\d+): killed by (\d+) PR test\(s\) and (\d+) review-only edge test\(s\)$", ln)
        if m:
            kills[m.group(1)] = (int(m.group(2)), int(m.group(3)))
        m = re.match(r"^  SURVIVES-PR-SUITE (M\d+) ", ln)
        if m:
            surv_pr.add(m.group(1))
        m = re.match(r"^  SURVIVES-ALL (M\d+) ", ln)
        if m:
            surv_all.add(m.group(1))
        # mutants.sh names edge tests in full: review_edge_e<N>_<what>
        m = re.match(r"^CHECK (ok  |FAIL) edge (review_edge_e\d+_\w+) passes at head$", ln)
        if m:
            edges[m.group(2)] = m.group(1).strip()
        m = re.match(r"^CHECK (ok  |FAIL) edge (review_edge_e\d+_\w+) fails under mutant\(s\): (.*)$", ln)
        if m:
            controls[m.group(2)] = (m.group(1).strip(), m.group(3).strip() or "none")
    check(
        bool(edges) and set(edges) == set(controls),
        "mutants log: %d edge tests, each with a control line" % len(edges),
    )
    check(
        bool(whys) and set(whys) == set(kills), "mutants log: %d mutants, each with a kill line" % len(whys)
    )
    out = ["| Edge test | At head | Fails under (control) |", "| --- | --- | --- |"]
    for e in sorted(edges, key=edge_no):
        out.append(
            "| E%d `%s` | %s | %s |"
            % (edge_no(e), e, "PASS" if edges[e] == "ok" else "FAIL", controls.get(e, ("", "-"))[1])
        )
    out += [
        "",
        "| Mutant | What | Killed by PR tests | Killed by edge tests | Survives |",
        "| --- | --- | --- | --- | --- |",
    ]
    for k in sorted(whys, key=lambda s: int(s[1:])):
        pr, ed = kills.get(k, (0, 0))
        s = "ALL" if k in surv_all else ("PR suite" if k in surv_pr else "no")
        out.append("| %s | %s | %d | %d | %s |" % (k, whys[k].replace("|", "\\|"), pr, ed, s))
    return out


def main():
    if len(sys.argv) != 3:
        print("usage: tables_pr964.py <review folder> <out.md>", file=sys.stderr)
        return 2
    folder, dest = sys.argv[1], sys.argv[2]
    texts = {n: read(folder, n) for n in INPUTS}
    md = ["# PR #964 review: result tables", "", "Rebuilt by `tables_pr964.py` from these inputs:", ""]
    for n in INPUTS:
        md.append("- `%s` sha256 `%s`" % (n, hashlib.sha256(texts[n].encode("utf-8")).hexdigest()))
    imap, tests, items = item_map(texts["map.tsv"])
    check(items == [str(i) for i in range(1, 8)], "map.tsv covers items 1-7 (%s)" % ",".join(items))
    md += ["", "## Item map", ""] + imap
    md += ["", "## Red-green (each PR test alone: base with only the PR test files spliced in, and head)", ""]
    md += redgreen(texts["logs/redgreen.tsv"], tests)
    md += ["", "## Test counts at head", ""] + counts(texts["logs/counts.tsv"])
    md += ["", "## Review-only edge tests and mutants", ""] + mutants(texts["logs/06-mutants.log"])
    body = "\n".join(md) + "\n"
    with open(dest, "w", encoding="utf-8") as f:
        f.write(body)
    print(
        "results sha256 %s (%d lines)" % (hashlib.sha256(body.encode("utf-8")).hexdigest(), body.count("\n"))
    )
    print()
    print("RESULT fails=%d" % fails)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
