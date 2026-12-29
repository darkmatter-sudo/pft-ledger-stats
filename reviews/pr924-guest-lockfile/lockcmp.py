#!/usr/bin/env python3
"""Compare two Cargo.lock files (v3/v4) without third-party modules.

Usage: lockcmp.py <orig.lock> <repl.lock> <out.json>
Prints one line per fact; writes the package sets and the dependency closure to <out.json>.
"""
import json
import re
import sys


def parse(path):
    pkgs = []
    cur = None
    in_deps = False
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if line == "[[package]]":
                cur = {"deps": []}
                pkgs.append(cur)
                in_deps = False
                continue
            if cur is None:
                continue
            if in_deps:
                if line.strip() == "]":
                    in_deps = False
                else:
                    m = re.match(r'\s*"([^"]+)",?$', line)
                    if m:
                        cur["deps"].append(m.group(1).split(" ")[0])
                continue
            m = re.match(r'(\w+) = "(.*)"$', line)
            if m:
                cur[m.group(1)] = m.group(2)
            elif line.startswith("dependencies = ["):
                in_deps = True
    return {(p["name"], p["version"]): p for p in pkgs}


def main():
    orig, repl = parse(sys.argv[1]), parse(sys.argv[2])
    only_repl = sorted(set(repl) - set(orig))
    only_orig = sorted(set(orig) - set(repl))
    common = sorted(set(orig) & set(repl))
    cs_diff = [k for k in common if orig[k].get("checksum") != repl[k].get("checksum")]
    src_diff = [k for k in common if orig[k].get("source") != repl[k].get("source")]
    print(f"packages orig={len(orig)} repl={len(repl)} common={len(common)}")
    print(f"only_in_repl={len(only_repl)} only_in_orig={len(only_orig)}")
    for n, v in only_repl:
        print(f"  + {n} {v} checksum={repl[(n, v)].get('checksum', '-')[:16]}")
    for n, v in only_orig:
        print(f"  - {n} {v}")
    print(f"common_checksum_diff={len(cs_diff)} common_source_diff={len(src_diff)}")

    # Closure of x509-parser, p384 and rsa in the replacement lock (by name).
    by_name = {}
    for (n, _v), p in repl.items():
        by_name.setdefault(n, []).append(p)
    roots = ["x509-parser", "p384", "rsa"]
    seen, todo = set(), list(roots)
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        for p in by_name.get(n, []):
            todo.extend(p["deps"])
    missing_names = {n for n, _v in only_repl}
    outside = sorted(missing_names - seen)
    print(f"closure_of_{'+'.join(roots)}={len(seen)} names; added_packages_outside_closure={len(outside)} {' '.join(outside)}")
    # Which packages pull the three roots in.
    parents = sorted({p["name"] for p in repl.values() if set(p["deps"]) & set(roots)})
    print(f"direct_dependents_of_roots={' '.join(parents)}")
    de = sorted(v for n, v in repl if n == "data-encoding")
    print(f"data-encoding in repl={' '.join(de) or '-'} in orig={' '.join(sorted(v for n, v in orig if n == 'data-encoding')) or '-'}")
    with open(sys.argv[3], "w", encoding="utf-8") as fh:
        json.dump({"only_in_repl": only_repl, "only_in_orig": only_orig, "common": len(common),
                   "common_checksum_diff": cs_diff, "closure": sorted(seen), "outside_closure": outside,
                   "direct_dependents_of_roots": parents}, fh, indent=1)


if __name__ == "__main__":
    main()
