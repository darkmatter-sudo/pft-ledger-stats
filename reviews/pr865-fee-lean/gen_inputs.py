#!/usr/bin/env python3
"""Write the shared JSONL inputs for the Rust-vs-Lean-model fee differential (PR #865 review).

Usage: gen_inputs.py SEED RANDOM_PER_PAIR > inputs.jsonl
Every one of the 17 families x 4 signature schemes gets the same boundary set plus RANDOM_PER_PAIR seeded random rows.
"""
import json
import random
import sys

U64 = 2**64 - 1
FAMILIES = ["TransparentTransfer", "FastPayCert", "FastPayUnwrap", "FastPayDeposit", "FastLaneCertificate",
            "FastSwapSettlement", "Sp1Groth16Asset", "NavCoinMint", "OrchardNative", "AssetOrchardSwap",
            "AssetOrchardPrivateEgress", "AssetOrchardPrivatePrimary", "PqBiniusShielded", "NftMint",
            "NftOfferAccept", "GovernanceQuorumBatch", "GovernanceRelayedBatch"]
SCHEMES = ["MlDsa65", "MlDsa87", "SlhDsaRoot", "SlhDsaRootWithEveryday"]
NUM = ["payload_bytes", "creation_reserve", "quorum_votes", "input_count", "output_count", "proof_count",
       "orchard_action_count", "governance_work", "amendment_count", "pq_multiplier_bps"]


def around(x):
    return [v for v in (x - 1, x, x + 1) if 0 <= v <= U64]


# Specified boundaries: quanta, the max(...) floors, and every multiplier's u64 overflow point.
EDGES = {
    "payload_bytes": [0, 1, 511, 512, 513, 1024, U64 - 511, U64 - 1, U64],
    "creation_reserve": [0, 1, 1000, U64 - 1, U64],
    "quorum_votes": [0, 1, 3, *around(U64 // 16), U64],
    "input_count": [0, 1, 2, 5, U64 - 1, U64],
    "output_count": [0, 1, 2, 6, U64],
    "proof_count": [0, 1, 2, 3, *around(U64 // 5120), *around(U64 // 1050), *around(U64 // 1000),
                    *around(U64 // 250), *around(U64 // 42000), *around(U64 // 35000), U64],
    "orchard_action_count": [0, 1, 2, 3, *around(U64 // 2048), *around(U64 // 125), *around(U64 // 6000), U64],
    "governance_work": [0, 1, 7, U64 - 1, U64],
    "amendment_count": [0, 1, 4, 5, *around(U64 // 23296), U64],
    "pq_multiplier_bps": [0, 1, 9_999, 10_000, 10_001, 15_000, 20_000, *around(U64 // 4500), U64],
}


def base(fam, sig):
    return {"family": fam, "sig_scheme": sig, "payload_bytes": 0, "creates_new_account": False,
            "creation_reserve": 0, "quorum_votes": 0, "input_count": 0, "output_count": 0, "proof_count": 0,
            "orchard_action_count": 0, "governance_work": 0, "amendment_count": 0,
            "fastpay_pruning_active": False, "pq_multiplier_bps": 10_000}


def rand_val(rng):
    kind = rng.randrange(4)
    if kind == 0:
        return rng.randrange(0, 64)
    if kind == 1:
        return rng.randrange(0, 1 << 20)
    if kind == 2:
        return rng.randrange(0, 1 << rng.randrange(1, 65))
    return U64 - rng.randrange(0, 1 << 16)


def main():
    seed, per_pair = int(sys.argv[1]), int(sys.argv[2])
    rng = random.Random(seed)
    rows = []
    for fam in FAMILIES:
        for sig in SCHEMES:
            rows.append(("default", base(fam, sig)))
            for field, values in EDGES.items():
                for v in values:
                    for flags in ((False, False), (True, True)):
                        m = base(fam, sig)
                        m[field] = v
                        m["creates_new_account"], m["fastpay_pruning_active"] = flags
                        rows.append((f"edge:{field}={v}", m))
            for _ in range(per_pair):
                m = base(fam, sig)
                for field in NUM:
                    if rng.random() < 0.6:
                        m[field] = rand_val(rng)
                m["creates_new_account"] = rng.random() < 0.5
                m["fastpay_pruning_active"] = rng.random() < 0.5
                rows.append((f"random:seed={seed}", m))
    for i, (case, m) in enumerate(rows):
        print(json.dumps({"id": i, "case": case, **m}, separators=(",", ":")))


if __name__ == "__main__":
    main()
