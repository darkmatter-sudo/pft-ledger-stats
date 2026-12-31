#!/usr/bin/env python3
"""Independent arithmetic vectors for PR #955 PeerChargeConfig::for_coin_keys (COB-20 (3)).

Written from the rules stated in the PR description (scale for K >= 1 with extra = K - 1 saturating;
keep explicit zero threshold / zero decay; cap scaled thresholds at u64::MAX - 1 when the base threshold
is below u64::MAX; raise every strictly fatal weight (weight > base threshold) to scaled threshold + 1;
leave non-fatal weights alone) using plain Python integers clamped to u64, standard library only.

Usage: vectors.py            print CHECK lines for the PR's numeric claims, then one VEC line per vector
       vectors.py --compare F  also compare the VEC lines with the Rust harness output in file F (same format)
Exit 0 only if every CHECK passes (and, with --compare, every vector matches).
"""

import sys

U64 = (1 << 64) - 1
USIZE = U64  # 64-bit Linux target
FAILS = 0
DEFAULT = dict(
    drop=512,
    decay=128,
    drop_k=8,
    decay_k=2,
    valid=1,
    duplicate=16,
    malformed=128,
    oversized=513,
    bad_signature=256,
    bytes_per_point=256 * 1024,
)
WEIGHTS = ("duplicate", "malformed", "oversized", "bad_signature")


def check(name, got, want):
    global FAILS
    ok = got == want
    if not ok:
        FAILS += 1
    print(f"CHECK {'ok  ' if ok else 'FAIL'} {name}: got {got}" + ("" if ok else f" want {want}"))


def sat_add(a, b):
    return min(a + b, U64)


def sat_mul(a, b):
    return min(a * b, U64)


def for_coin_keys(cfg, k):
    out = dict(cfg)
    base = cfg["drop"]
    extra = max(k - 1, 0)
    if cfg["drop"] > 0:
        scaled = sat_add(cfg["drop"], sat_mul(extra, cfg["drop_k"]))
        out["drop"] = min(scaled, U64 - 1) if base < U64 else U64
    if cfg["decay"] > 0:
        out["decay"] = sat_add(cfg["decay"], sat_mul(extra, cfg["decay_k"]))
    fatal = sat_add(out["drop"], 1)
    for w in WEIGHTS:
        if cfg[w] > base:
            out[w] = max(cfg[w], fatal)
    return out


class Tracker:
    """Score in thousandths of a point; drop when score > threshold * 1000 (same rule as the base code)."""

    def __init__(self, cfg):
        self.cfg, self.last, self.score = cfg, 0, 0

    def decay_to(self, now):
        self.score = max(self.score - max(now - self.last, 0) * self.cfg["decay"], 0)
        self.last = max(now, self.last)

    def update(self, cfg, now):
        self.decay_to(now)
        self.cfg = cfg

    def charge(self, points, now):
        self.decay_to(now)
        self.score += points * 1000
        return "drop" if self.score > self.cfg["drop"] * 1000 else "keep"


def vec_line(name, k, c):
    return f"VEC {name} k={k} " + " ".join(f"{f}={c[f]}" for f in ("drop", "decay") + WEIGHTS)


def main():
    d = DEFAULT
    print("## claims from the PR description (defaults 512/128, +8/+2 per extra key)")
    for k, drop, decay in ((0, 512, 128), (1, 512, 128), (4, 536, 134), (300, 2904, 726)):
        c = for_coin_keys(d, k)
        check(f"K={k} drop_threshold", c["drop"], drop)
        check(f"K={k} decay_per_sec", c["decay"], decay)
    k300 = for_coin_keys(d, 300)
    check("ratio drop/decay stays 4 s at K=1", d["drop"] / d["decay"], 4.0)
    check("per-key ratio 8/2 = 4 s (2K points per round x 4 rounds)", d["drop_k"] / d["decay_k"], 4.0)
    t = Tracker(for_coin_keys(d, 1))
    check("K=1 config drops a single 2K=600 point burst (600 > 512)", t.charge(600, 0), "drop")
    t = Tracker(k300)
    check("K=300 keeps a 2,400 point burst (4 rounds of 2K)", t.charge(2400, 0), "keep")
    t = Tracker(k300)
    t.charge(600, 0)
    t.decay_to(1000)
    check("K=300 fades 600 points within 1 s (score thousandths)", t.score, 0)
    t = Tracker(k300)
    t.charge(2400, 0)
    t.decay_to(4000)
    check("K=300 fades 2,400 points within 4 s", t.score, 0)
    t = Tracker(k300)
    t.charge(2400, 0)
    t.decay_to(3000)
    check("K=300 2,400 points not yet gone at 3 s (726*3=2178)", t.score, (2400 - 2178) * 1000)
    k4, k3, k2 = (for_coin_keys(d, k) for k in (4, 3, 2))
    check("K=3 / K=2 thresholds (RemoveCoinKey shrink)", (k3["drop"], k2["drop"]), (528, 520))
    t = Tracker(k2)
    check("K=2 connected peer: 513 points Keep (513 <= 520)", t.charge(513, 0), "keep")
    t = Tracker(k2)
    check("K=2 connected peer: 769 points ShouldDrop (769 > 520)", t.charge(769, 0), "drop")
    check("oversized 513 stays fatal-at-base and is raised to K=300 threshold+1", k300["oversized"], 2905)
    check("bad_signature 256 (non-fatal) unchanged at K=300", k300["bad_signature"], 256)
    custom = dict(d, bad_signature=513)  # six_process.rs: bad_signature = drop_threshold + 1
    c2 = for_coin_keys(custom, 2)
    check(
        "custom bad_signature=513 stays fatal at K=2 (521 > 520)",
        (c2["bad_signature"], Tracker(c2).charge(c2["bad_signature"], 0)),
        (521, "drop"),
    )
    zero = dict(d, drop=0, decay=0)
    cz = for_coin_keys(zero, 300)
    check("zero threshold / zero decay overrides stay zero at K=300", (cz["drop"], cz["decay"]), (0, 0))
    cm = for_coin_keys(d, USIZE)
    check("K=usize::MAX threshold capped at u64::MAX-1", cm["drop"], U64 - 1)
    check("K=usize::MAX decay saturates at u64::MAX", cm["decay"], U64)
    check("K=usize::MAX oversized = u64::MAX (threshold+1, still > threshold)", cm["oversized"], U64)
    check("K=usize::MAX single fatal charge still drops", Tracker(cm).charge(cm["oversized"], 0), "drop")
    cmax = for_coin_keys(dict(d, drop=U64), 300)
    check("base threshold u64::MAX is kept at u64::MAX", cmax["drop"], U64)

    print("## piecewise decay across update_config (old rate up to the switch, new rate after)")
    t = Tracker(k300)
    t.charge(2000, 0)
    t.update(for_coin_keys(d, 1), 1000)
    t.decay_to(2000)
    check("K=300 -> K=1 at 1 s: 2000 - 726 - 128 points left at 2 s", t.score, (2000 - 726 - 128) * 1000)

    print("## vectors (compare with the Rust for_coin_keys() harness)")
    cases = [
        ("default", d),
        ("zero", zero),
        ("custom_badsig", custom),
        ("u64max_threshold", dict(d, drop=U64)),
        ("big_per_key", dict(d, drop_k=U64 // 2, decay_k=U64 // 2)),
        ("fatal_eq_threshold", dict(d, malformed=512)),
    ]
    ks = [0, 1, 2, 3, 4, 300, 1 << 32, USIZE - 1, USIZE]
    lines = [vec_line(n, k, for_coin_keys(c, k)) for n, c in cases for k in ks]
    for line in lines:
        print(line)
    print(f"vectors: {len(lines)}")
    if len(sys.argv) == 3 and sys.argv[1] == "--compare":
        with open(sys.argv[2], encoding="utf-8") as f:
            rust = [x.strip() for x in f if x.startswith("VEC ")]
        check("Rust harness vector count", len(rust), len(lines))
        diff = [(p, r) for p, r in zip(lines, rust, strict=False) if p != r]
        for p, r in diff[:10]:
            print(f"  python {p}\n  rust   {r}")
        check("Python vectors identical to Rust for_coin_keys() output", len(diff), 0)
    print(f"RESULT fails={FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
