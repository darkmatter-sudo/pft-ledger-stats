"""Mutants for postfiatorg/postfiatl1v2 PR #780 (fee-schedule-v1 checks), applied to
crates/execution/src/<file> at the PR head (1d95fbcddaf169d973242266845be6249e996bc7).

Every edit's old text must occur exactly once in its file (else exit 1, nothing written).
Usage:
  python3 -I mutants.py list <crates/execution/src dir>        id, kind, file:line, description
  python3 -I mutants.py apply <id> <crates/execution/src dir>  rewrite the target file in place
"""

import os
import sys

FLOOR_PRE = "                    if let Err((code, message)) = check_reserve_nav_floor(op, scale) {\n"
NAV_FREE = ("        } else if v1 && matches!(transaction.unsigned.operation,"
            " AssetTransactionOperation::NavReserveSubmit(_)) {\n")
DEFER = ("                    let proof = ReserveProof { profile, operation, kind };\n"
         "                    if compatibility.fee_schedule_v1_active(block_height) {\n")
DEP_CMP = "            .is_none_or(|required| signed.deposit.fee_pft < required)\n"
APPROVAL = "        && DepositWitness::decode(signature).is_ok_and(|witness| witness.everyday.is_some());\n"
RECORD = "    if !gate && !v1 {\n"
EST_GATE = "                let gate = v1_rules.is_some_and(|rules| rules.asset_gate_v1_active(block_height));\n"
RESIDUAL = "                let expansion_fee = if residual\n"
LAG = "        .is_some_and(|n| (1..=MAX_SUBMISSION_LAG_BLOCKS).contains(&n))\n"

# id, kind, file, description, [(old, new), ...]
MUTANTS = [
    ("M1", "relocation", "nft_escrow_asset_execution.rs",
     "v1 reserve proof verified immediately again (deferral to after the trial ledger removed)",
     [(DEFER, DEFER.replace("if compatibility.fee_schedule_v1_active(block_height) {", "if false {"))]),
    ("M2", "dropped call", "entrypoints.rs",
     "v1 preflight no longer applies check_reserve_nav_floor (its Err is discarded)",
     [(FLOOR_PRE, FLOOR_PRE.replace("check_reserve_nav_floor(op, scale)",
                                    "check_reserve_nav_floor(op, scale).or(Ok::<(), (&'static str, String)>(()))"))]),
    ("M3", "error path", "entrypoints.rs",
     "v1 NavReserveSubmit refusals keep the fee policy (minimum on the receipt) like other refusals",
     [(NAV_FREE, NAV_FREE.replace("} else if v1 && matches!", "} else if false && matches!"))]),
    ("M4", "comparison", "fastswap_bridge.rs",
     "FastLane deposit refused at its exact v1 floor (< -> <=)",
     [(DEP_CMP, DEP_CMP.replace(" < required", " <= required"))]),
    ("M5", "constant", "fastlane_primary.rs",
     "deposit_floor_v1 never prices everyday approval (approval = false: 129 -> 128 atoms)",
     [(APPROVAL, "        && false;\n")]),
    ("M6", "dropped charge", "fees_offer_planning.rs",
     "v1 alone no longer adds the +10 first-balance charge (only the asset gate does)",
     [(RECORD, "    if !gate {\n")]),
    ("M7", "dropped call", "fees_offer_planning.rs",
     "v1 order estimate ignores maker eligibility (skip rules) again",
     [(EST_GATE, "                let gate = false;\n")]),
    ("M8", "comparison", "fees_offer_planning.rs",
     "order estimate charges +10 even when the order is fully crossed",
     [(RESIDUAL, "                let expansion_fee = if (residual || true)\n")]),
    ("M9", "comparison", "nav_overlay.rs",
     "submission window one block longer (pre-existing check the PR's cutoff test pins)",
     [(LAG, LAG.replace("(1..=MAX_SUBMISSION_LAG_BLOCKS)", "(1..=MAX_SUBMISSION_LAG_BLOCKS + 1)"))]),
]


def find(mid):
    for m in MUTANTS:
        if m[0] == mid:
            return m
    sys.exit(f"unknown mutant {mid}")


def apply(text, edits):
    for old, new in edits:
        n = text.count(old)
        if n != 1:
            raise ValueError(f"old text occurs {n} times: {old[:60]!r}")
        text = text.replace(old, new)
    return text


def main(argv):
    if len(argv) == 3 and argv[1] == "list":
        for mid, kind, name, desc, edits in MUTANTS:
            text = open(os.path.join(argv[2], name)).read()
            old = edits[0][0]
            line = text[: text.index(old)].count("\n") + 1 if text.count(old) == 1 else 0
            # report the line the edit actually changes inside a multi-line anchor
            for i, (a, b) in enumerate(zip(old.split("\n"), edits[0][1].split("\n"))):
                if a != b:
                    line += i
                    break
            print(f"{mid}\t{kind}\t{name}:L{line}\t{desc}")
        return 0
    if len(argv) == 4 and argv[1] == "apply":
        _, kind, name, desc, edits = find(argv[2])
        path = os.path.join(argv[3], name)
        text = open(path).read()
        try:
            out = apply(text, edits)
        except ValueError as e:
            print(f"NOT APPLIED {argv[2]}: {e}")
            return 1
        open(path, "w").write(out)
        print(name)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
