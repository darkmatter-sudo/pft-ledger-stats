"""Synthetic-observation harness for postfiatl1v2 PR #757 (basis_policy stake valuation).

Usage:
  harness.py run <tree> <solana dir>   one JSON line per case: what evaluate() of <tree> returned or raised
  harness.py wants <solana dir>        one JSON line per case: the expected base and head outcome from the
                                       independent model below (written from the PR's stated rule, not
                                       copied from either tree)

<tree> is an extracted postfiatl1v2 tree; basis_policy.py and solana.py are loaded straight from
<tree>/python/postfiat_rpc by file path, so the package __init__ (and anything it imports) is not run.
<solana dir> holds the two raw mainnet responses saved by solana-reads.sh. Stdlib only, offline.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from decimal import Decimal

SOL = 1_000_000_000
RENT = 2_282_880
U64 = 2**64 - 1
ADDR = "2oZ8LtZeDqRfr4f1L9BTxPP25bEXzZSVnmsZ68szqa51"


def load(tree: str, name: str):
    path = os.path.join(tree, "python", "postfiat_rpc", name + ".py")
    spec = importlib.util.spec_from_file_location("pr757_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def obs(balance, delegated, address="StakeAcc1", stake=True):
    o = {"address": address, "balance_lamports": balance}
    if stake:
        o["stake"] = {
            "delegated_lamports": delegated,
            "rent_exempt_reserve_lamports": RENT if delegated else 0,
            "voter": "",
        }
    return o


def hl(short="100.0", equity="5000.0", margin="1500.0", coin="SOL"):
    positions = (
        []
        if short is None
        else [
            {
                "coin": coin,
                "szi": short if short.startswith(("-", "+")) else "-" + short,
                "entry_px": "150.0",
                "position_value": "0",
                "unrealized_pnl": "0.0",
                "margin_used": margin,
            }
        ]
    )
    return {"perp": {"account_value": equity, "total_margin_used": margin, "positions": positions}}


def live(solana_dir: str):
    """(balance, delegation, lamports, slots) from the two saved raw responses."""
    bal = json.load(open(os.path.join(solana_dir, "getBalance.json"), encoding="utf-8"))
    acc = json.load(open(os.path.join(solana_dir, "getAccountInfo.json"), encoding="utf-8"))
    value = acc["result"]["value"]
    stake = value["data"]["parsed"]["info"]["stake"]["delegation"]["stake"]
    return (
        int(bal["result"]["value"]),
        int(stake),
        int(value["lamports"]),
        bal["result"]["context"]["slot"],
        acc["result"]["context"]["slot"],
    )


def cases(solana_dir: str):
    """(id, class, descriptor kwargs, observations, hyperliquid observation, mark). Observations are
    built fresh per call so a tree cannot leak state between cases."""
    lb, ld, _, _, _ = live(solana_dir)
    d = {}
    c = []

    def add(cid, klass, observations, hyper, mark="150", **kw):
        c.append((cid, klass, dict(d, **kw), observations, hyper, mark))

    # A. plain wallets (delegation 0): the PR must not change these
    add("a01", "wallet", [obs(7 * SOL, 0, "Wallet1")], hl("7.0"))
    add(
        "a02",
        "wallet",
        [obs(7 * SOL, 0, "Wallet1", stake=False) | {"stake": {"delegated_lamports": 0}}],
        hl("7.0"),
    )
    add("a03", "wallet-zero", [obs(0, 0)], hl("0"))
    add("a04", "wallet", [obs(1, 0)], hl("0.000000001"))
    add("a05", "wallet", [obs(U64, 0)], hl("18446744073.709551615"))
    add("a06", "wallet", [obs(3 * SOL, 0, "W1"), obs(4 * SOL, 0, "W2")], hl("7.0"))
    # B. stake accounts with delegation below balance: value changes from b+d to b
    add("b01", "stake", [obs(5_893_341_625, 5_892_461_134, ADDR)], hl("5.893341625"))
    add("b02", "stake-live", [obs(lb, ld, ADDR)], hl(str(Decimal(lb) / SOL)))
    add("b03", "stake", [obs(100 * SOL, 100 * SOL - RENT)], hl("100.0"))
    add("b04", "stake", [obs(100 * SOL, 100 * SOL - 1)], hl("100.0"))
    add("b05", "stake", [obs(100 * SOL, 1)], hl("100.0"))
    add("b06", "stake-rent-only", [obs(RENT, 0)], hl("0.00228288"))
    add("b07", "stake", [obs(U64, U64 - 1)], hl("18446744073.709551615"))
    add("b08", "stake", [obs(10**30, 10**30 - RENT)], hl("1000000000000000000000.0"))
    # C. boundary: delegation == balance is accepted (refusal is strictly greater, as the reader's >)
    add("c01", "equal", [obs(100 * SOL, 100 * SOL)], hl("100.0"))
    add("c02", "equal", [obs(U64, U64)], hl("18446744073.709551615"))
    add("c03", "equal", [obs(1, 1)], hl("0.000000001"))
    # D. delegation above balance: head refuses with ValueError, base valued it
    add("d01", "over", [obs(0, 100 * SOL)], hl("100.0"))
    add("d02", "over", [obs(100 * SOL, 100 * SOL + 1)], hl("100.0"))
    add("d03", "over", [obs(1, U64)], hl("100.0"))
    add("d04", "over-second", [obs(5 * SOL, 0, "W1"), obs(SOL, 2 * SOL, "S2")], hl("5.0"))
    add("d05", "over-no-address", [{"balance_lamports": 0, "stake": {"delegated_lamports": 1}}], hl("1.0"))
    add(
        "d06",
        "over-old-navcoin-fixture",
        [{"balance_lamports": 0, "stake": {"delegated_lamports": 100 * SOL}}],
        hl("99.0"),
    )
    # E. several accounts
    add("e01", "multi", [obs(100 * SOL, 100 * SOL - RENT, "S1"), obs(7 * SOL, 0, "W1")], hl("107.0"))
    add(
        "e02",
        "multi",
        [obs(10 * SOL, 9 * SOL, "S1"), obs(20 * SOL, 19 * SOL, "S2"), obs(30 * SOL, 29 * SOL, "S3")],
        hl("60.0"),
    )
    add(
        "e03",
        "multi-duplicate-address",
        [obs(10 * SOL, 9 * SOL, "S1"), obs(10 * SOL, 9 * SOL, "S1")],
        hl("20.0"),
    )
    add("e04", "multi-address-not-in-descriptor", [obs(10 * SOL, 9 * SOL, "NotListed")], hl("10.0"))
    add("e05", "empty", [], hl("0"))
    # F. hedge and haircut verdicts
    add("f01", "hedge-1to1", [obs(100 * SOL, 100 * SOL - RENT)], hl("100.0"))
    add("f02", "hedge-2x-short", [obs(100 * SOL, 100 * SOL - RENT)], hl("200.0"))
    add("f03", "hedge-band-edge", [obs(100 * SOL, 99 * SOL)], hl("95.0"))
    add("f04", "hedge-band-over", [obs(100 * SOL, 99 * SOL)], hl("94.999999999"))
    add("f05", "hedge-no-position", [obs(100 * SOL, 99 * SOL)], hl(None))
    add("f06", "hedge-other-coin", [obs(100 * SOL, 99 * SOL)], hl("100.0", coin="ETH"))
    add("f07", "hedge-long", [obs(100 * SOL, 99 * SOL)], hl("+100.0"))
    add("f08", "haircut-10pct", [obs(100 * SOL, 99 * SOL)], hl("100.0"), stake_haircut_bp=1000)
    add("f09", "haircut-100pct", [obs(100 * SOL, 99 * SOL)], hl("100.0"), stake_haircut_bp=10000)
    add("f10", "mark-zero", [obs(100 * SOL, 99 * SOL)], hl("100.0"), mark="0")
    # G. margin
    add("g01", "margin-zero-used", [obs(100 * SOL, 99 * SOL)], hl("100.0", margin="0"))
    add("g02", "margin-below-floor", [obs(100 * SOL, 99 * SOL)], hl("100.0", equity="2999.0"))
    # H. shapes solana.normalize_observation never produces (it int()s both fields); still predicted
    add("h01", "shape-str", [obs(str(100 * SOL), str(99 * SOL))], hl("100.0"))
    add("h02", "shape-float", [obs(1e11, 9.9e10)], hl("100.0"))
    add("h03", "shape-negative-delegation", [obs(100 * SOL, -5)], hl("100.0"))
    add("h04", "shape-negative-balance", [obs(-1, 0)], hl("0"))
    add("h05", "shape-missing-stake", [obs(100 * SOL, 0, stake=False)], hl("100.0"))
    add("h06", "shape-stake-none", [obs(100 * SOL, 0, stake=False) | {"stake": None}], hl("100.0"))
    add("h07", "shape-missing-delegated", [obs(100 * SOL, 0, stake=False) | {"stake": {}}], hl("100.0"))
    add("h08", "shape-non-numeric", [obs("abc", 0)], hl("100.0"))
    add("h09", "shape-nan-delegation", [obs(100 * SOL, "NaN")], hl("100.0"))
    add("h10", "shape-inf-delegation", [obs(100 * SOL, "Infinity")], hl("100.0"))
    add("h11", "shape-bool", [obs(True, False)], hl("0"))
    return c


DESC = dict(
    asset_symbol="SOL",
    solana_accounts=["StakeAcc1"],
    hyperliquid_accounts=["0xabc"],
    hedge_band_bp=500,
    min_margin_ratio_bp=20000,
)


def descriptor_for(bp, kw):
    args = dict(DESC, **kw)
    sym = args.pop("asset_symbol")
    return bp.policy_descriptor(sym, **args)


def outcome(fn):
    try:
        r = fn()
    except Exception as exc:  # noqa: BLE001 - every exception type is part of the record
        return {"exc": type(exc).__name__, "msg": str(exc)[:200]}
    return {"ok": r}


def model(version, observations, hyper, mark, kw):
    """The rule each version is supposed to implement, written out independently:
    base values an account at balance + delegation; head values it at balance and refuses delegation >
    balance. Only the fields the PR is about are predicted."""

    def value(o):
        b = Decimal(o["balance_lamports"])
        dl = Decimal(o["stake"]["delegated_lamports"])
        if version == "head":
            if dl > b:
                raise ValueError("delegated above balance")
            return b
        return b + dl

    def run():
        args = dict(DESC, **kw)
        lam = Decimal(0)
        for o in observations:
            lam += value(o)
        qty = lam / Decimal(SOL)
        cut = Decimal(1) - Decimal(args.get("stake_haircut_bp", 0)) / Decimal(10000)
        m = Decimal(mark)
        eq = Decimal(hyper["perp"]["account_value"])
        pos = [p for p in hyper["perp"]["positions"] if p["coin"] == args["asset_symbol"]]
        short = -Decimal(pos[0]["szi"]) if pos else Decimal(0)
        gap = abs(qty - short) / qty * 10000 if qty > 0 else Decimal(10000)
        used = Decimal(hyper["perp"]["total_margin_used"])
        ratio = eq / used * 10000 if used > 0 else Decimal(10_000_000)
        hedged = gap <= Decimal(args["hedge_band_bp"])
        margined = ratio >= Decimal(args["min_margin_ratio_bp"])
        return {
            "staked_lamports": str(lam),
            "staked_qty": str(qty),
            "nav": str(qty * m * cut + eq),
            "hedge_within_band": hedged,
            "margin_above_floor": margined,
            "strategy_pass": hedged and margined,
        }

    return outcome(run)


def shape(o):
    if "stake" not in o:
        return "<no stake>"
    if not isinstance(o["stake"], dict):
        return "<stake %r>" % (o["stake"],)
    return o["stake"].get("delegated_lamports", "<no delegated_lamports>")


def main(argv):
    if len(argv) == 4 and argv[1] == "run":
        tree, sdir = argv[2], argv[3]
        bp = load(tree, "basis_policy")
        for cid, klass, kw, observations, hyper, mark in cases(sdir):
            out = outcome(
                lambda kw=kw, o=observations, h=hyper, m=mark: bp.evaluate(
                    descriptor_for(bp, kw), o, h, Decimal(m)
                )
            )
            print(json.dumps({"id": cid, "class": klass, "result": out}, sort_keys=True))
        return 0
    if len(argv) == 3 and argv[1] == "wants":
        for cid, klass, kw, observations, hyper, mark in cases(argv[2]):
            inputs = {
                "obs": [[o.get("balance_lamports"), shape(o)] for o in observations],
                "short": [p["szi"] for p in hyper["perp"]["positions"]],
                "mark": mark,
                "kw": kw,
            }
            print(
                json.dumps(
                    {
                        "id": cid,
                        "class": klass,
                        "inputs": inputs,
                        "base": model("base", observations, hyper, mark, kw),
                        "head": model("head", observations, hyper, mark, kw),
                    },
                    sort_keys=True,
                    default=str,
                )
            )
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
