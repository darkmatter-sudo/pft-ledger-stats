#!/usr/bin/env python3
"""Mutants of PR #777's usdc_issuer_freeze gate in tools/nav-proof-watch/exit_capacity.py (head 32ba6859).

Each mutant replaces one exact text that occurs exactly once in the head file.
Usage:
  mutants.py list                    id<TAB>head line<TAB>old<TAB>new<TAB>what it breaks
  mutants.py apply <file> <id>       rewrite <file> in place; exit 1 unless old occurs exactly once
  mutants.py check <file>            every old occurs once in <file> and every mutated file compiles
"""
import sys

MUTANTS = [
    ("M1", 271, '"pass": not vault_blacklisted and not usdc_paused,', '"pass": not vault_blacklisted,',
     "gate ignores a paused USDC token"),
    ("M2", 271, '"pass": not vault_blacklisted and not usdc_paused,', '"pass": not usdc_paused,',
     "gate ignores a blacklisted vault"),
    ("M3", 126, "    if len(result) != 66:\n", "    if False:\n",
     "read_bool accepts answers of any length"),
    ("M4", 129, "    if value not in (0, 1):\n", "    if value < 0:\n",
     "read_bool accepts any value; only 1 means true"),
    ("M5", 214, 'usdc_paused = read_bool(eth_call(eth_rpc, usdc, selector("paused()"),',
     'usdc_paused = bool(read_uint(eth_call(eth_rpc, usdc, selector("paused()"),',
     "USDC paused() read leniently with read_uint (as the vault's paused() is): unreadable -> guessed"),
    ("M6", 214, 'usdc_paused = read_bool(eth_call(eth_rpc, usdc, selector("paused()"),',
     'usdc_paused = read_bool(eth_call(eth_rpc, vault, selector("paused()"),',
     "USDC paused() asked of the vault instead of the USDC token"),
    ("M7", 213, "is_blacklisted_data(vault), timeout))", "is_blacklisted_data(usdc), timeout))",
     "isBlacklisted asked about the USDC token address instead of the vault"),
    ("M8", 100, '"isBlacklisted(address)": "0x" + "fe575a87",', '"isBlacklisted(address)": "0x" + "fe575a88",',
     "wrong isBlacklisted selector"),
    ("M9", 126, "    if len(result) != 66:\n", "    if len(result) < 66:\n",
     "read_bool accepts answers longer than one word"),
]
EQUIVALENT = []  # none: every mutant changes observable behaviour for some input
# M5 needs a matching closing paren: read_uint(...) is wrapped in bool( ... ), so the line's
# trailing "timeout))" (L215) becomes "timeout)))" via this second, also exactly-once, edit.
EXTRA = {"M5": ('selector("paused()"),\n                                     timeout))\n',
                'selector("paused()"),\n                                     timeout)))\n')}


def apply(text, mid):
    m = next(m for m in MUTANTS if m[0] == mid)
    edits = [(m[2], m[3])] + ([EXTRA[mid]] if mid in EXTRA else [])
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f"{mid}: old text occurs {text.count(old)} times, not once: {old!r}")
        text = text.replace(old, new)
    return text


def main(argv):
    if argv == ["list"]:
        for mid, line, old, new, what in MUTANTS:
            print(f"{mid}\tL{line}\t{old.strip()!r}\t{new.strip()!r}\t{what}")
        return 0
    if len(argv) == 3 and argv[0] == "apply":
        path = argv[1]
        with open(path, encoding="utf-8") as f:
            text = f.read()
        out = apply(text, argv[2])
        with open(path, "w", encoding="utf-8") as f:
            f.write(out)
        return 0
    if len(argv) == 2 and argv[0] == "check":
        with open(argv[1], encoding="utf-8") as f:
            text = f.read()
        lines = text.splitlines(keepends=True)
        fails = 0
        for mid, line, old, new, what in MUTANTS:
            try:
                out = apply(text, mid)
                compile(out, f"{mid}.py", "exec")
                at = old.strip().split("\n")[0] in lines[line - 1]
                ok = at
                print(f"SELFTEST {'ok  ' if ok else 'FAIL'} {mid} old text once, on head L{line}: {at}; mutated file compiles")
            except (SystemExit, SyntaxError) as exc:
                ok = False
                print(f"SELFTEST FAIL {mid} {exc}")
            fails += not ok
        print(f"SELFTEST fails={fails}")
        return 1 if fails else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
