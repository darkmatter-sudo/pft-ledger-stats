#!/usr/bin/env python3
"""Stdlib-only Keccak-256 (the Ethereum variant: pad 0x01, not SHA3's 0x06) and the
4-byte function selectors PR #777 relies on.

The implementation is first validated against published Keccak-256 test vectors and
the three selectors exit_capacity.py already used before the PR (plus ERC-20
transfer); only then are the PR's selectors derived. hashlib.sha3_256 is printed
for "" to show it is NOT the hash Ethereum uses.

Usage: keccak.py   -> KAT/SELECTOR lines, "KECCAK fails=N", exit 0 only if N=0
"""
import hashlib
import sys

RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
ROT = [
    [0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56], [27, 20, 39, 8, 14],
]
M64 = (1 << 64) - 1


def rol(v, n):
    return ((v << n) | (v >> (64 - n))) & M64 if n else v


def keccak_f(a):
    for rc in RC:
        c = [a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ rol(c[(x + 1) % 5], 1) for x in range(5)]
        a = [[a[x][y] ^ d[x] for y in range(5)] for x in range(5)]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = rol(a[x][y], ROT[x][y])
        a = [[b[x][y] ^ (~b[(x + 1) % 5][y] & b[(x + 2) % 5][y]) for y in range(5)]
             for x in range(5)]
        a[0][0] ^= rc
    return a


def keccak256(data: bytes) -> bytes:
    rate = 136
    msg = bytearray(data) + b"\x01"
    msg += b"\x00" * (-len(msg) % rate)
    msg[-1] |= 0x80
    a = [[0] * 5 for _ in range(5)]
    for off in range(0, len(msg), rate):
        block = msg[off:off + rate]
        for i in range(rate // 8):
            x, y = i % 5, i // 5
            a[x][y] ^= int.from_bytes(block[8 * i:8 * i + 8], "little")
        a = keccak_f(a)
    out = b"".join(a[i % 5][i // 5].to_bytes(8, "little") for i in range(4))
    return out


def selector(sig: str) -> str:
    return "0x" + keccak256(sig.encode()).hex()[:8]


# Published Keccak-256 vectors (Ethereum / pre-NIST Keccak).
KAT = [
    (b"", "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"),
    (b"abc", "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"),
    (b"a" * 200, None),  # multi-block input: checked for length/determinism only
]
# Selectors already in exit_capacity.py before the PR (L91-94 comment, `cast sig`),
# plus the ERC-20 transfer selector, as checks of the implementation.
KNOWN = [
    ("totalObligations()", "0xfbe1f9eb"),
    ("paused()", "0x5c975abb"),
    ("balanceOf(address)", "0x70a08231"),
    ("transfer(address,uint256)", "0xa9059cbb"),
]
# What PR #777 adds (exit_capacity.py L97/L100 at head) and reuses for USDC.
DERIVE = [("isBlacklisted(address)", "0xfe575a87"), ("paused()", "0x5c975abb")]


def main() -> int:
    fails = 0
    for data, want in KAT:
        got = keccak256(data).hex()
        ok = len(got) == 64 and got == keccak256(bytes(data)).hex() and (want is None or got == want)
        fails += not ok
        label = data[:8].decode() + ("..." if len(data) > 8 else "")
        print(f"KAT {'ok  ' if ok else 'FAIL'} keccak256({label!r} len={len(data)}) = {got}")
    print(f"NOTE hashlib.sha3_256(b'') = {hashlib.sha3_256(b'').hexdigest()} (NIST SHA3, differs: not usable)")
    for sig, want in KNOWN:
        got = selector(sig)
        fails += got != want
        print(f"SELECTOR {'ok  ' if got == want else 'FAIL'} known   {sig} = {got} (expected {want})")
    for sig, pr in DERIVE:
        got = selector(sig)
        fails += got != pr
        print(f"SELECTOR {'ok  ' if got == pr else 'FAIL'} derived {sig} = {got} (PR #777 constant {pr})")
    near = ["isBlackListed(address)", "isBlacklisted(address )", "blacklisted(address)"]
    for sig in near:
        got = selector(sig)
        fails += got == "0xfe575a87"
        print(f"SELECTOR {'ok  ' if got != '0xfe575a87' else 'FAIL'} distinct {sig!r} = {got} (must differ)")
    print(f"KECCAK fails={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
