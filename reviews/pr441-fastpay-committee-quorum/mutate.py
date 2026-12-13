#!/usr/bin/env python3
"""Revert one committee-quorum line of wallet-proxy/rpc-routing.js in a scratch copy.

Usage: mutate.py <M1|M2> <scratch rpc-routing.js>
Each mutant puts back the fleet-based form that PR #441 removed. The anchor
must occur exactly once; otherwise nothing is written and the exit code is 2.
Prints a unified diff of the change.
"""
import difflib
import sys

MUTANTS = {
    # Certificate votes counted against the proxy's fleet list instead of the committee.
    "M1": (
        "                .filter(validatorId => isFastpayCommitteeMember(committee, validatorId)),\n",
        "                .filter(validatorId => RPC_FLEET.some(entry => entry.validatorId === validatorId)),\n",
    ),
    # Routing/convergence quorum taken from the fleet size instead of the committee.
    "M2": (
        "                const quorum = committee.quorum;\n",
        "                const quorum = bftQuorumThreshold(fleet.length);\n",
    ),
}


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in MUTANTS:
        print(f"usage: {sys.argv[0]} <{'|'.join(MUTANTS)}> <rpc-routing.js>", file=sys.stderr)
        return 2
    name, path = sys.argv[1], sys.argv[2]
    old, new = MUTANTS[name]
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    count = text.count(old)
    if count != 1:
        print(f"{name}: anchor found {count} times (need exactly 1); not applied", file=sys.stderr)
        return 2
    mutated = text.replace(old, new)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(mutated)
    sys.stdout.writelines(
        difflib.unified_diff(
            text.splitlines(keepends=True),
            mutated.splitlines(keepends=True),
            "a/wallet-proxy/rpc-routing.js",
            "b/wallet-proxy/rpc-routing.js",
            n=1,
        )
    )
    print(f"{name}: applied 1 replacement")
    return 0


if __name__ == "__main__":
    sys.exit(main())
