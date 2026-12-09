#!/usr/bin/env python3
"""Resolve the PR #615 / PR #618 add/add conflict in governance_history_manifest_tests.rs.

Both PRs insert new #[test] fns at the same place (#615: two, #618: one). Resolution: take
the file as it is on the branch being merged INTO (ours, which already holds the first PR's
tests), and insert the other PR's test fn(s) verbatim, in their original order (copied from
the other PR's head file), right before the anchor test both PRs inserted in front of.
Prints what it did; exits 1 if any step is ambiguous.

Usage: resolve_tests.py <ours-file> <other-pr-file> <other-test-fn-name[,name...]> <output-file>
"""

import re
import sys

ANCHOR = "    #[test]\n    fn history_prune_recover_completes_pending_prune_after_checkpoint_write()"


def test_block(text, name):
    start = text.find(f"    #[test]\n    fn {name}(")
    if start < 0 or text.count(f"    fn {name}(") != 1:
        sys.exit(f"resolve: test fn {name} not found exactly once in the other PR file")
    nxt = re.compile(r"^    #\[test\]$", re.M).search(text, start + 1)
    if not nxt:
        sys.exit("resolve: no following #[test] after the other PR's test")
    return text[start : nxt.start()]


def main():
    ours_path, other_path, names, out_path = sys.argv[1:5]
    ours = open(ours_path, encoding="utf-8").read()
    other = open(other_path, encoding="utf-8").read()
    if "<<<<<<<" in ours or ">>>>>>>" in ours:
        sys.exit("resolve: ours file still contains conflict markers (pass the clean side)")
    if ours.count(ANCHOR) != 1:
        sys.exit("resolve: anchor test not found exactly once in ours")
    blocks = ""
    for name in names.split(","):
        if f"    fn {name}(" in ours:
            sys.exit(f"resolve: {name} already present in ours")
        block = test_block(other, name)
        blocks += block
        print(f"resolve: inserting {name} ({block.count(chr(10))} lines)")
    out = ours.replace(ANCHOR, blocks + ANCHOR, 1)
    open(out_path, "w", encoding="utf-8").write(out)
    print("resolve: inserted before history_prune_recover_completes_pending_prune_after_checkpoint_write")


if __name__ == "__main__":
    main()
