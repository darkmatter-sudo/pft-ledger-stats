#!/usr/bin/env python3
"""Remove the validation rules PR #884 adds, one at a time, and run the PR's new test file against each mutant.

Usage (cwd = a postfiatl1v2 clone checked out at the PR head, PYTHONPATH=python):
    python3 mutants_pr884.py <python>
Each mutant replaces exactly one rule of python/postfiat_rpc/compact_votes.py with a no-op (the occurrence must be
unique), runs `<python> -m pytest -q python/tests/test_profile_block_votes.py`, records the failing test ids and
restores the file byte for byte. A mutant is killed when at least one test fails. Prints one table row per mutant,
then "MUTANT_RESULT mutants=N killed=K survived=<ids>"; exit 0 only if every mutant is killed and the file is
restored.
"""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

SRC = Path("python/postfiat_rpc/compact_votes.py")
TEST = "python/tests/test_profile_block_votes.py"

# id, rule removed, exact text, replacement
MUTANTS = [
    ("M01", "precommit reference must equal {certificate_id, signer_positions} of the commit",
     'certificate["precommit"] != reference', "False"),
    ("M02", "header certificate_id must equal the precommit certificate_id",
     'header["certificate_id"] != qc["certificate_id"]', "False"),
    ("M03", "block certificate registry_root must equal the registry",
     'certificate["registry_root"] != registry["registry_root"]', "False"),
    ("M04", "block certificate validators must equal the registry names",
     'or certificate["validators"] != names or certificate["quorum"]', 'or certificate["quorum"]'),
    ("M05", "block certificate quorum must equal the precommit quorum",
     'certificate["quorum"] != qc["quorum"]', "False"),
    ("M06", "the referenced QC must be a precommit",
     'qc["phase"] != "precommit"', "False"),
    ("M07", "precommit round height must equal the block height",
     'qc["round"]["height"] != height', "False"),
    ("M08", "precommit block height must equal the block height",
     'qc["block"]["height"] != height', "False"),
    ("M09", "precommit block_id must equal the header block_hash",
     'qc["block"]["block_id"] != header["block_hash"]', "False"),
    ("M10", "a precommit reference may not also carry votes / vote_set",
     'if "votes" in certificate or "vote_set" in certificate:', "if False:"),
    ("M11", "a precommit reference needs a consensus_v2_commit",
     'if not header.get("consensus_v2_commit"):', "if False:"),
    ("M12", "registry keys must have the public key size of the vote scheme",
     'or len(r["public_key_hex"]) != 2 * key_bytes', ""),
    ("M13", "registry key algorithm must equal the vote scheme",
     'r["algorithm_id"] != scheme or ', ""),
    ("M14", "vote tags must equal the registry scheme's tag",
     "if any(tag != vote_tag for _, tag, _ in votes):", "if False:"),
    ("M15", "a block before activation may not name a precommit",
     'if "vote_set" in certificate or "precommit" in certificate:', 'if "vote_set" in certificate:'),
]


def main():
    python = sys.argv[1] if len(sys.argv) > 1 else sys.executable
    original = SRC.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    text = original.decode()
    survived = []
    print(f"compact_votes.py sha256 {digest}")
    print("| id | rule removed | failing tests | killed |")
    print("|---|---|---|---|")
    try:
        for mid, rule, old, new in MUTANTS:
            if text.count(old) != 1:
                print(f"| {mid} | {rule} | mutation text found {text.count(old)} times | ERROR |")
                survived.append(mid)
                continue
            SRC.write_text(text.replace(old, new))
            r = subprocess.run([python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rf", TEST],
                               capture_output=True, text=True)
            failed = sorted(set(re.findall(r"^FAILED (.+?)(?: - .*)?$", r.stdout, re.M)))
            summary = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
            killed = bool(failed) and r.returncode == 1 and f"{len(failed)} failed" in summary
            if not killed:
                survived.append(mid)
            names = ", ".join(f.split("::", 1)[1] for f in failed) or "none"
            print(f"| {mid} | {rule} | {len(failed)}: {names} | {'yes' if killed else 'NO'} |")
            print(f"{mid} pytest: {summary}")
    finally:
        SRC.write_bytes(original)
    restored = hashlib.sha256(SRC.read_bytes()).hexdigest() == digest
    print(f"compact_votes.py restored: {'yes' if restored else 'NO'}")
    print(f"MUTANT_RESULT mutants={len(MUTANTS)} killed={len(MUTANTS) - len(survived)} "
          f"survived={','.join(survived) or 'none'}")
    sys.exit(0 if restored and not survived else 1)


if __name__ == "__main__":
    main()
