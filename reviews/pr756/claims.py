#!/usr/bin/env python3
"""Recompute every headline and table figure of the PR #756 fee-sizing report from the baseline JSONL.

Usage: claims.py REPORT.md BASELINE.jsonl RUN_SCRIPT

Python standard library only. Every figure is printed as a CLAIM line with the report line it comes
from, the baseline line(s) it is recomputed from, the recomputed value, and ok or DISCREPANCY. The
headline figures of the PR description are quoted below (PR_BODY) and checked the same way.
Exit 0 when every expected report row and sentence was found (discrepancies are findings and are
counted in the summary line), 1 when the report or baseline does not have the expected structure.
"""

import json
import math
import re
import sys

ROWS = {  # report table label -> baseline family
    "Transparent · ML-DSA-65": "transparent",
    "Transparent · everyday ML-DSA-87": "everyday",
    "Transparent · root payment": "root_payment",
    "FastPay v3 · certificate": "fastpay_certificate",
    "FastPay v3 · unwrap": "fastpay_unwrap",
    "FastSwap · certified settlement": "fastswap",
    "NAVCoin · reserve submission": "nav_reserve",
    "NAVCoin · mint at NAV": "nav_mint",
    "Orchard · native action": "orchard",
    "AssetOrchard · swap v5": "asset_orchard_swap",
    "AssetOrchard · private egress v3": "asset_orchard_egress",
    "NFT · mint": "nft_mint",
    "NFT · atomic `nft_offer` acceptance": "nft_offer",
    "Governance · signed amendment batch": "governance",
}
ORCHARD = ("orchard", "asset_orchard_swap", "asset_orchard_egress")
# Headline bullets of the PR #756 description (head f45e96af), quoted verbatim.
PR_BODY = [
    ("pr-nav-reserve", "`325.36 ms` p50 (**1,499×** transparent transfer) vs only `37` atoms floor"),
    ("pr-asset-orchard", "`77.69 ms` / `77.48 ms` p50 (**358× / 357×**) with `0` atoms floor"),
    ("pr-fastswap", "`183 KB` payload, `19.54 ms` p50 (**90×**) vs `2` atoms floor"),
    ("pr-fastpay", "`+49,436 B` state delta (largest retained state growth)"),
    ("pr-count", "all 14 core Post Fiat L1 transaction families (560 timed observations)"),
]


class StructureError(Exception):
    pass


def signed(n):
    return f"+{n:,}" if n > 0 else f"{n:,}"


def find(lines, needle):
    hits = [i for i, line in enumerate(lines, 1) if needle in line]
    if len(hits) != 1:
        raise StructureError(f"report: {needle!r} found on {len(hits)} lines")
    return hits[0]


def run(report_path, baseline_path, script_path):
    with open(report_path, encoding="utf-8") as fh:
        rep = fh.read().splitlines()
    base = {}
    with open(baseline_path, encoding="utf-8") as fh:
        for no, line in enumerate(fh.read().splitlines(), 1):
            row = json.loads(line)
            base[row["family"]] = dict(row, line=no)
    with open(script_path, encoding="utf-8") as fh:
        script = fh.read().splitlines()
    if sorted(base) != sorted(ROWS.values()):
        raise StructureError(f"baseline families {sorted(base)}")
    ref = base["transparent"]
    out, bad = [], 0

    def claim(cid, where, text, recomputed, src, ok):
        nonlocal bad
        bad += not ok
        out.append(
            f'CLAIM {cid} {where} "{text}" recomputed={recomputed} from {src} -> '
            f"{'ok' if ok else 'DISCREPANCY'}"
        )

    def bl(*fams):
        return "baseline " + ",".join(f"L{base[f]['line']}({f})" for f in fams)

    # table rows
    for label, fam in ROWS.items():
        no = find(rep, f"| {label} |")
        cells = [c.strip() for c in rep[no - 1].strip().strip("|").split("|")]
        if len(cells) != 8:
            raise StructureError(f"report L{no}: {len(cells)} cells")
        b = base[fam]
        rel = b["p50_ms"] / ref["p50_ms"]
        want = [
            f"{b['payload_bytes']:,}",
            signed(b["state_delta_bytes"]),
            f"{b['p50_ms']:.3f}",
            f"{b['p95_ms']:.3f}",
            str(b["current_min_fee_atoms"]),
            f"{rel:,.2f}×",
        ]
        names = ["payload", "state_delta", "p50", "p95", "floor", "relative_cost"]
        for name, got, exp in zip(names, cells[1:7], want, strict=True):
            src = bl(fam, "transparent") if name == "relative_cost" else bl(fam)
            claim(f"table.{fam}.{name}", f"report L{no}", got, exp, src, got == exp)

    # headline paragraph
    no = find(rep, "**Price reserve verification separately from minting.**")
    text = rep[no - 1]
    nav = base["nav_reserve"]
    exp = f"{nav['p50_ms']:.2f} ms"
    claim(
        "headline.nav_reserve_p50",
        f"report L{no}",
        "325.36 ms",
        exp,
        bl("nav_reserve"),
        "325.36 ms" in text and exp == "325.36 ms",
    )
    ratio = nav["p50_ms"] / ref["p50_ms"]
    exp = f"{round(ratio):,}×"
    claim(
        "headline.nav_reserve_ratio",
        f"report L{no}",
        "1,499×",
        f"{exp} ({ratio:.4f})",
        bl("nav_reserve", "transparent"),
        "1,499×" in text and exp == "1,499×",
    )
    exp = f"{nav['current_min_fee_atoms']} atoms versus {ref['current_min_fee_atoms']}"
    claim(
        "headline.floors",
        f"report L{no}",
        "37 atoms versus 22",
        exp,
        bl("nav_reserve", "transparent"),
        "37 atoms versus 22" in text and exp == "37 atoms versus 22",
    )
    top = max(base.values(), key=lambda r: r["state_delta_bytes"])
    exp = f"{top['family']} {top['state_delta_bytes']:,}"
    claim(
        "headline.max_state",
        f"report L{no}",
        "FastPay certificate ... most serialized state at 49,436",
        exp,
        "baseline L1-L14 max(state_delta_bytes)",
        "49,436 bytes" in text and exp == "fastpay_certificate 49,436",
    )
    floors = {f: base[f]["current_min_fee_atoms"] for f in ORCHARD}
    zero = sorted(f for f, b in base.items() if b["current_min_fee_atoms"] == 0)
    claim(
        "headline.orchard_zero",
        f"report L{no}",
        "Each measured Orchard path accepted zero fees",
        f"{floors}; all zero-floor families={zero}",
        bl(*ORCHARD),
        "Each measured Orchard path accepted zero fees" in text and set(floors.values()) == {0},
    )

    # method paragraph
    no = find(rep, "Each of 14 cases resets to its own small parent")
    text = rep[no - 1]
    warm = {b["warmup"] for b in base.values()}
    samp = {b["samples"] for b in base.values()}
    total = sum(len(b["sorted_ns"]) for b in base.values())
    claim(
        "method.cases",
        f"report L{no}",
        "14 cases",
        len(base),
        "baseline L1-L14",
        "Each of 14 cases" in text and len(base) == 14,
    )
    claim(
        "method.warmup_samples",
        f"report L{no}",
        "three warm-ups and 40 timed successes",
        f"warmup={sorted(warm)} samples={sorted(samp)}",
        "baseline L1-L14",
        "three warm-ups and 40 timed" in text and warm == {3} and samp == {40},
    )
    claim(
        "method.observations",
        f"report L{no}",
        "560 observations",
        total,
        "baseline L1-L14 len(sorted_ns)",
        "(560 observations)" in text and total == 560,
    )
    n = 40
    idx = (math.ceil(50 * n / 100), math.ceil(95 * n / 100))
    agree = all(
        b["p50_ms"] == b["sorted_ns"][idx[0] - 1] / 1e6 and b["p95_ms"] == b["sorted_ns"][idx[1] - 1] / 1e6
        for b in base.values()
    )
    claim(
        "method.percentiles",
        f"report L{no}",
        "nearest-rank p50 and p95 are samples 20 and 38",
        f"samples {idx[0]} and {idx[1]}; all 14 rows p50/p95 == sorted_ns[{idx[0] - 1}]/[{idx[1] - 1}]: "
        f"{agree}",
        "baseline L1-L14",
        "samples 20 and 38" in text and idx == (20, 38) and agree,
    )
    no = find(rep, "eight Rayon workers configured")
    hits = [
        i for i, line in enumerate(script, 1) if re.fullmatch(r"export RAYON_NUM_THREADS=(\d+)", line.strip())
    ]
    val = script[hits[0] - 1].split("=")[1] if len(hits) == 1 else None
    claim(
        "method.rayon",
        f"report L{no}",
        "eight Rayon workers configured",
        f"RAYON_NUM_THREADS={val}",
        f"run L{hits[0] if hits else '?'}",
        val == "8",
    )

    # PR description headlines
    for cid, quote in PR_BODY:
        if cid == "pr-nav-reserve":
            exp = (
                f"`{nav['p50_ms']:.2f} ms` p50 (**{round(ratio):,}×** transparent transfer) vs only "
                f"`{nav['current_min_fee_atoms']}` atoms floor"
            )
            src = bl("nav_reserve", "transparent")
        elif cid == "pr-asset-orchard":
            s, e = base["asset_orchard_swap"], base["asset_orchard_egress"]
            rs, re_ = round(s["p50_ms"] / ref["p50_ms"]), round(e["p50_ms"] / ref["p50_ms"])
            exp = (
                f"`{s['p50_ms']:.2f} ms` / `{e['p50_ms']:.2f} ms` p50 (**{rs}× / {re_}×**)"
                f" with `{s['current_min_fee_atoms']}` atoms floor"
            )
            exp += "" if s["current_min_fee_atoms"] == e["current_min_fee_atoms"] else " (floors differ)"
            src = bl("asset_orchard_swap", "asset_orchard_egress", "transparent")
        elif cid == "pr-fastswap":
            f = base["fastswap"]
            exp = (
                f"`{round(f['payload_bytes'] / 1000)} KB` payload, `{f['p50_ms']:.2f} ms` p50 "
                f"(**{round(f['p50_ms'] / ref['p50_ms'])}×**) vs `{f['current_min_fee_atoms']}` atoms floor"
            )
            src = bl("fastswap", "transparent")
        elif cid == "pr-fastpay":
            exp = f"`{signed(top['state_delta_bytes'])} B` state delta (largest retained state growth)"
            src = "baseline L1-L14 max(state_delta_bytes)"
        else:
            exp = f"all {len(base)} core Post Fiat L1 transaction families ({total} timed observations)"
            src = "baseline L1-L14"
        claim(cid, "PR #756 description", quote, exp, src, exp == quote)
    out.append(f"CLAIMS total={len(out)} discrepancies={bad}")
    return out


def main(argv):
    if len(argv) != 3:
        print(__doc__.splitlines()[2].strip(), file=sys.stderr)
        return 2
    try:
        lines = run(*argv)
    except (StructureError, OSError, ValueError, KeyError) as exc:
        print(f"STRUCTURE_ERROR {exc}")
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
