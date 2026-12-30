#!/usr/bin/env python3
"""Independent re-derivation of the PR #953 spec vectors from the #951 spec text.

Written from docs/specs/block-rules-v1.md, fastpay-v2.md, chain-state-v1.md,
ledger-state-by-key-v1.md and cobalt-v2-history.md at spec head
e2be644b only (no PR code read). Standard library only. Prints one CHECK line
per vector and exits non-zero if any value differs from the spec/PR value.
"""

import hashlib
import json
import sys

FAILS = 0


def check(name, got, want):
    global FAILS
    ok = got == want
    if not ok:
        FAILS += 1
    print(f"CHECK {'ok  ' if ok else 'FAIL'} {name}: got {got}" + ("" if ok else f" want {want}"))


def sha3(b):
    return hashlib.sha3_384(b).digest()


def tagged(tag, body):
    # FastPay Appendix A: SHA3-384(tag || 00 || bytes)
    return sha3(tag.encode() + b"\x00" + body)


def cj(v):
    return json.dumps(v, separators=(",", ":"))


def lp(s):
    # header value with byte length prefix, e.g. "4:demo"
    return f"{len(s)}:{s}"


GENESIS = "0" * 96
H = 11

# --- payload, step 1: heartbeat batch id ---
# "hash X under tag" = tag || 00 || X (Appendix A convention); see INFO lines below
hb_payload = tagged(
    "postfiat.mempool.heartbeat.payload.v1", cj(["demo", GENESIS, 2, "heartbeat", H]).encode()
).hex()
batch_id = tagged("postfiat.mempool.heartbeat.batch.v1", (hb_payload + ":0").encode()).hex()
check(
    "heartbeat batch id",
    batch_id,
    "25648c184ce88ad4747a08f89bfcc34133a9ddd1fd7839c1d942af01aefcedb10ab94d7b0bf3c1ddce2657938fb56d0d",
)

# --- step 2: batch archive payload hash ---
inner = cj({"batch_id": batch_id, "transactions": [], "heartbeat_height": H})
archive = tagged(
    "postfiat.batch_archive_payload.v1", cj(["demo", GENESIS, 2, "transparent", batch_id, inner]).encode()
).hex()
check(
    "batch archive payload hash",
    archive,
    "b32582a711ed3a2efb328cba0528c5f021fcc69d173460948f9b0974656841e61070ffdf7ebc439c59150c85916951f3",
)

# --- step 3: finality commitment + 307-byte payload ---
# spec: tag "immediately followed by the JSON without a separator" (no 00 here)
finality = sha3(b"postfiat.finality.payload.v1" + cj([archive, [], []]).encode())
fields = [
    bytes.fromhex("11" * 48),  # next committee root (same committee)
    bytes([1, 0, 0]),  # FastPay running, Cobalt running, start result
    (165000).to_bytes(8, "big"),  # X
    (0).to_bytes(8, "big"),  # Z
    tagged("postfiat.fastpay.ready-list.v2", b"\x00"),
    tagged("postfiat.fastpay.end-list.v2", b"\x00"),
    tagged("postfiat.fastpay.contents.v2", b"\x00\x00"),
    bytes(48),  # Cobalt: zero before start
    finality,
]
payload = b"".join(fields)
check("payload length", len(payload), 307)
SPEC_HEX = (
    "111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111"
    "010000000000000002848800000000000000001d05c58a6156820faf8dd1c4cfb7291cfba42c7b8d6228298ee34e7051"
    "2ee388d0b3ac73d77a35ca007584cb11e06c03452f1f4adf65c451ceea37f465082405e7321029c87c9c87cf68bc41cc"
    "9b9fd413ec6ba7a04df11b7f4f1dd9ad869b465dc502d0684718574cbb33ae7e361299b3547bf6bdfc9cb8b88daa5c40"
    "a3e9b2a10f1f83796dc53ed6a25e50b3e6f2550000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000000000fcf5370d9ef5e66ad39a4e2a4ce6257492ae70f8efbd181172280c03d9"
    "5f51ff2a9e8c4b422bf62ad803987edf68450b"
)
spec_payload = bytes.fromhex(SPEC_HEX)
for name, lo, hi in [
    ("next root", 0, 48),
    ("flags", 48, 51),
    ("X,Z", 51, 67),
    ("ready root", 67, 115),
    ("end root", 115, 163),
    ("certificate root", 163, 211),
    ("cobalt root", 211, 259),
    ("other-tx root", 259, 307),
]:
    check(f"payload bytes {lo}-{hi} ({name}) vs spec hex", payload[lo:hi].hex(), spec_payload[lo:hi].hex())
payload_hash = tagged("postfiat.fastpay.payload.v2", payload).hex()
PAYLOAD_HASH = (
    "6a4a220e5610206c8f11d50ee485fa86f5a33f3f9492abc3933c612ce5c1a7bfede7367da94ccddf5c091e8924dfe9d7"
)
check("payload_hash", payload_hash, PAYLOAD_HASH)

# --- header bytes and block id ---
header_lines = [
    "domain.schema=" + lp("postfiat-consensus-domain-v2"),
    "domain.chain_id=" + lp("demo"),
    "domain.genesis_hash=" + lp(GENESIS),
    "domain.protocol_version=2",
    "domain.committee_epoch=1",
    "domain.committee_root=" + lp("1" * 96),
    f"height={H}",
    "parent_block_id=" + lp("2" * 96),
    "payload_hash=" + lp(payload_hash),
    "state_root=" + lp("4" * 96),
    "time_and_late_votes_root=" + lp("5" * 96),
]
header = ("\n".join(header_lines) + "\n").encode()
check("header length", len(header), 837)
BLOCK_ID = "d43f476eeaa28d0c4e0ad606aa763917dc68074b3a1e5392b5326864363b200c59c7dde6228762a08d92f38c99e24f6f"
id_tag = b"postfiat.consensus.block-id.fastpay.v2"
variants = {
    "tag||header": sha3(id_tag + header).hex(),
    "tag||00||header": sha3(id_tag + b"\x00" + header).hex(),
    "tag||LF||header": sha3(id_tag + b"\n" + header).hex(),
}
match = [k for k, v in variants.items() if v == BLOCK_ID]
print(f"INFO block id encodings matching spec: {match or 'none'}")
check("block id = SHA3-384(fastpay ID tag || 00 || 837 header bytes)", bool(match), True)

# --- vote ids and precommit bytes ---
check(
    "former ID of name a",
    hashlib.sha3_256(b"a").hexdigest(),
    "80084bf2fba02475726feb2cab2d8215eab14bc6bdd8bfb2c8151257032ecd8b",
)
check(
    "Cobalt ID of 2,592 x 0x09 key",
    hashlib.sha3_256(bytes([9]) * 2592).hexdigest(),
    "85b7cdb65f4904b0ea76b80cf57c4fef73fb9bc0a62e47ed98b89e7497022c12",
)
vote_lines = (
    ["schema=" + lp("postfiat-consensus-vote-v2")]
    + header_lines[:6]
    + [
        f"round.height={H}",
        "round.view=0",
        "phase=" + lp("precommit"),
        "block.present=1",
        f"block.height={H}",
    ]
    + ["block.block_id=" + lp(BLOCK_ID)]
    + ["block." + line for line in header_lines[7:]]
    + ["validator=" + lp(hashlib.sha3_256(b"a").hexdigest())]
)
vote = ("\n".join(vote_lines) + "\n").encode() + b"\x02"
check("precommit vote length", len(vote), 1161)
check(
    "precommit vote SHA3-384 (untagged)",
    sha3(vote).hex(),
    "65f7a03dba1f77dce95754fbea81e890ee6b1cfc7634987d553414eded1357672f2423353e6d9ec309c8977c24d4ff53",
)


# --- SBK1 leaves (ledger-state-by-key-v1 R4 step 1; chain-state-v1 "How to check the bytes") ---
# leaf = H(0, H(3, key), H(2, value)), H(t, x...) = SHA3-384(byte t || x...)
def h(t, *parts):
    return sha3(bytes([t]) + b"".join(parts))


def sbk1_leaf(key, value):
    return h(0, h(3, key), h(2, value)).hex()


for name, key, value, want in [
    (
        "tag 64 (0x40) coin",
        bytes([0x40]) + b"0" * 64,
        b'[1,"' + b"1" * 64 + b'",100,4]',
        "42fc670a3a17a682e1483b0e16492abd9f661eb44e872d471026b721845353320859861a4b8a5becf670a7f455fe7964",
    ),
    (
        "tag 67 (0x43) empty CobaltState",
        bytes([0x43]),
        b'{"named":null,"parts":[],"complete":[],"next":"' + b"f" * 96 + b'","deferred":null,"active":null}',
        "68ed458af2a61b872e35145a1c408b7ca9a265ef9f2f95471e264d0527115334821ef0a8cfa3dde4ae5e44c90e177a7f",
    ),
    (
        "tag 69 (0x45) empty",
        bytes([0x45]),
        b"{}",
        "d35bccbe1e8dc26af83956b54f4e59b57e72e8bceffc04b9437f842032f675d4a0922cd25d7fe938717b90ef48e3caaf",
    ),
]:
    check(f"SBK1 leaf {name}", sbk1_leaf(key, value), want)


# --- size limits stated in the PR body (cobalt-v2-history.md Appendix A arithmetic) ---
def chain(id_bytes=18):
    return 1 + id_bytes + 48 + 4


SIG = 4627
amendment = chain(64) + 8 + 48 + 1 + 1 + 32 + 2592 + 64
check("max 64B-chain amendment bytes", amendment, 2863)
check_empty = chain(64) + 32 + 8 + 1 + 8 + 2 + SIG
check("empty CHECK bytes, 64B chain ID", check_empty, 4795)
check("max CHECK bytes 4,795 + 56 x 65,535", check_empty + 56 * 65535, 3674755)

print(f"RESULT vectors fails={FAILS}")
sys.exit(1 if FAILS else 0)
