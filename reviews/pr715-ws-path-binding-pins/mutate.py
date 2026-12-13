"""Hand mutants for the PR #715 review (applied to scratch copies of main, never to the tree).

Usage: python3 mutate.py <mutant> <file>     apply one mutant in place
       python3 mutate.py --check <tree>       check every mutant's old text occurs exactly once
Exit 0 on success, 3 if the old text does not occur exactly once.
"""
import sys
from pathlib import Path

# name: (path relative to the tree, old text, new text, what it reverts)
MUTANTS = {
    "M1": ("wallet-proxy/server.js",
           "        if (!WS_UPGRADE_PATHS.has(req.url.split('?', 1)[0])) return refuse(404);\n",
           "",
           "JS: drop the raw pathname check before the upgrade"),
    "M2": ("wallet-proxy/message-protocol.js",
           "    if (known.digest !== digest) throw new MessageProtocolError('MessageKeyBinding key_epoch conflict');\n",
           "    // mutant M2: same epoch accepted without comparing the binding hash\n",
           "JS: compare the epoch only, not the binding hash"),
    "M3": ("python/postfiat_rpc/message_protocol.py",
           "            if digest != known[1]:\n",
           "            if False:  # mutant M3: epoch compared without the binding hash\n",
           "Python: compare the epoch only, not the binding hash"),
    "M4": ("python/postfiat_rpc/message_protocol.py",
           "    require_cek_commitment: bool = True,\n",
           "    require_cek_commitment: bool = False,\n",
           "Python: CEK commitment optional by default again"),
}


def apply(name: str, target: Path) -> int:
    _, old, new, _ = MUTANTS[name]
    text = target.read_text()
    if text.count(old) != 1:
        print(f"MUTANT {name} NOT APPLIED: old text occurs {text.count(old)} times in {target.name}")
        return 3
    target.write_text(text.replace(old, new, 1))
    print(f"MUTANT {name} applied to {target.name}: {MUTANTS[name][3]}")
    return 0


def check(tree: Path) -> int:
    bad = 0
    for name, (rel, old, _, what) in MUTANTS.items():
        n = (tree / rel).read_text().count(old)
        print(f"MUTANT-TEXT {name} {rel} occurrences={n} ({what})")
        bad += n != 1
    return 3 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        sys.exit(check(Path(sys.argv[2])))
    if len(sys.argv) == 3 and sys.argv[1] in MUTANTS:
        sys.exit(apply(sys.argv[1], Path(sys.argv[2])))
    print(__doc__, file=sys.stderr)
    sys.exit(2)
