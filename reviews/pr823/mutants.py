#!/usr/bin/env python3
"""Production-code mutants for the PR #823 review (postfiatl1v2 crates/node/src/lifecycle_queries.rs,
transfer_fee_quote retry). Line numbers refer to the file at the PR head ca1c408c.

Usage:
  mutants.py list                  print "ID<TAB>EXPECT<TAB>description" per mutant; EXPECT is "kill", or
                                   "survive" for a mutant predicted to survive the PR's seven tests (a disclosed
                                   gap; the proposed gap test is named in its description)
  mutants.py apply ID FILE         apply mutant ID to FILE in place (old text must occur exactly once)
  mutants.py check FILE            every mutant's old text occurs exactly once in FILE (exit 1 if not)
Exit 0 on success; 1 on a missing/ambiguous match; 2 on usage errors.
"""
import sys

SURVIVE = {"M7"}

MUTANTS = [
    ("M1", "L3175: retry no longer entered for bad_key_epoch (code list back to bad_sequence | fee_too_low)",
     '                "bad_sequence" | "bad_key_epoch" | "fee_too_low"\n',
     '                "bad_sequence" | "fee_too_low"\n'),
    ("M2", "L3175: retry no longer entered for fee_too_low (prepaid key edit case)",
     '                "bad_sequence" | "bad_key_epoch" | "fee_too_low"\n',
     '                "bad_sequence" | "bad_key_epoch"\n'),
    ("M3", "L3204: root control counted as used only below the root sequence (<= -> <)",
     "                    .is_some_and(|auth| tx.sequence <= auth.root_sequence());\n",
     "                    .is_some_and(|auth| tx.sequence < auth.root_sequence());\n"),
    ("M4", "L3204: next root sequence (root_sequence()+1) also dropped (<= r -> <= r + 1)",
     "                    .is_some_and(|auth| tx.sequence <= auth.root_sequence());\n",
     "                    .is_some_and(|auth| tx.sequence <= auth.root_sequence() + 1);\n"),
    ("M5", "L3206: key edits also decremented from the sender's pending count (!is_key_edit() dropped)",
     "                if used && tx.source == options.from && !tx.operation.is_key_edit() {\n",
     "                if used && tx.source == options.from {\n"),
    ("M6", "L3206: decrement no longer limited to the quoted sender (tx.source == options.from dropped)",
     "                if used && tx.source == options.from && !tx.operation.is_key_edit() {\n",
     "                if used && !tx.operation.is_key_edit() {\n"),
    ("M7", "L3198-3200: non-root asset transactions dropped from the retry copy too (return true -> false); "
     "predicted SURVIVOR: no PR test lists a non-root-authority asset transaction; proposed gap test: a committed "
     "appointment plus a live everyday-key asset transaction must still be priced in the retry",
     "                if !tx.uses_root_authority() {\n                    return true;\n                }\n",
     "                if !tx.uses_root_authority() {\n                    return false;\n                }\n"),
    ("M8", "L3198: every asset transaction kept in the retry copy (root controls never skipped; base behaviour "
     "of the retain for asset entries)",
     "                if !tx.uses_root_authority() {\n",
     "                if true || !tx.uses_root_authority() {\n"),
]


def once(text, old, label):
    n = text.count(old)
    if n != 1:
        print(f"{label}: old text found {n} times (need exactly 1)", file=sys.stderr)
        sys.exit(1)


def rw(path, fn):
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    new = fn(text)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(new)


def main(argv):
    if len(argv) == 2 and argv[1] == "list":
        for mid, desc, _, _ in MUTANTS:
            print(f"{mid}\t{'survive' if mid in SURVIVE else 'kill'}\t{desc}")
        return 0
    if len(argv) == 4 and argv[1] == "apply":
        hit = [m for m in MUTANTS if m[0] == argv[2]]
        if not hit:
            print(f"unknown mutant {argv[2]}", file=sys.stderr)
            return 2
        mid, _, old, new = hit[0]

        def apply(text):
            once(text, old, mid)
            return text.replace(old, new, 1)

        rw(argv[3], apply)
        return 0
    if len(argv) == 3 and argv[1] == "check":
        with open(argv[2], encoding="utf-8", newline="") as f:
            text = f.read()
        for mid, _, old, _ in MUTANTS:
            once(text, old, mid)
        print(f"all {len(MUTANTS)} mutants match exactly once")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
