#!/usr/bin/env python3
"""Mutate prune_finalized_fastpay_records (PR #659, 13437877) in a postfiatl1v2 checkout.

Modes:
  revert-reveal-pruning  remove the `if !ledger.fastpay_recovery_reveals.is_empty() { ... }`
                         block that #659 added (the only lines that prune reveals)
  prune-all-reveals      control: keep the block but drop every reveal, decided or not
The block must occur exactly once; anything else is an error (exit 2). Prints the diff.
Usage: mutate.py <checkout-dir> <mode>
"""

import difflib
import pathlib
import sys

PATH = "crates/execution/src/owned_transfer_recovery.rs"
BLOCK = """    if !ledger.fastpay_recovery_reveals.is_empty() {
        let decided: BTreeSet<_> = ledger.fastpay_version_fences.iter().map(|f| f.lock_id.as_str()).collect();
        ledger.fastpay_recovery_reveals.retain(|r| {
            !decided.contains(r.lock_id.as_str()) && !r.certificate.inputs().iter().any(|i|
                spent.contains(&(i.id.clone(), i.version)))
        });
    }
"""
PRUNE_ALL = """    if !ledger.fastpay_recovery_reveals.is_empty() {
        let _ = (&spent, ledger.fastpay_version_fences.len());
        ledger.fastpay_recovery_reveals.clear();
    }
"""
MODES = {"revert-reveal-pruning": "", "prune-all-reveals": PRUNE_ALL}


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[2] not in MODES:
        print(__doc__)
        return 2
    target = pathlib.Path(sys.argv[1]) / PATH
    text = target.read_text()
    count = text.count(BLOCK)
    if count != 1:
        print(f"MUTANT NOT APPLIED: block found {count} times in {PATH}")
        return 2
    new = text.replace(BLOCK, MODES[sys.argv[2]])
    target.write_text(new)
    sys.stdout.writelines(
        difflib.unified_diff(
            text.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{PATH}", f"b/{PATH}"
        )
    )
    print(f"MUTANT APPLIED: {sys.argv[2]} in {PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
