#!/usr/bin/env python3
"""Grade harness.py results against the written wants (postfiatl1v2 PR #821 review).

Usage: compare.py <wants.jsonl> <base.jsonl> <head.jsonl> <merged.jsonl> <legacy.jsonl>
  base    base snapshot + base doctor            -> want_base
  head    head snapshot + head doctor            -> want_head, and the value inside `range`
  merged  head merged onto main (both scripts)   -> want_head and `range`, like head
  legacy  head snapshot + BASE doctor (a report without request times; live cases only)
          -> want_base: the head snapshot must fall back to the base rule
Prints one CASE line per case, a TAG table, and "COMPARE fails=N"; exit 0 only if N = 0.
"""

import json
import sys
from collections import Counter


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return {r["id"]: r for r in map(json.loads, f)}


def fmt(r: dict | None) -> str:
    if r is None:
        return "-"
    return f"{r['label']}({r['skew_ms']})"


def main(argv: list[str]) -> int:
    if len(argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    wants = [json.loads(line) for line in open(argv[0], encoding="utf-8")]
    base, head, merged, legacy = (load(p) for p in argv[1:])
    fails = 0
    tags = Counter()
    for w in wants:
        cid = w["id"]
        problems = []
        b, h, m = base.get(cid), head.get(cid), merged.get(cid)
        lg = legacy.get(cid)
        if b is None or h is None or m is None or (w["kind"] == "live" and lg is None):
            problems.append("missing result")
        else:
            if b["label"] != w["want_base"]:
                problems.append(f"base {b['label']} != {w['want_base']}")
            for name, r in (("head", h), ("merged", m)):
                if r["label"] != w["want_head"]:
                    problems.append(f"{name} {r['label']} != {w['want_head']}")
                if w["range"] is not None:
                    lo, hi = w["range"]
                    if not (isinstance(r["skew_ms"], int) and lo <= r["skew_ms"] <= hi):
                        problems.append(f"{name} skew {r['skew_ms']} not in [{lo},{hi}]")
            if lg is not None and lg["label"] != w["want_base"]:
                problems.append(f"legacy {lg['label']} != {w['want_base']}")
        status = "ok  " if not problems else "FAIL"
        fails += bool(problems)
        tags[w["tag"]] += 1
        true = h.get("true_skew_ms") if h else None
        print(
            f"CASE {status} {cid:32} {w['tag']:6} true={true} base={fmt(b)} head={fmt(h)} "
            f"merged={fmt(m)} legacy={fmt(lg)} want_head={w['want_head']} range={w['range']}"
            + (f" :: {'; '.join(problems)}" if problems else "")
        )
    for tag, n in sorted(tags.items()):
        print(f"TAG {tag} {n}")
    print(f"COMPARE cases={len(wants)} fails={fails}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
