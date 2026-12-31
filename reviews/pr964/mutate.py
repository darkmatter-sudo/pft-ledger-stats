#!/usr/bin/env python3
"""K-scaled allowance mutants for the PR #964 review (used by mutants.sh), in crates/network/src/cobalt_v2.rs.

  mutate.py list                   -> one "id|file|why" line per mutant
  mutate.py apply  <id> <file>     -> replace the original text (exactly once); print its 1-based line
  mutate.py revert <id> <file>     -> replace the mutant text back (must occur exactly once); print its line
Exit 1 if the text to replace does not occur exactly once.
"""

import sys

NET = "crates/network/src/cobalt_v2.rs"
RESCALE_DOWN = (
    "new_t > 0 && new_t < old_t {\n"
    "            let q = self.score / old_t;\n"
    "            let r = self.score % old_t;\n"
    "            self.score = q\n"
    "                .saturating_mul(new_t)\n"
    "                .saturating_add(r.saturating_mul(new_t)"
)
MUTANTS = {
    "M1": (
        NET,
        "update_config: no downward rescale when K shrinks (score kept as-is)",
        "if self.score > 0 && old_t > 0 && new_t > 0 && new_t < old_t {",
        "if false && self.score > 0 && old_t > 0 && new_t > 0 && new_t < old_t {",
    ),
    "M2": (
        NET,
        "update_config: downward rescale rounds the remainder down (floor) instead of up (div_ceil)",
        RESCALE_DOWN + ".div_ceil(old_t));",
        RESCALE_DOWN + " / old_t);",
    ),
    "M3": (
        NET,
        "charge: drop at score == threshold (>= instead of >)",
        "if self.score > u128::from(cfg.drop_threshold) * 1000 {",
        "if self.score >= u128::from(cfg.drop_threshold) * 1000 {",
    ),
    "M4": (
        NET,
        "set_coin_participants: only view members get the K-scaled allowance",
        "let target = if self.view_members.contains(&peer.id)\n"
        "                || self.coin_participants.contains(&peer.id)\n",
        "let target = if self.view_members.contains(&peer.id)\n",
    ),
    "M5": (
        NET,
        "set_active_coin_keys: a K change rescales view members only (non-view coin participants skipped)",
        "if self.view_members.contains(&peer.id) || self.coin_participants.contains(&peer.id) {",
        "if self.view_members.contains(&peer.id) {",
    ),
    "M6": (
        NET,
        "set_active_coin_keys: K = 0 is not clamped to 1",
        "let active_coin_keys = active_coin_keys.max(1);",
        "let active_coin_keys = active_coin_keys;",
    ),
    "M7": (
        NET,
        "rescale_for_config: carried IP penalty rescaled only downward (upward transfer keeps the raw score)",
        "new_t > 0 && new_t != old_t {",
        "new_t > 0 && new_t < old_t {\n            // review mutant M7",
    ),
}


def swap(path, old, new):
    text = open(path, encoding="utf-8").read()
    n = text.count(old)
    if n != 1:
        print(f"expected exactly one occurrence, found {n}", file=sys.stderr)
        return 1
    common = next(
        (i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b), min(len(old), len(new))
    )
    print(text[: text.index(old) + common].count("\n") + 1)  # line of the first changed character
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new, 1))
    return 0


def main(argv):
    if argv[1:] == ["list"]:
        for mid, (path, why, _, _) in MUTANTS.items():
            print(f"{mid}|{path}|{why}")
        return 0
    if len(argv) == 4 and argv[1] in ("apply", "revert") and argv[2] in MUTANTS:
        _, _, old, new = MUTANTS[argv[2]]
        return swap(argv[3], old, new) if argv[1] == "apply" else swap(argv[3], new, old)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
