#!/usr/bin/env python3
# ruff: noqa: E501  (exact source lines of the PR are matched verbatim and cannot be wrapped)
"""Revert one of the three PR #919 storage guards in a head workspace (production code only; tests untouched).

Usage: python3 -I guards_pr919.py <workspace> <G1|G2|G3|restore>
Each replacement must match exactly once. The original files are saved as <file>.pr919-orig and put back by
`restore` (byte for byte, checked by sha256).
"""
import hashlib
import sys
from pathlib import Path

LIB = "crates/storage/src/lib.rs"
TXN = "crates/storage/src/transactional.rs"
COMMIT = "crates/node/src/storage_commit.rs"

GUARDS = {
    "G1": ("file store: merge_appended_receipt appends the exact duplicate after an acceptance", [
        (LIB, """        if rejected_amendment_replay(existing, &receipt) {
            receipts.push(receipt);
            return Ok(());
        }
""", ""),
    ]),
    "G2": ("transactional store: replay pair allowed + seen_accepted in history and transition", [
        (TXN, "    let mut seen_accepted = false;\n", ""),
        (TXN, """                    && (seen_accepted || previous.receipt.accepted || !occurrence.receipt.accepted)
                    && !super::rejected_amendment_replay(&previous.receipt, &occurrence.receipt)
""", """                    && (previous.receipt.accepted || !occurrence.receipt.accepted)
"""),
        (TXN, "        seen_accepted |= occurrence.receipt.accepted;\n", ""),
        (TXN, "    let seen_accepted = history.occurrences.iter().any(|o| o.receipt.accepted);\n", ""),
        (TXN, """        || (!seen_accepted && !previous.receipt.accepted && receipt.accepted)
        || super::rejected_amendment_replay(&previous.receipt, receipt)
""", """        || (!previous.receipt.accepted && receipt.accepted)
"""),
    ]),
    "G3": ("crash recovery: existing_commit_suffix matches the duplicate occurrence per block", [
        (COMMIT, None, None),  # filled below: the whole `if final_receipt.code == "duplicate_amendment"` block
    ]),
}


def g3_block(text):
    start = text.index('            // Each independently signed duplicate has the same ID and result.\n')
    end = text.index('            if existing == final_receipt {\n', start)
    return text[start:end]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    ws, which = Path(sys.argv[1]), sys.argv[2]
    if which == "restore":
        for rel in (LIB, TXN, COMMIT):
            orig = ws / (rel + ".pr919-orig")
            if orig.exists():
                (ws / rel).write_bytes(orig.read_bytes())
                orig.unlink()
                print(f"restored {rel} sha256={sha(ws / rel)[:16]}")
        return 0
    desc, edits = GUARDS[which]
    print(f"{which}: revert {desc}")
    for rel, old, new in edits:
        path = ws / rel
        orig = ws / (rel + ".pr919-orig")
        if not orig.exists():
            orig.write_bytes(path.read_bytes())
        text = path.read_text()
        if old is None:
            old, new = g3_block(text), ""
        n = text.count(old)
        if n != 1:
            print(f"{which}: pattern matched {n} times in {rel}", file=sys.stderr)
            return 2
        path.write_text(text.replace(old, new))
        print(f"  {rel}: -{old.count(chr(10))} +{new.count(chr(10))} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
