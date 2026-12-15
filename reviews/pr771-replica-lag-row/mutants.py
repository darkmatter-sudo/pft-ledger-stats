"""Mutants of the lines PR #771 changes in benchmarks/live-network/run (head b4e85a00, L320-L322).

Usage: python3 -I mutants.py list
       python3 -I mutants.py apply <run file> <id>   (rewrites the file in place)
Each mutant's old text must occur exactly once in the head file; apply exits 3 otherwise.
"""

import sys

IF = "    if replicas:\n"
MAX = "        worst = max((s[LAG_FIELD] for s in replica_samples), default=None)\n"

# id, old text, new text, note
MUTANTS = [
    ("M1", IF, "    if replica_samples:\n", "revert the guard to the base condition"),
    ("M2", IF, "    if True:\n", "write the row even with no replicas configured"),
    ("M3", IF, "    if len(replicas) > 1:\n", "only for two or more replicas"),
    ("M4", MAX, MAX.replace("default=None", "default=0"), "empty set reports lag 0"),
    ("M5", MAX, MAX.replace("default=None", "default=-1"), "empty set reports lag -1"),
    (
        "M6",
        MAX,
        MAX.replace("replica_samples)", "replica_samples if s[LAG_FIELD])"),
        "drop lag-0 samples from the max (truthiness slip)",
    ),
    ("M7", MAX, MAX.replace("max(", "min("), "min instead of max"),
    ("M8", IF, '    if config.get("replicas") is not None:\n', "row for an empty replicas list too"),
    ("M9", IF, "    if replicas or replica_samples:\n", "redundant extra condition"),
    ("M10", IF, "    if replicas and validators:\n", "redundant extra condition"),
]


def apply(path, mutant_id):
    _, old, new, _ = next(m for m in MUTANTS if m[0] == mutant_id)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    count = text.count(old)
    if count != 1:
        print(f"{mutant_id}: old text occurs {count} times, expected 1", file=sys.stderr)
        sys.exit(3)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new))


if __name__ == "__main__":
    if sys.argv[1] == "list":
        for mid, old, new, note in MUTANTS:
            print(f"{mid}\t{old.strip()}\t->\t{new.strip()}\t# {note}")
    else:
        apply(sys.argv[2], sys.argv[3])
