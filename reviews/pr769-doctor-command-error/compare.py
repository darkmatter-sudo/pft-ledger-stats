"""Grade harness.py output for the PR #769 review: base and head results against the written wants.

Usage: python3 -I -B compare.py <wants.jsonl> <base.jsonl> <head.jsonl>
For every case prints one CASE line: id, kind, base ok/FAIL, head ok/FAIL, observed change, error
lengths. Then a per-kind table and "COMPARE fails=N" (exit 1 if N > 0). A case fails when base or
head differs from its want, or when the observed base->head change does not match the kind
("fixed" and "other" must change, every other kind must not; "other" = a change beyond the
intended fix, listed by id so the README explains each one). For "fixed" cases with a real usage block it also
checks that base showed usage text and head shows none.
"""

import collections
import json
import sys


def read(path):
    with open(path, encoding="utf-8") as f:
        return {r["id"]: r for r in map(json.loads, f)}


def shown(result):
    if "exception" in result:
        return "EXC " + result["exception"]
    return result.get("error")


def usage_text_in(text):
    return text is not None and ("postfiat-node " in text or "Direct state mutation" in text)


def main(wants_path, base_path, head_path):
    wants, base, head = read(wants_path), read(base_path), read(head_path)
    fails = 0
    if not (list(wants) == list(base) == list(head)):
        print("FAIL case ids/order differ between wants, base and head")
        return 1
    table = collections.Counter()
    for cid, w in wants.items():
        b, h = shown(base[cid]["result"]), shown(head[cid]["result"])
        bok, hok = b == w["want_base"], h == w["want_head"]
        changed = b != h
        kind_ok = changed if w["kind"] in ("fixed", "other") else not changed
        extra = ""
        if (
            w["kind"] == "fixed"
            and ("-debug-" in cid or "-release-" in cid or cid.startswith("e-"))
            and not any(s in cid for s in ("redact", "closing_", "unicode", "localhost"))
        ):
            extra_ok = usage_text_in(b) and not usage_text_in(h)
            extra = " usage_text base=%s head=%s" % (usage_text_in(b), usage_text_in(h))
            kind_ok = kind_ok and extra_ok
        ok = bok and hok and kind_ok
        fails += not ok
        table[(w["kind"], "changed" if changed else "same")] += 1
        print(
            f"CASE {'ok  ' if ok else 'FAIL'} {cid} kind={w['kind']} base={'ok' if bok else 'FAIL'} "
            f"head={'ok' if hok else 'FAIL'} {'CHANGED' if changed else 'same'} "
            f"len base={len(b) if b else 0} head={len(h) if h else 0}{extra}"
        )
        if not ok:
            print(f"  want_base={w['want_base']!r:.300}\n  got_base ={b!r:.300}")
            print(f"  want_head={w['want_head']!r:.300}\n  got_head ={h!r:.300}")
    print(f"CASES total={len(wants)}")
    for (kind, obs), n in sorted(table.items()):
        print(f"TABLE kind={kind} observed={obs} n={n}")
    other = [cid for cid, w in wants.items() if w["kind"] == "other"]
    print(f"CHANGED_OUTSIDE_FIX n={len(other)} ids={','.join(other)}")
    print(f"COMPARE fails={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
