#!/usr/bin/env python3
"""Five safety-check mutants for the PR #953 review (used by mutants.sh).

  mutate.py list                   -> one "id|file|why" line per mutant
  mutate.py apply  <id> <file>     -> replace the original text (exactly once); print its 1-based line
  mutate.py revert <id> <file>     -> replace the mutant text back (must occur exactly once); print its line
Exit 1 if the text to replace does not occur exactly once.
"""

import sys

V2 = "crates/consensus_cobalt/src/v2"
MUTANTS = {
    "M1": (
        f"{V2}/handover.rs",
        "BLK-3 FastPay quorum floor(2n/3)+1 lowered to floor(2n/3)",
        "(2 * self.members.len()) / 3 + 1",
        "(2 * self.members.len()) / 3",
    ),
    "M2": (
        f"{V2}/handover.rs",
        "verify_finality_quorum: duplicate signer no longer refused (still counted once)",
        "if !seen.insert(vote.validator_id) {\n"
        "                return Err(HandoverError::DuplicateSigner);\n"
        "            }",
        "seen.insert(vote.validator_id);",
    ),
    "M3": (
        f"{V2}/start_state.rs",
        "start approval: signer positions only non-decreasing (same position may sign twice)",
        "if prev_pos.is_some_and(|p| sig.position <= p) {",
        "if prev_pos.is_some_and(|p| sig.position < p) {",
    ),
    "M4": (
        f"{V2}/start_state.rs",
        "strict Base64: non-zero trailing bits after one data byte accepted",
        "if !is_last || q[3] != b'=' || (b & 0x0f) != 0 {",
        "if !is_last || q[3] != b'=' {",
    ),
    "M5": (
        f"{V2}/start_state.rs",
        "cobalt.state SBK1 decode: exact round-trip canonicality check removed",
        "if state.to_sbk1_rows() != *rows {",
        "if false && state.to_sbk1_rows() != *rows {",
    ),
}


def swap(path, old, new):
    text = open(path, encoding="utf-8").read()
    n = text.count(old)
    if n != 1:
        print(f"expected exactly one occurrence, found {n}", file=sys.stderr)
        return 1
    print(text[: text.index(old)].count("\n") + 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new, 1))
    return 0


def main(argv):
    if argv[1:] == ["list"]:
        for mid, (path, why, _, _) in MUTANTS.items():
            print(f"{mid}|{path}|{why}")
        return 0
    if len(argv) == 4 and argv[1] in ("apply", "revert") and argv[2] in MUTANTS:
        _, _, old, new = MUTANTS[argv[2]]
        return swap(argv[3], old, new) if argv[1] == "apply" else swap(argv[3], new, old)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
