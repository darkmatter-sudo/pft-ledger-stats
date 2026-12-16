"""Compare harness results at base and head with the model's wants; print one CASE line per case.

Usage: compare.py <wants.jsonl> <base.jsonl> <head.jsonl>
CASE line: id, class, inputs (balance, delegation per observation; short; mark; descriptor overrides),
the base and head outcome (staked lamports, staked qty, nav, hedge/margin/pass or the exception type and
message), the change class (unchanged | value-changed | verdict-flip | newly-refused | error-both |
error-changed) and MATCH/MISMATCH against the model for each side. Ends with
"COMPARE cases=N mismatches=M classes=..." and exits 1 if M > 0.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from decimal import Decimal

SOL = Decimal(1_000_000_000)


def rows(path):
    return {r["id"]: r for r in map(json.loads, open(path, encoding="utf-8"))}


def summary(out):
    if "exc" in out:
        return "raises %s(%s)" % (out["exc"], out["msg"])
    r = out["ok"]
    inv = r.get("invariants", r)
    lam = r["staked_lamports"] if "staked_lamports" in r else str(Decimal(r["staked_qty"]) * SOL)
    return "lamports=%s qty=%s nav=%s hedged=%s margined=%s pass=%s" % (
        format(Decimal(lam), "f") if Decimal(lam).is_finite() else lam,
        r["staked_qty"],
        r["nav"],
        inv["hedge_within_band"],
        inv["margin_above_floor"],
        r["strategy_pass"],
    )


def same(want, got):
    if "exc" in want or "exc" in got:
        return want.get("exc") == got.get("exc")
    w, g = want["ok"], got["ok"]
    return (
        Decimal(w["staked_qty"]) == Decimal(g["staked_qty"])
        and Decimal(w["nav"]) == Decimal(g["nav"])
        and w["hedge_within_band"] == g["invariants"]["hedge_within_band"]
        and w["margin_above_floor"] == g["invariants"]["margin_above_floor"]
        and w["strategy_pass"] == g["strategy_pass"]
    )


def change(b, h):
    if "exc" in b and "exc" in h:
        return "error-both" if b["exc"] == h["exc"] else "error-changed"
    if "exc" in h:
        return "newly-refused"
    if "exc" in b:
        return "error-changed"
    if b["ok"]["strategy_pass"] != h["ok"]["strategy_pass"]:
        return "verdict-flip"
    return "unchanged" if b["ok"] == h["ok"] else "value-changed"


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    wants, base, head = rows(argv[1]), rows(argv[2]), rows(argv[3])
    bad = 0
    classes = Counter()
    for cid, w in wants.items():
        b, h = base[cid]["result"], head[cid]["result"]
        mb, mh = same(w["base"], b), same(w["head"], h)
        bad += (not mb) + (not mh)
        ch = change(b, h)
        classes[ch] += 1
        i = w["inputs"]
        print(
            "CASE %s %s | obs=%s short=%s mark=%s%s | base: %s [%s] | head: %s [%s] | %s"
            % (
                cid,
                w["class"],
                json.dumps(i["obs"]),
                ",".join(i["short"]) or "-",
                i["mark"],
                (" kw=" + json.dumps(i["kw"], sort_keys=True)) if i["kw"] else "",
                summary(b),
                "MATCH" if mb else "MISMATCH want " + summary(w["base"]),
                summary(h),
                "MATCH" if mh else "MISMATCH want " + summary(w["head"]),
                ch,
            )
        )
    print(
        "COMPARE cases=%d mismatches=%d classes=%s"
        % (len(wants), bad, ",".join("%s:%d" % kv for kv in sorted(classes.items())))
    )
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
