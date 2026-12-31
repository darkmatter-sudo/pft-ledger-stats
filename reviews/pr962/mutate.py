#!/usr/bin/env python3
"""Safety-check mutants for the PR #962 review (used by mutants.sh), in crates/consensus_cobalt/src/v2/.

  mutate.py list                   -> one "id|file|why" line per mutant
  mutate.py apply  <id> <file>     -> replace the original text (exactly once); print its 1-based line
  mutate.py revert <id> <file>     -> replace the mutant text back (must occur exactly once); print its line
Exit 1 if the text to replace does not occur exactly once.
"""

import sys

SLOTS = "crates/consensus_cobalt/src/v2/slots.rs"
SYNC = "crates/consensus_cobalt/src/v2/sync.rs"
MUTANTS = {
    "M1": (
        SLOTS,
        "from_stored_state_at: cold/disk load enters with AlreadyVerified (public entry skips ML-DSA-87)",
        "            now_ms,\n            TrustStored::VerifyAll,\n",
        "            now_ms,\n            TrustStored::AlreadyVerified,\n",
    ),
    "M2": (
        SLOTS,
        "verify: live peer intake skips ML-DSA-87 (verify_frame called with AlreadyVerified)",
        "self.verify_frame(parsed, TrustStored::VerifyAll)",
        "self.verify_frame(parsed, TrustStored::AlreadyVerified)",
    ),
    "M3": (
        SLOTS,
        "from_stored_state_with_trust: first recover pass always AlreadyVerified (trust arg ignored)",
        "Self::recover(genesis, signer, known_keys, stored, check, trust)?",
        "Self::recover(genesis, signer, known_keys, stored, check, TrustStored::AlreadyVerified)?",
    ),
    "M4": (
        SYNC,
        "restore_sync: known_keys id/public-key binding never checked",
        "if trust == TrustStored::VerifyAll && ValidatorId::from_public_key",
        "if false && ValidatorId::from_public_key",
    ),
    "M5": (
        SYNC,
        "restore_sync: stored SignedTrustView signatures never verified",
        "            if trust == TrustStored::VerifyAll {\n                SignedTrustView::decode",
        "            if false {\n                SignedTrustView::decode",
    ),
    "M6": (
        SLOTS,
        "recover: a recovered fetched Amendment frame no longer marks prune_amendments_dirty",
        "                    engine.prune_amendments_dirty = true;\n",
        "                    // review mutant M6: recovered amendment no longer dirties\n",
    ),
    "M7": (
        SYNC,
        "prune_finalized_outcome: Unchanged fast path ignores prune_amendments_dirty",
        "            && newly_pruned.is_empty()\n            && !self.prune_amendments_dirty\n        {\n"
        "            return Ok(PruneOutcome::Unchanged);",
        "            && newly_pruned.is_empty()\n        {\n            return Ok(PruneOutcome::Unchanged);",
    ),
    "M8": (
        SYNC,
        "prune_finalized_outcome: Unchanged fast path ignores already-expired CHECKs (has_prunable_checks)",
        "        if !checks_through_advances\n            && !has_prunable_checks\n",
        "        if !checks_through_advances\n",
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
