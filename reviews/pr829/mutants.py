#!/usr/bin/env python3
"""Test-code mutants and red trees for the PR #829 review (postfiatl1v2 crates/execution/src/fastswap.rs).

Usage:
  mutants.py list                      print "ID<TAB>EXPECT<TAB>description" per mutant; EXPECT is "kill", or
                                       "equivalent" for a mutant that cannot change any assertion (reason in
                                       its description), which must SURVIVE
  mutants.py apply ID FILE             apply mutant ID to FILE in place (old text must occur exactly once)
  mutants.py check FILE                every mutant's old text occurs exactly once in FILE (exit 1 if not)
  mutants.py red-revert FILE           replace the PR's fixpoint price_settlement_half with a one-shot version
                                       (the pricing the base test used: measure once with the old fees)
  mutants.py red-base BASEFILE HEADFILE
                                       insert the PR's new test + its two helpers (from HEADFILE) into the base
                                       file before fixture(), then red-revert the helper; base's existing test
                                       is left as it is
Exit 0 on success; 1 on a missing/ambiguous match; 2 on usage errors.
"""
import sys

ONESHOT_OLD = """        let mut half = 0;
        loop {
            let bytes = serde_json::to_vec(&(&*signed, cert, cert)).unwrap().len() as u64;
            let next = (bytes.div_ceil(512) + 34 * 16 + 500 + 37).div_ceil(2);
            if next == half {
                return half;
            }
            half = next;
            signed.intent.party_0.fee_burn_pft = half;
            signed.intent.party_1.fee_burn_pft = half;
        }
"""
ONESHOT_NEW = """        let bytes = serde_json::to_vec(&(&*signed, cert, cert)).unwrap().len() as u64;
        let half = (bytes.div_ceil(512) + 34 * 16 + 500 + 37).div_ceil(2);
        signed.intent.party_0.fee_burn_pft = half;
        signed.intent.party_1.fee_burn_pft = half;
        half
"""

NEW_START = "    #[test]\n    fn fee_schedule_v1_fastswap_settlement_fee_at_a_512_byte_step() {\n"
FIXTURE = "    fn fixture() -> Fixture {\n"

# Equivalence checks: candidate edits that cannot change any assertion (reasons in the descriptions). The runner
# applies them like mutants but reports them as EQUIV_RESULT, requires them to survive, and keeps them out of the
# mutant set, which must be killed in full.
EQUIVALENT = {"M4", "M8"}

MUTANTS = [
    ("M1", "price_settlement_half: party_1 fee not written",
     "            signed.intent.party_0.fee_burn_pft = half;\n            signed.intent.party_1.fee_burn_pft = half;\n        }\n",
     "            signed.intent.party_0.fee_burn_pft = half;\n        }\n"),
    ("M2", "price_settlement_half: fixed term 37 -> 36 (prices one atom low on even sums)",
     "            let next = (bytes.div_ceil(512) + 34 * 16 + 500 + 37).div_ceil(2);\n",
     "            let next = (bytes.div_ceil(512) + 34 * 16 + 500 + 36).div_ceil(2);\n"),
    ("M3", "price_settlement_half: div_ceil(2) -> / 2 (floor of an odd floor)",
     "            let next = (bytes.div_ceil(512) + 34 * 16 + 500 + 37).div_ceil(2);\n",
     "            let next = (bytes.div_ceil(512) + 34 * 16 + 500 + 37) / 2;\n"),
    ("M4", "512-step test: second signature left randomized (not zeroed); equivalent: pad is computed from the length "
     "measured after this line and authorization_1 is never padded, so every assertion sees the same pinned remainder",
     "            signed.authorization_1.signature.fill(0);\n",
     ""),
    ("M5", "512-step test: padding byte 10 -> 9 (one JSON digit, pads nothing)",
     "            signed.authorization_0.signature[..pad].fill(10);\n",
     "            signed.authorization_0.signature[..pad].fill(9);\n"),
    ("M6", "512-step test: party_1 negative check uses half instead of half - 1",
     "            signed.intent.party_1.fee_burn_pft = half - 1;\n            assert!(check_fastswap_fee(&signed, settlement, 10, Some(10)).is_err());\n        }\n",
     "            signed.intent.party_1.fee_burn_pft = half;\n            assert!(check_fastswap_fee(&signed, settlement, 10, Some(10)).is_err());\n        }\n"),
    ("M7", "price_settlement_half: returns the first priced half without re-measuring (fields set once)",
     "            if next == half {\n                return half;\n            }\n",
     "            if half != 0 {\n                return half;\n            }\n"),
    ("M8", "512-step test: odd-step-count parity correction removed; equivalent for this fixture: the signatures are "
     "zeroed and the keys seeded, so the length is fixed and the step count is already odd at both remainders "
     "(the test's own pinned.div_ceil(512) % 2 == 1 assert still passes without the branch)",
     "            if (unpadded + pad).div_ceil(512) % 2 == 0 {\n                pad += 512;\n            }\n",
     ""),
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
    if len(argv) >= 2 and argv[1] == "list":
        for mid, desc, _, _ in MUTANTS:
            print(f"{mid}\t{'equivalent' if mid in EQUIVALENT else 'kill'}\t{desc}")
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
        once(text, ONESHOT_OLD, "red-revert")
        print(f"all {len(MUTANTS)} mutants + red-revert match exactly once")
        return 0
    if len(argv) == 3 and argv[1] == "red-revert":
        def revert(text):
            once(text, ONESHOT_OLD, "red-revert")
            return text.replace(ONESHOT_OLD, ONESHOT_NEW, 1)

        rw(argv[2], revert)
        return 0
    if len(argv) == 4 and argv[1] == "red-base":
        with open(argv[3], encoding="utf-8", newline="") as f:
            head = f.read()
        once(head, NEW_START, "red-base new test start")
        once(head, FIXTURE, "red-base head fixture()")
        block = head[head.index(NEW_START):head.index(FIXTURE)]

        def insert(text):
            once(text, FIXTURE, "red-base base fixture()")
            if NEW_START in text:
                print("red-base: base already has the new test", file=sys.stderr)
                sys.exit(1)
            return text.replace(FIXTURE, block + FIXTURE, 1)

        rw(argv[2], insert)
        return main([argv[0], "red-revert", argv[2]])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
