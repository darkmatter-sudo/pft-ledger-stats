"""Check that PR #757 leaves the policy identity alone: policy_descriptor(), policy_hash(),
_position_for() and the module constants are byte-identical at base and head (AST source segments,
with file:line), and
policy_hash() gives the same digest at both, equal to an independent SHA3-384 recomputation.

Usage: policyhash.py <base tree> <head tree>
Prints SRC / HASH lines and "POLICYHASH fails=N"; exit 1 if N > 0.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import sys

REL = "python/postfiat_rpc/basis_policy.py"
NAMES = (
    "POLICY_SCHEMA",
    "POLICY_DOMAIN",
    "LAMPORTS_PER_SOL",
    "policy_descriptor",
    "policy_hash",
    "_position_for",
)


def segments(tree):
    text = open(os.path.join(tree, REL), encoding="utf-8").read()
    out = {}
    for node in ast.parse(text).body:
        name = getattr(node, "name", None)
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        if name in NAMES:
            out[name] = (node.lineno, node.end_lineno, ast.get_source_segment(text, node))
    return out


def load(tree):
    spec = importlib.util.spec_from_file_location("bp_" + os.path.basename(tree), os.path.join(tree, REL))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def independent(descriptor):
    body = json.dumps(descriptor, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha3_384(b"postfiat.nav_valuation_policy.v1" + b"\x00" + body).hexdigest()


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    base, head = argv[1], argv[2]
    fails = 0
    sb, sh = segments(base), segments(head)
    for n in NAMES:
        b, h = sb.get(n), sh.get(n)
        ok = b is not None and h is not None and b[2] == h[2]
        fails += not ok
        print(
            "SRC %s base %s:%d-%d head %s:%d-%d identical=%s" % (n, REL, b[0], b[1], REL, h[0], h[1], ok)
            if b and h
            else "SRC %s missing" % n
        )
    mb, mh = load(base), load(head)
    cases = [
        ("pr-tests", ("SOL", ["StakeAcc1"], ["0xabc"]), dict(hedge_band_bp=500, min_margin_ratio_bp=20000)),
        ("defaults", ("SOL", ["B", "A"], ["0x2", "0x1"]), {}),
        ("haircut", ("ETH", ["S1"], ["0xabc"]), dict(stake_haircut_bp=250, mark_source="hyperliquid-mid")),
    ]
    for cid, args, kw in cases:
        db, dh = mb.policy_descriptor(*args, **kw), mh.policy_descriptor(*args, **kw)
        hb, hh, hi = mb.policy_hash(db), mh.policy_hash(dh), independent(dh)
        ok = db == dh and hb == hh == hi and len(hh) == 96
        fails += not ok
        print("HASH %s descriptor=%s" % (cid, json.dumps(dh, sort_keys=True, separators=(",", ":"))))
        print("HASH %s base=%s head=%s independent=%s equal=%s" % (cid, hb, hh, hi, ok))
    print("POLICYHASH fails=%d" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
