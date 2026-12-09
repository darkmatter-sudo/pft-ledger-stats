#!/usr/bin/env python3
"""Merge scenario.sh rows (base/head x file/redb) into one markdown table and grade each
cell against EXPECT (declared before any run). Prints the table, then one CHECK line per
cell and `UNEXPECTED n`. Exit 1 if any cell is unexpected or missing.
Usage: tables.py <rows.tsv>... > results.md"""

import csv
import sys

NOOP = "removes no block"
ABOVE = "exceeds computed safe boundary"
# (case, command) -> label -> expected (exit, prune_allowed, eligible_block_count, reason/error substring)
# None = not checked. Base is the bug (#612): plan says allowed for boundaries that remove nothing.
EXPECT = {
    ("C1", "history-prune-plan"): {"base": (0, "true", "0", None), "head": (0, "false", "0", NOOP)},
    ("C1", "history-prune"): {
        "base": (1, None, None, "checkpoint boundary block is missing"),
        "head": (1, None, None, NOOP),
    },
    ("C2", "history-prune-plan"): {"base": (0, "false", None, ABOVE), "head": (0, "false", None, ABOVE)},
    ("C2", "history-prune"): {"base": (1, None, None, ABOVE), "head": (1, None, None, ABOVE)},
    ("C3", "history-prune-plan"): {"base": (0, "true", "2", None), "head": (0, "true", "2", None)},
    ("C3", "history-prune"): {"base": (0, None, None, None), "head": (0, None, None, None)},
    ("C4", "history-prune-plan"): {"base": (0, "true", "0", None), "head": (0, "false", "0", NOOP)},
    ("C4", "history-prune"): {
        "base": (1, None, None, "would not remove any blocks"),
        "head": (1, None, None, NOOP),
    },
    ("C5", "history-prune-plan"): {"base": (0, "true", "0", None), "head": (0, "false", "0", NOOP)},
    ("C5", "history-prune"): {
        "base": (1, None, None, "older than the existing checkpoint"),
        "head": (1, None, None, NOOP),
    },
    ("C6", "history-prune-plan"): {"base": (0, "true", "1", None), "head": (0, "true", "1", None)},
}
CASES = {
    "C1": "boundary 0, never pruned",
    "C2": "above retention (7 > 6)",
    "C3": "valid positive (2)",
    "C4": "equal to checkpoint (2)",
    "C5": "below checkpoint (1)",
    "C6": "checkpoint + 1 (3)",
}
BACKENDS = ("file", "redb")
LABELS = ("base", "head")


def cell(row):
    if row is None:
        return "MISSING"
    if row["command"] == "history-prune-plan":
        allowed, eligible = row["prune_allowed"], row["eligible_block_count"]
        text = f"exit {row['exit']}, allowed **{allowed}**, eligible {eligible}"
    else:
        text = f"exit {row['exit']}"
    if row["diff"] not in ("-", ""):
        text += f", diff {row['diff']}"
    return text


def grade(row, exp):
    if row is None:
        return ["row missing"]
    bad = []
    e_exit, e_allowed, e_eligible, e_text = exp
    if int(row["exit"]) != e_exit:
        bad.append(f"exit {row['exit']} != {e_exit}")
    if e_allowed is not None and row["prune_allowed"] != e_allowed:
        bad.append(f"prune_allowed {row['prune_allowed']} != {e_allowed}")
    if e_eligible is not None and row["eligible_block_count"] != e_eligible:
        bad.append(f"eligible {row['eligible_block_count']} != {e_eligible}")
    if e_text is not None and e_text not in row["refusal_reasons"] + " " + row["error"]:
        bad.append(f"text '{e_text}' not in reasons/error")
    if e_text is None and row["command"] == "history-prune-plan" and row["refusal_reasons"] != "[]":
        bad.append(f"unexpected refusal_reasons {row['refusal_reasons']}")
    allowed = ("empty", "-", "redb-close-only") if row["backend"] == "redb" else ("empty", "-")
    if row["diff"] not in allowed:
        bad.append(f"data-dir diff {row['diff']}")
    if row["diff"] == "-" and not (row["case"] == "C3" and row["command"] == "history-prune"):
        bad.append("call was not hashed")
    return bad


def main():
    rows = {}
    for path in sys.argv[1:]:
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                rows[(row["label"], row["backend"], row["case"], row["command"])] = row
    header = "| case | command | " + " | ".join(f"{b} {lab}" for b in BACKENDS for lab in LABELS) + " |"
    print(header)
    print("|" + "---|" * (2 + len(BACKENDS) * len(LABELS)))
    for case, command in EXPECT:
        cells = [cell(rows.get((lab, b, case, command))) for b in BACKENDS for lab in LABELS]
        short = "plan" if command == "history-prune-plan" else "prune"
        print(f"| {case} {CASES[case]} | {short} | " + " | ".join(cells) + " |")
    print()
    print("Refusal reasons (plan) and errors (prune) per label; one line when both backends agree:")
    print()
    for case, command in EXPECT:
        for lab in LABELS:
            texts = {b: (rows.get((lab, b, case, command)) or {}) for b in BACKENDS}
            shown = {(t.get("refusal_reasons", "?"), t.get("error", "?")) for t in texts.values()}
            for reasons, error in sorted(shown):
                print(f"- {case} {command} {lab}: reasons `{reasons}` error `{error}`")
    print()
    unexpected = 0
    for case, command in EXPECT:
        for b in BACKENDS:
            for lab in LABELS:
                bad = grade(rows.get((lab, b, case, command)), EXPECT[(case, command)][lab])
                unexpected += bool(bad)
                verdict = "ok  " if not bad else "FAIL"
                why = "" if not bad else ": " + "; ".join(bad)
                print(f"CHECK {verdict} {case} {command} {b} {lab}{why}")
    print(f"UNEXPECTED {unexpected}")
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
