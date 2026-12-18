#!/usr/bin/env python3
"""Mutants of wallet-proxy/rpc-routing.js at PR #796 head 6f29f8f4.

Usage: mutants.py list                 -> "<id> <head line> <what>" per mutant
       mutants.py apply <id> <file>    -> rewrite <file> with that one mutant; prints the before/after line(s)
Each mutant is an exact head text that must occur exactly once (exit 3 otherwise). The runner restores the
file with git checkout after every mutant and checks its sha256 against the head blob.
"""

import sys

MUTANTS = [
    (
        "M01",
        "PROPOSER_TIP_MAX_LEAD_BLOCKS 1n -> 2n (a single report may lead the quorum by 2)",
        "const PROPOSER_TIP_MAX_LEAD_BLOCKS = 1n;",
        "const PROPOSER_TIP_MAX_LEAD_BLOCKS = 2n;",
    ),
    (
        "M02",
        "PROPOSER_TIP_MAX_LEAD_BLOCKS 1n -> 0n (no single-report lead)",
        "const PROPOSER_TIP_MAX_LEAD_BLOCKS = 1n;",
        "const PROPOSER_TIP_MAX_LEAD_BLOCKS = 0n;",
    ),
    (
        "M03",
        "quorumObservedTipHeight(): heights[quorum - 1] -> heights[quorum] (off by one rank)",
        "const leadLimit = heights[quorum - 1] + PROPOSER_TIP_MAX_LEAD_BLOCKS;",
        "const leadLimit = (heights[quorum] ?? heights[quorum - 1]) + PROPOSER_TIP_MAX_LEAD_BLOCKS;",
    ),
    (
        "M04",
        "quorumObservedTipHeight(): accept one report fewer than a quorum",
        "if (heights.length < quorum) return null;",
        "if (heights.length < quorum - 1) return null;",
    ),
    (
        "M05",
        "recordObservedTipHeight(): drop the isFleetValidatorEndpoint filter (replicas count)",
        "        if (!isFleetValidatorEndpoint(endpoint)) return;\n",
        "",
    ),
    (
        "M06",
        "pruneStaleValidatorTips(): never delete stale reports",
        "if (!isTipObservationFresh(observation, now)) validatorTipHeights.delete(key);",
        "if (false) validatorTipHeights.delete(key);",
    ),
    (
        "M07",
        "recordObservedTipHeight(): an equal height no longer refreshes the report time (>= -> >)",
        "if (!previous || height >= previous.height) {",
        "if (!previous || height > previous.height) {",
    ),
    (
        "M08",
        "isTipObservationFresh(): TTL bound <= -> < (age exactly TTL counts as stale)",
        "return ageMs >= 0 && ageMs <= PROPOSER_TIP_TTL_MS;",
        "return ageMs >= 0 && ageMs < PROPOSER_TIP_TTL_MS;",
    ),
    (
        "M09",
        "isTipObservationFresh(): drop the ageMs >= 0 guard (backward clock step keeps reports)",
        "return ageMs >= 0 && ageMs <= PROPOSER_TIP_TTL_MS;",
        "return ageMs <= PROPOSER_TIP_TTL_MS;",
    ),
    (
        "M10",
        "quorumObservedTipHeight(): take the highest report, no lead cap",
        "return heights.find((height) => height <= leadLimit);",
        "return heights[0];",
    ),
    (
        "M11",
        "quorumObservedTipHeight(): sort ascending instead of descending",
        "heights.sort((a, b) => (a > b ? -1 : a < b ? 1 : 0));",
        "heights.sort((a, b) => (a > b ? 1 : a < b ? -1 : 0));",
    ),
]


def line_of(text, needle):
    return text[: text.index(needle)].count("\n") + 1


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        for mid, what, _old, _new in MUTANTS:
            print(f"{mid} {what}")
        return 0
    if len(sys.argv) != 4 or sys.argv[1] != "apply":
        print(__doc__, file=sys.stderr)
        return 2
    mid, path = sys.argv[2], sys.argv[3]
    found = [m for m in MUTANTS if m[0] == mid]
    if not found:
        print(f"unknown mutant {mid}", file=sys.stderr)
        return 2
    _mid, what, old, new = found[0]
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    count = text.count(old)
    if count != 1:
        print(f"MUTANT {mid} text occurs {count} times (want 1)", file=sys.stderr)
        return 3
    start = line_of(text, old)
    end = start + old.rstrip("\n").count("\n")
    print(f"MUTANT {mid} {what}: head L{start}" + (f"-L{end}" if end != start else ""))
    mutated = text.replace(old, new, 1)
    before = text.split("\n")
    after = mutated.split("\n")
    for i in range(start, end + 1):
        print(f"MUTANT {mid}   - L{i}: {before[i - 1]}")
    new_end = start + new.rstrip("\n").count("\n") if new else start - 1
    for i in range(start, new_end + 1):
        print(f"MUTANT {mid}   + L{i}: {after[i - 1]}")
    if not new:
        print(f"MUTANT {mid}   + (line removed)")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(mutated)
    return 0


if __name__ == "__main__":
    sys.exit(main())
