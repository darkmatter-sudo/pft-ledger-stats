"""Hand-written mutants of python/postfiat_rpc/basis_policy.py at PR #757 head 8c9bc271
(_account_lamports L84-L91 and the sum at L106).

Usage: python3 -I mutants.py list
       python3 -I mutants.py apply <basis_policy.py> <id>   (rewrites the file in place)
Each mutant's old text must occur exactly once in the head file; apply exits 3 otherwise.
"""

import sys

IF = "    if delegated > balance:\n"
RAISE = "        raise ValueError(\n"
RET = "    return balance\n"
SUM = "    staked_lamports = sum(_account_lamports(obs) for obs in solana_observations)\n"

# id, old text, new text, note
MUTANTS = [
    ("M1", RET, "    return balance + delegated\n", "revert to balance + delegation (the bug the PR fixes)"),
    ("M2", RET, "    return delegated\n", "value the account at its delegation"),
    ("M3", IF, "    if False:\n", "drop the refusal"),
    ("M4", IF, "    if delegated >= balance:\n", "refuse delegation == balance too"),
    ("M5", IF, "    if delegated > balance and balance == 0:\n", "refuse only when the balance is zero"),
    (
        "M6",
        SUM,
        SUM.replace("for obs in solana_observations", "for obs in solana_observations[:1]"),
        "value only the first observation",
    ),
    ("M7", RAISE, "        raise RuntimeError(\n", "refuse with RuntimeError instead of ValueError"),
    (
        "M8",
        RET,
        "    return balance - Decimal(obs['stake']['rent_exempt_reserve_lamports'])\n",
        "exclude the rent-exempt reserve",
    ),
    ("M9", IF, "    if delegated > balance + 1:\n", "off-by-one: allow delegation one lamport above balance"),
]
EQUIVALENT = ()


def apply(path, mutant_id):
    _, old, new, _ = next(m for m in MUTANTS if m[0] == mutant_id)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    count = text.count(old)
    if count != 1:
        print(f"{mutant_id}: old text occurs {count} times, expected 1", file=sys.stderr)
        sys.exit(3)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new))


if __name__ == "__main__":
    if sys.argv[1] == "list":
        for mid, old, new, note in MUTANTS:
            eq = " [equivalent]" if mid in EQUIVALENT else ""
            print(f"{mid}\t{old.strip()}\t->\t{new.strip()}\t# {note}{eq}")
    else:
        apply(sys.argv[2], sys.argv[3])
