"""Red-tree shim for the PR #780 review (darkmatter-sudo), applied to crates/execution/src
of the reconstructed base (merge base 96acde6c + the PR's test-file changes).

The PR's tests use two items the PR adds to non-test source: the test-only counter
crate::SP1_VERIFY_CALLS (nav_sp1_verifier.rs) and the pure quote function
crate::fastlane_primary::deposit_floor_v1 (fastlane_primary.rs). Without them the red tree
does not compile, so this shim adds exactly those two items, copied verbatim from the PR
head, and nothing else:
  1. the #[cfg(test)] thread_local SP1_VERIFY_CALLS, and one #[cfg(test)] increment before
     each Groth16Verifier::verify( call (base has 2 such calls; head has 1 after its refactor);
  2. head's pub fn deposit_floor_v1 (a quote; no execution path at base calls it).
No execution path, check order or fee rule of the base is changed. Every anchor must occur
exactly once (else exit 1). The inserted text is printed so the run log carries it verbatim.
Usage: python3 -I red-shim.py <crates/execution/src dir> <head deposit_floor_v1 source file>
"""

import os
import sys

COUNTER = """
#[cfg(test)]
thread_local! {
    static SP1_VERIFY_CALLS: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}
"""
BUMP = "    #[cfg(test)]\n    SP1_VERIFY_CALLS.set(SP1_VERIFY_CALLS.get() + 1);\n"


def insert(path, anchor, text, before=True, count=1):
    src = open(path).read()
    n = src.count(anchor)
    if n != count:
        sys.exit(f"anchor occurs {n} times (want {count}) in {path}: {anchor[:60]!r}")
    src = src.replace(anchor, text + anchor if before else anchor + text)
    open(path, "w").write(src)
    print(f"SHIM {os.path.basename(path)}: inserted {'before' if before else 'after'} "
          f"{count} x {anchor.strip()[:70]!r}:")
    for line in text.rstrip("\n").split("\n"):
        print(f"SHIM |{line}")


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    d, floor_src = argv[1], argv[2]
    nav = os.path.join(d, "nav_sp1_verifier.rs")
    insert(nav, "use sp1_verifier::{Groth16Verifier, GROTH16_VK_BYTES};\n", COUNTER, before=False)
    insert(nav, "    Groth16Verifier::verify(\n", BUMP, before=True, count=2)
    floor = open(floor_src).read()
    if not floor.startswith("/// Quote both deposit forms") or floor.count("pub fn deposit_floor_v1") != 1:
        sys.exit("unexpected deposit_floor_v1 source")
    insert(os.path.join(d, "fastlane_primary.rs"),
           "pub fn execute_fastlane_primary_transaction_with_compatibility(\n", floor + "\n", before=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
