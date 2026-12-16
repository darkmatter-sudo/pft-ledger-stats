"""Recompute PR #757's mainnet example offline from the two saved raw responses (solana-reads.sh).

Usage: solana_check.py <solana dir> <base tree> <head tree>
Prints every input and intermediate value, then the old (balance + delegation) and new (balance) valuation,
the reader rule delegation.stake <= lamports, the drift against the PR's quoted slots, and the same
account pushed end to end through each tree's solana.stake_summary() -> normalize_observation() ->
basis_policy.evaluate(). Ends with "SOLANA fails=N"; exit 1 if N > 0.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from decimal import Decimal

ADDR = "2oZ8LtZeDqRfr4f1L9BTxPP25bEXzZSVnmsZ68szqa51"
STAKE_PROGRAM = "Stake11111111111111111111111111111111111111"
SOL = Decimal(1_000_000_000)
# PR description and test_basis_policy.py L54-L56 at head
PR_BALANCE, PR_BALANCE_SLOT = 5_893_341_625, 481_646_624
PR_STAKE, PR_STAKE_SLOT = 5_892_461_134, 481_646_629
PR_OLD_SOL = Decimal("11.785802759")


def load(tree, name):
    spec = importlib.util.spec_from_file_location(
        "sc_%s_%s" % (os.path.basename(tree), name),
        os.path.join(tree, "python", "postfiat_rpc", name + ".py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    sdir, base, head = argv[1:]
    fails = 0

    def check(ok, text):
        nonlocal fails
        fails += not ok
        print("CHECK %s %s" % ("ok  " if ok else "FAIL", text))

    bal = json.load(open(os.path.join(sdir, "getBalance.json"), encoding="utf-8"))
    acc = json.load(open(os.path.join(sdir, "getAccountInfo.json"), encoding="utf-8"))
    for line in open(os.path.join(sdir, "reads.txt"), encoding="utf-8"):
        print("SAVED " + line.rstrip())
    b = int(bal["result"]["value"])
    bslot = bal["result"]["context"]["slot"]
    v = acc["result"]["value"]
    aslot = acc["result"]["context"]["slot"]
    info = v["data"]["parsed"]["info"]
    deleg = info["stake"]["delegation"]
    d = int(deleg["stake"])
    lam = int(v["lamports"])
    rent = int(info["meta"]["rentExemptReserve"])
    print("INPUT getBalance slot=%d value=%d" % (bslot, b))
    print(
        "INPUT getAccountInfo slot=%d lamports=%d owner=%s type=%s delegation.stake=%d rentExemptReserve=%d "
        "activationEpoch=%s deactivationEpoch=%s voter=%s"
        % (
            aslot,
            lam,
            v["owner"],
            v["data"]["parsed"]["type"],
            d,
            rent,
            deleg["activationEpoch"],
            deleg["deactivationEpoch"],
            deleg["voter"],
        )
    )
    check("error" not in bal and "error" not in acc, "both responses are results, not JSON-RPC errors")
    check(
        v["owner"] == STAKE_PROGRAM and v["data"]["parsed"]["type"] == "delegated",
        "account is owned by the stake program and parsed as 'delegated'",
    )
    check(
        d <= lam,
        "reader rule delegation.stake <= lamports: %d <= %d (headroom %d lamports)" % (d, lam, lam - d),
    )
    check(d <= b, "head rule delegated_lamports <= balance_lamports: %d <= %d" % (d, b))
    print("DERIVED getBalance - getAccountInfo.lamports = %d (slots %d vs %d)" % (b - lam, bslot, aslot))
    print(
        "DERIVED balance - delegation = %d lamports; meta.rentExemptReserve = %d; balance - delegation - "
        "reserve = %d (only delegation <= balance is a rule here, in head and in the reader)"
        % (b - d, rent, b - d - rent)
    )
    old, new = (Decimal(b) + Decimal(d)) / SOL, Decimal(b) / SOL
    print("DERIVED old (base) value = (%d + %d) / 1e9 = %s SOL" % (b, d, old))
    print(
        "DERIVED new (head) value = %d / 1e9 = %s SOL; old/new = %s"
        % (b, new, (old / new).quantize(Decimal("1E-9")))
    )
    check(
        old == Decimal(b + d) / SOL and new == Decimal(b) / SOL and old > new,
        "old value counts the stake twice",
    )
    pr_old = (Decimal(PR_BALANCE) + Decimal(PR_STAKE)) / SOL
    check(
        pr_old == PR_OLD_SOL,
        "PR's quoted old value: (%d + %d)/1e9 = %s = %s" % (PR_BALANCE, PR_STAKE, pr_old, PR_OLD_SOL),
    )
    print(
        "DRIFT balance %d -> %d (+%d) slot %d -> %d (+%d); delegation %d -> %d (+%d); "
        "PR balance-delegation %d, now %d"
        % (
            PR_BALANCE,
            b,
            b - PR_BALANCE,
            PR_BALANCE_SLOT,
            bslot,
            bslot - PR_BALANCE_SLOT,
            PR_STAKE,
            d,
            d - PR_STAKE,
            PR_BALANCE - PR_STAKE,
            b - d,
        )
    )
    check(b >= PR_BALANCE and d >= PR_STAKE, "values moved only upward since the PR's slots (rewards accrue)")

    for name, tree in (("base", base), ("head", head)):
        sol, bp = load(tree, "solana"), load(tree, "basis_policy")
        summary = sol.stake_summary(v)
        o = sol.normalize_observation(ADDR, b, summary, captured_at_unix=0)
        desc = bp.policy_descriptor("SOL", [ADDR], ["0xabc"], hedge_band_bp=500, min_margin_ratio_bp=20000)
        hyper = {
            "perp": {
                "account_value": "5000.0",
                "total_margin_used": "1500.0",
                "positions": [
                    {
                        "coin": "SOL",
                        "szi": "-" + str(new),
                        "entry_px": "150.0",
                        "position_value": "0",
                        "unrealized_pnl": "0.0",
                        "margin_used": "1500.0",
                    }
                ],
            }
        }
        r = bp.evaluate(desc, [o], hyper, Decimal("150"))
        print("PIPE %s stake_summary=%s" % (name, json.dumps(summary, sort_keys=True)))
        print(
            "PIPE %s observation balance_lamports=%d delegated_lamports=%d short=%s -> staked_qty=%s nav=%s "
            "hedge_gap_bp=%s strategy_pass=%s"
            % (
                name,
                o["balance_lamports"],
                o["stake"]["delegated_lamports"],
                new,
                r["staked_qty"],
                r["nav"],
                r["hedge_gap_bp"],
                r["strategy_pass"],
            )
        )
        want = old if name == "base" else new
        check(
            Decimal(r["staked_qty"]) == want and r["strategy_pass"] == (name == "head"),
            "%s pipeline values the live account at %s SOL; a 1:1 short %s"
            % (name, want, "passes" if name == "head" else "fails"),
        )
    print("SOLANA fails=%d" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
