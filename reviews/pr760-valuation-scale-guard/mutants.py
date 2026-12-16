"""Guard mutants for postfiatorg/postfiatl1v2 PR #760, applied to
tools/nav-reserve-proof/crates/reserve-proof-types/src/lib.rs at the PR head.

Every edit's old text must occur exactly once in the file it is applied to (else exit 1).
Usage:
  python3 -I mutants.py list <lib.rs>            id, kind, first changed line, description
  python3 -I mutants.py apply <id> <lib.rs>      rewrite lib.rs in place
"""

import sys

HL_CALL = '            require_usd_e8_valuation_scale(context, &entry.source_id, "Hyperliquid receipt")?;\n'
AAVE_CALL = '            require_usd_e8_valuation_scale(context, &entry.source_id, "Aave proof")?;\n'
HL_KIND = "            if entry.adapter_kind != HYPERLIQUID_RECEIPT_ADAPTER_KIND_V1\n"
AAVE_KIND = "            if entry.adapter_kind != AAVE_V3_ADAPTER_KIND_V1 || entry.adapter_schema_version != 1 {\n"
CMP = "    if context.valuation_scale != USD_E8_VALUATION_SCALE_V1 {\n"

# id, kind, description, [(old, new), ...]
MUTANTS = [
    ("M1", "dropped call", "Hyperliquid leg no longer calls the guard", [(HL_CALL, "")]),
    ("M2", "dropped call", "Aave leg no longer calls the guard", [(AAVE_CALL, "")]),
    ("M3", "comparison", "guard refuses only scales below 1e8 (!= -> <)",
     [(CMP, CMP.replace(" != ", " < "))]),
    ("M4", "comparison", "guard refuses only scales above 1e8 (!= -> >)",
     [(CMP, CMP.replace(" != ", " > "))]),
    ("M5", "constant", "USD_E8_VALUATION_SCALE_V1 = 1e7 instead of 1e8",
     [("const USD_E8_VALUATION_SCALE_V1: u64 = 100_000_000;", "const USD_E8_VALUATION_SCALE_V1: u64 = 10_000_000;")]),
    ("M6", "relocation", "Aave guard moved before the adapter kind/schema check",
     [(AAVE_CALL, ""), (AAVE_KIND, AAVE_CALL + AAVE_KIND)]),
    ("M7", "relocation", "Hyperliquid guard moved before the adapter kind/schema check",
     [(HL_CALL, ""), (HL_KIND, HL_CALL + HL_KIND)]),
    ("M8", "error path", "Aave leg calls the guard but discards its Err (? -> let _ =)",
     [(AAVE_CALL, AAVE_CALL.replace("require_usd", "let _ = require_usd").replace(")?;", ");"))]),
    ("M9", "error path", "Hyperliquid leg reports itself as \"Aave proof\" in the guard error",
     [(HL_CALL, HL_CALL.replace("Hyperliquid receipt", "Aave proof"))]),
    ("M10", "error path", "Hyperliquid guard applied to the valuation dimension only",
     [(HL_CALL, '            if dimension == "valuation" {\n    ' + HL_CALL + "            }\n")]),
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
        text = open(argv[2]).read()
        for mid, kind, desc, edits in MUTANTS:
            line = text[: text.index(edits[0][0])].count("\n") + 1 if text.count(edits[0][0]) == 1 else 0
            print(f"{mid}\t{kind}\tlib.rs:L{line}\t{desc}")
        return 0
    if len(argv) == 4 and argv[1] == "apply":
        _, kind, desc, edits = find(argv[2])
        text = open(argv[3]).read()
        try:
            out = apply(text, edits)
        except ValueError as e:
            print(f"NOT APPLIED {argv[2]}: {e}")
            return 1
        open(argv[3], "w").write(out)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
