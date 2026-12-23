#!/usr/bin/env python3
"""Adversarial cases for block_voters / accepting_voters of postfiatl1v2 PR #884.

Run with PYTHONPATH=<postfiatl1v2 tree at the PR head>/python. Builds its own validator-profile block (six
validators, compact precommit certificate, the shape of the `blocks` and `validators` RPC methods), applies one
change per case and compares the outcome with the expected one. The "main reader" column is what the base
SDK does with the same header: compact_voters(header["certificate"], 1, ...), the only reader before the PR.
Prints one table row per case and ends with "EDGE_RESULT cases=N as_expected=A findings=<ids>"; a case whose
outcome differs from the expected one is a finding. Exit 0 only if the findings are exactly KNOWN_FINDINGS (the ones
reported in the review), so a changed outcome in either direction fails the run.
"""
import base64
import copy
import struct
import sys

from postfiat_rpc import compact_votes as cv

NAMES = [f"validator-{i}" for i in range(6)]
CHAIN = {"chain_id": "edge-fixture", "genesis_hash": "0b" * 48}
# scheme -> (compact tag, public key bytes, signature bytes)
SCHEMES = {"ML-DSA-65": (1, 1952, 3309), "ML-DSA-87": (2, 2592, 4627), "SLH-DSA-SHA2-256s": (3, 64, 29792)}
HEIGHT = 12
KNOWN_FINDINGS = ["E21"]  # F1 of the review: a commit without precommit_qc raises KeyError, not the SDK's ValueError
COMMITTEE_ROOT = "22" * 48
REGISTRY_ROOT = "11" * 48


def vote_set(kind, signers, tag, length, root=COMMITTEE_ROOT, size=len(NAMES), tail=b""):
    raw = struct.pack(">BB48sHH", 1, kind, bytes.fromhex(root), size, len(signers))
    raw += b"".join(struct.pack(">HBH", p, tag, length) + bytes(length) for p in signers)
    return base64.b64encode(raw + tail).decode()


def block(scheme="ML-DSA-87", signers=(0, 1, 3, 4, 5)):
    tag, key_bytes, sig_bytes = SCHEMES[scheme]
    registry = {**CHAIN, "height": HEIGHT, "registry_root": REGISTRY_ROOT, "committee_root": COMMITTEE_ROOT,
                "vote_scheme": scheme, "validators": [
                    {"node_id": n, "algorithm_id": scheme, "public_key_hex": f"{i + 16:02x}" * key_bytes}
                    for i, n in enumerate(NAMES)]}
    block_hash = "ab" * 48

    def qc(phase, kind, cid):
        return {"phase": phase, "round": {"height": HEIGHT, "view": 0}, "certificate_id": cid,
                "block": {"height": HEIGHT, "block_id": block_hash}, "validators": list(NAMES), "quorum": 5,
                "domain": {**CHAIN, "committee_root": COMMITTEE_ROOT},
                "vote_set": vote_set(kind, signers, tag, sig_bytes)}

    header = {"height": HEIGHT, "block_hash": block_hash, "certificate_id": "33" * 48,
              "consensus_v2_commit": {"prepare_qc": qc("prepare", 2, "44" * 48),
                                      "precommit_qc": qc("precommit", 3, "33" * 48)},
              "certificate": {"validators": list(NAMES), "quorum": 5, "registry_root": REGISTRY_ROOT,
                              "precommit": {"certificate_id": "33" * 48, "signer_positions": list(signers)}}}
    return header, registry


def precommit(h):
    return h["consensus_v2_commit"]["precommit_qc"]


def set_signers(signers, ref=None, tag=2, length=4627, **kw):
    def change(h, r):
        precommit(h)["vote_set"] = vote_set(3, signers, tag, length, **kw)
        h["certificate"]["precommit"]["signer_positions"] = list(signers if ref is None else ref)
    return change


def rename(h, r, i, name):
    r["validators"][i]["node_id"] = name
    for holder in (h["certificate"], precommit(h)):
        holder["validators"][i] = name


# id, area, case, change(header, registry), expected ("accepted N" or "refused: <ValueError text fragment>")
CASES = [
    ("E01", "registry", "two validators share one node_id",
     lambda h, r: rename(h, r, 2, NAMES[1]), "refused: invalid compact slot or committee"),
    ("E02", "registry", "registry rows not in sorted node_id order",
     lambda h, r: rename(h, r, 5, "validator-00"), "refused: invalid compact slot or committee"),
    ("E03", "registry", "registry served for another height",
     lambda h, r: r.update(height=HEIGHT - 1), "refused: registry is for another height"),
    ("E04", "registry", "SLH-DSA epoch registry but ML-DSA-87 signatures in the precommit",
     lambda h, r: (r.update(vote_scheme="SLH-DSA-SHA2-256s"),
                   [v.update(algorithm_id="SLH-DSA-SHA2-256s", public_key_hex="aa" * 64) for v in r["validators"]]),
     "refused: signature scheme differs from registered key"),
    ("E05", "registry", "legacy registry (no vote_scheme) with ML-DSA-65 keys reading an ML-DSA-65 precommit",
     lambda h, r: (r.pop("vote_scheme"), [v.update(algorithm_id="ML-DSA-65", public_key_hex="cc" * 1952)
                                          for v in r["validators"]],
                   set_signers((0, 1, 3, 4, 5), tag=1, length=3309)(h, r)), "accepted 5"),
    ("E06", "certificate", "precommit vote_set carries another committee root",
     lambda h, r: precommit(h).update(vote_set=vote_set(3, (0, 1, 3, 4, 5), 2, 4627, root="55" * 48)),
     "refused: invalid compact certificate header"),
    ("E07", "certificate", "header certificate has an explicit votes: null next to precommit",
     lambda h, r: h["certificate"].update(votes=None), "refused: ambiguous block certificate"),
    ("E08", "certificate", "precommit vote_set with one trailing byte",
     lambda h, r: precommit(h).update(vote_set=vote_set(3, (0, 1, 3, 4, 5), 2, 4627, tail=b"\0")),
     "refused: trailing compact vote data"),
    ("E09", "certificate", "precommit vote_set in non-canonical base64 (newline inserted)",
     lambda h, r: precommit(h).update(vote_set=precommit(h)["vote_set"][:8] + "\n" + precommit(h)["vote_set"][8:]),
     "refused: "),
    ("E10", "signer-position", "duplicate signer position in the reference only",
     lambda h, r: h["certificate"]["precommit"].update(signer_positions=[0, 1, 3, 4, 4]),
     "refused: block certificate differs from its precommit"),
    ("E11", "signer-position", "duplicate signer inside the precommit vote_set",
     set_signers((0, 1, 1, 3, 4), ref=[0, 1, 1, 3, 4]), "refused: invalid compact certificate signer or scheme"),
    ("E12", "signer-position", "signer position equal to committee size (6)",
     set_signers((0, 1, 3, 4, 6), ref=[0, 1, 3, 4, 6]), "refused: invalid compact certificate signer or scheme"),
    ("E13", "signer-position", "reference positions as strings",
     lambda h, r: h["certificate"]["precommit"].update(signer_positions=["0", "1", "3", "4", "5"]),
     "refused: block certificate differs from its precommit"),
    ("E14", "quorum", "four of six signers (below 2n/3+1 = 5)",
     set_signers((0, 1, 3, 4)), "refused: invalid compact certificate committee or quorum"),
    ("E15", "quorum", "certificate and precommit both claim quorum 4",
     lambda h, r: (h["certificate"].update(quorum=4), precommit(h).update(quorum=4)),
     "refused: invalid compact certificate committee or quorum"),
    ("E16", "quorum", "all six validators signed",
     set_signers((0, 1, 2, 3, 4, 5)), "accepted 6"),
    ("E17", "precommit", "precommit names the right block but view 3 (view is not part of the reference)",
     lambda h, r: precommit(h)["round"].update(view=3), "accepted 5"),
    ("E18", "precommit", "certificate.precommit is null",
     lambda h, r: h["certificate"].update(precommit=None), "refused: block certificate differs from its precommit"),
    ("E19", "precommit", "precommit names another block id at the same height",
     lambda h, r: precommit(h)["block"].update(block_id="cd" * 48),
     "refused: block certificate differs from its precommit"),
    ("E20", "precommit", "consensus_v2_commit is an empty object",
     lambda h, r: h.update(consensus_v2_commit={}), "refused: block certificate names a precommit but the block has no commit"),
    ("E21", "precommit", "commit without precommit_qc (prepare_qc only)",
     lambda h, r: h["consensus_v2_commit"].pop("precommit_qc"), "refused: "),
    ("E22", "precommit", "prepare_qc and precommit_qc swapped",
     lambda h, r: h.update(consensus_v2_commit={"prepare_qc": precommit(h), "precommit_qc": h["consensus_v2_commit"]["prepare_qc"]}),
     "refused: invalid compact certificate header"),
]


def outcome(fn):
    try:
        return f"accepted {len(fn())}"
    except ValueError as e:
        return f"refused: {e}"
    except Exception as e:  # anything that is not the SDK's ValueError refusal
        return f"raised {type(e).__name__}: {e}"


def matches(expected, actual):
    if expected.startswith("refused: "):
        return actual.startswith(expected)
    return actual == expected


def main():
    if not hasattr(cv, "block_voters"):
        sys.exit("block_voters missing: run with PYTHONPATH=<PR head tree>/python")
    h0, r0 = block()
    base_ok = outcome(lambda: cv.block_voters(h0, r0, HEIGHT))
    print(f"control (unchanged block): PR reader {base_ok}")
    findings = []
    print("| id | area | case | expected | PR reader (block_voters) | main reader (compact_voters kind 1) | verdict |")
    print("|---|---|---|---|---|---|---|")
    for cid, area, case, change, expected in CASES:
        h, r = copy.deepcopy((h0, r0))
        change(h, r)
        actual = outcome(lambda: cv.block_voters(h, r, HEIGHT))
        main_reader = outcome(lambda: cv.compact_voters(h["certificate"], 1, r, HEIGHT))
        verdict = "as expected" if matches(expected, actual) else "FINDING"
        if verdict == "FINDING":
            findings.append(cid)
        print(f"| {cid} | {area} | {case} | {expected} | {actual} | {main_reader} | {verdict} |")
    print(f"EDGE_RESULT cases={len(CASES)} as_expected={len(CASES) - len(findings)} findings={','.join(findings) or 'none'}")
    sys.exit(0 if base_ok == "accepted 5" and findings == KNOWN_FINDINGS else 1)


if __name__ == "__main__":
    main()
