#!/usr/bin/env python3
"""Safety-check mutants for the PR #955 review (used by mutants.sh). All in crates/network/src/cobalt_v2.rs.

  mutate.py list                   -> one "id|file|why" line per mutant
  mutate.py apply  <id> <file>     -> replace the original text (exactly once); print its 1-based line
  mutate.py revert <id> <file>     -> replace the mutant text back (must occur exactly once); print its line
Exit 1 if the text to replace does not occur exactly once.
"""

import sys

NET = "crates/network/src/cobalt_v2.rs"
MUTANTS = {
    "M1": (
        NET,
        "for_coin_keys: u64::MAX - 1 cap removed (threshold may reach u64::MAX, fatal weight not > it)",
        "                scaled.min(u64::MAX - 1)",
        "                scaled",
    ),
    "M2": (
        NET,
        "for_coin_keys: fatal weights not raised to scaled threshold + 1 (fatal charges survivable)",
        "            if *weight > base_threshold {",
        "            if false && *weight > base_threshold {",
    ),
    "M3": (
        NET,
        "for_coin_keys: weight equal to the base threshold treated as fatal (> becomes >=)",
        "            if *weight > base_threshold {",
        "            if *weight >= base_threshold {",
    ),
    "M4": (
        NET,
        "update_config: no decay up to the switch (old penalty decays at the new rate retroactively)",
        "        self.decay_to(now_ms);\n        self.config = config;",
        "        self.config = config;",
    ),
    "M5": (
        NET,
        "set_active_coin_keys: K = 0 no longer clamped to 1",
        "let active_coin_keys = active_coin_keys.max(1);",
        "let active_coin_keys = active_coin_keys;",
    ),
    "M6": (
        NET,
        "authenticate: restored stranger tracker keeps its old allowance (update_config on restore removed)",
        "                        charges.update_config(self.config.charges, ms);\n",
        "                        // review mutant M6: update_config on restore removed\n",
    ),
    "M7": (
        NET,
        "for_coin_keys: decay rate no longer scaled with K (burst grows, fade time grows)",
        "        if self.decay_per_sec > 0 {",
        "        if false && self.decay_per_sec > 0 {",
    ),
    "M8": (
        NET,
        "set_active_coin_keys: member_answers meters not rescaled",
        "            peer.member_answers.update_config(scaled, ms);\n",
        "            // review mutant M8: member_answers rescale removed\n",
    ),
}


def swap(path, old, new):
    text = open(path, encoding="utf-8").read()
    n = text.count(old)
    if n != 1:
        print(f"expected exactly one occurrence, found {n}", file=sys.stderr)
        return 1
    print(text[: text.index(old)].count("\n") + 1)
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
