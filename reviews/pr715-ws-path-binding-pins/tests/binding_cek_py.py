"""Out-of-tree claim B/C tests (Python side) for postfiatorg/postfiatl1v2 PR #715.

Usage: python binding_cek_py.py <tree>/python
Imports the tree's own postfiat_rpc.message_protocol. Signatures are real ML-DSA-65
(dilithium-py from the tree's pinned requirements-test.txt, throwaway in-process keys).
The X-Wing KEM is a deterministic full-size stand-in passed as xwing_encap_fn /
xwing_decap_fn, as in the tree's own tests (the module takes the KEM as a callable).
Every binding case uses its own binding_pins dict. The parent API has no such keyword,
so pin-dependent cases fall back to the default store there and are expected RED.
Prints one CASE line per expectation and exits with the number of failed ones.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import re
import sys
from dataclasses import replace

sys.path.insert(0, sys.argv[1])
from dilithium_py.ml_dsa import ML_DSA_65  # noqa: E402
from postfiat_rpc import message_protocol as mp  # noqa: E402

HAS_PINS = "binding_pins" in inspect.signature(mp.verify_message_key_binding).parameters
failed = 0
total = 0


def expect(case_id: str, label: str, want, fn) -> None:
    """want is 'accept' or a regex the MessageProtocolError text must match."""
    global failed, total
    total += 1
    try:
        fn()
        got = "accept"
    except Exception as err:  # noqa: BLE001 - every outcome is reported
        got = "reject: " + " ".join(str(err).split())[:90]
    ok = got == "accept" if want == "accept" else (got != "accept" and re.search(want, got) is not None)
    if not ok:
        failed += 1
    shown = "accept" if want == "accept" else f"reject /{want}/"
    print(f"CASE {case_id} {label} expect={shown} got={got} -> {'PASS' if ok else 'FAIL'}")


def check(cond: bool, what: str) -> None:
    if not cond:
        raise AssertionError(what)


class Account:
    def __init__(self) -> None:
        self.pk, self.sk = ML_DSA_65.keygen()
        self.address = mp.derive_account_address(self.pk)

    def sign(self, preimage: bytes) -> bytes:
        return ML_DSA_65.sign(self.sk, preimage)


def verify_sig(preimage: bytes, sig: bytes, pubkey: bytes) -> bool:
    return ML_DSA_65.verify(pubkey, preimage, sig)


def toy_kem(seed: bytes):
    pk = hashlib.shake_256(b"pk:" + seed).digest(mp.XWING_PUBKEY_BYTES)

    def encap(peer_pk: bytes) -> tuple[bytes, bytes]:
        check(peer_pk == pk, "encap to unknown key")
        ct = hashlib.shake_256(b"ct:" + seed).digest(mp.XWING_CIPHERTEXT_BYTES)
        return ct, hashlib.sha256(b"ss:" + seed + ct).digest()

    def decap(ct: bytes) -> bytes:
        return hashlib.sha256(b"ss:" + seed + ct).digest()

    return pk, encap, decap


def main() -> int:
    alice, carol = Account(), Account()
    k1 = hashlib.shake_256(b"xwing-1").digest(mp.XWING_PUBKEY_BYTES)
    k2 = hashlib.shake_256(b"xwing-2").digest(mp.XWING_PUBKEY_BYTES)

    def sign(key=k1, epoch=0, created=1000, chain="chain-a", who=alice):
        return mp.create_message_key_binding(
            chain_id=chain, account=who.address, account_pubkey=who.pk, key_epoch=epoch,
            created_at_unix_ms=created, xwing_public_key=key, sign_fn=who.sign,
        )

    def verify(binding, pins):
        kw = {"binding_pins": pins} if HAS_PINS else {}
        return mp.verify_message_key_binding(binding, verify_signature_fn=verify_sig, **kw)

    def bad_sig(b):
        return replace(b, signature=bytes([b.signature[0] ^ 1]) + b.signature[1:])

    e0, e0key2, e0time = sign(), sign(key=k2), sign(created=1001)
    e1, e5 = sign(key=k2, epoch=1), sign(key=k2, epoch=5)
    print(f"# binding_pins keyword present: {HAS_PINS}")

    expect("CTRL1", "control: valid epoch-0 binding, fresh pin store", "accept", lambda: verify(e0.encode(), {}))

    pins: dict = {}
    verify(e0.encode(), pins)
    expect("A1", "identical replay (wire bytes)", "accept", lambda: verify(e0.encode(), pins))
    expect("A2", "identical replay (dataclass)", "accept", lambda: verify(e0, pins))

    pins = {}
    verify(e0.encode(), pins)
    expect("B1", "same epoch, different X-Wing key", "key_epoch conflict", lambda: verify(e0key2.encode(), pins))
    expect("B2", "same epoch, changed signed created_at", "key_epoch conflict", lambda: verify(e0time, pins))
    expect("B3", "original still accepted after both conflicts", "accept", lambda: verify(e0.encode(), pins))

    pins = {}
    verify(e0.encode(), pins)
    expect("C0", "forward rotation epoch 0 -> 1", "accept", lambda: verify(e1.encode(), pins))
    expect("C1", "rollback epoch 1 -> 0", "rollback", lambda: verify(e0.encode(), pins))

    pins = {}
    expect("D1", "bad signature on empty store", "signature invalid", lambda: verify(bad_sig(e0key2), pins))
    expect("D2", "store still empty after D1", "accept", lambda: check(pins == {}, f"pins={pins}"))
    verify(e0.encode(), pins)
    before = dict(pins)
    expect("D3", "bad signature at higher epoch 5", "signature invalid", lambda: verify(bad_sig(e5), pins))
    expect("D4", "bad signature same-epoch conflict", "signature invalid", lambda: verify(bad_sig(e0key2), pins))
    expect("D5", "pin store identical after D3/D4", "accept", lambda: check(pins == before, f"{pins} != {before}"))
    expect("D6", "valid epoch-0 replay after failed signatures", "accept", lambda: verify(e0.encode(), pins))
    expect("D7", "valid epoch-0 conflict still rejected after failures", "key_epoch conflict",
           lambda: verify(e0key2.encode(), pins))

    pins = {}
    verify(e1.encode(), pins)
    expect("E1", "same account, other chain, epoch 0", "accept", lambda: verify(sign(chain="chain-b").encode(), pins))
    expect("E2", "other account, same chain, epoch 0", "accept", lambda: verify(sign(who=carol).encode(), pins))
    expect("E3", "first account still pinned at epoch 1", "rollback", lambda: verify(e0.encode(), pins))

    pins = {}
    verify(e1.encode(), pins)
    stored = json.dumps([[list(k), [v[0], v[1].hex()]] for k, v in pins.items()])
    restored = {tuple(k): (v[0], bytes.fromhex(v[1])) for k, v in json.loads(stored)}
    expect("F0", "persisted store is non-empty", "accept", lambda: check(len(restored) >= 1, "empty store"))
    expect("F1", "restored: identical replay", "accept", lambda: verify(e1.encode(), restored))
    expect("F2", "restored: same-epoch conflict", "key_epoch conflict",
           lambda: verify(sign(key=k1, epoch=1).encode(), restored))
    expect("F3", "restored: rollback to epoch 0", "rollback", lambda: verify(e0.encode(), restored))

    # X-Wing width (already enforced in Python before #715): validly signed off-by-one keys.
    for case_id, size, want in (("X1", 1215, "1216 bytes"), ("X2", 1217, "1216 bytes"), ("X0", 1216, "accept")):
        key = (k1 + b"\x00")[:size]
        obj = replace(e0, chain_id=f"width-{case_id}", xwing_public_key=key, key_id=mp.compute_recipient_key_id(key))
        obj = replace(obj, signature=alice.sign(obj.signing_preimage()))
        expect(case_id, f"X-Wing key {size} bytes (validly signed)", want, lambda o=obj: verify(o, {}))

    # CEK commitment on PRIVATE and SEALED readers.
    bob_pk, encap, decap = toy_kem(b"bob")
    opts = dict(verify_signature_fn=verify_sig, recipient_key_id=mp.compute_recipient_key_id(bob_pk), xwing_decap_fn=decap)

    def with_commitment(sealed, commitment: bytes) -> bytes:
        env = sealed.envelope
        enc = mp.XWingEncryptionHeader.decode(env.encryption_header_bytes)
        env = replace(env, encryption_header_bytes=replace(enc, cek_commitment=commitment).encode())
        return replace(env, signature=alice.sign(env.signing_preimage())).encode()

    for vis, tag in ((mp.Visibility.PRIVATE, "PRIVATE"), (mp.Visibility.SEALED, "SEALED")):
        header = mp.MessageHeader(
            protocol_version=1, chain_id="test", sender_account=alice.address, visibility=vis,
            cipher_suite=mp.CipherSuite.XWING_XCHACHA20_POLY1305, kind=mp.ContentKind.CHAT,
            schema_id=mp.SCHEMA_ID_TEXT_V1,
        )
        body = f"cek-{tag}".encode()

        def seal(emit: bool, header=header, body=body):
            return mp.seal_envelope(
                header=header, body_plaintext=body, sender_pubkey=alice.pk, sign_fn=alice.sign,
                recipients=[mp.RecipientSpec(xwing_public_key=bob_pk, account="bob")],
                xwing_encap_fn=encap, emit_cek_commitment=emit,
            )

        good, legacy = seal(True), seal(False)
        commit = mp.XWingEncryptionHeader.decode(good.envelope.encryption_header_bytes).cek_commitment
        flipped = commit[:31] + bytes([commit[31] ^ 1])

        def opens(env_bytes, body=body, **extra):
            return lambda: check(mp.open_envelope(env_bytes, **opts, **extra).plaintext_body == body, "wrong body")

        t = tag[0]
        expect(f"K{t}0", f"{tag} control: commitment present, default options", "accept", opens(good.envelope_bytes))
        expect(f"K{t}1", f"{tag} no commitment, default options", "cek_commitment missing", opens(legacy.envelope_bytes))
        expect(f"K{t}2", f"{tag} no commitment, require_cek_commitment=True", "cek_commitment missing",
               opens(legacy.envelope_bytes, require_cek_commitment=True))
        expect(f"K{t}3", f"{tag} no commitment, legacy require_cek_commitment=False", "accept",
               opens(legacy.envelope_bytes, require_cek_commitment=False))
        expect(f"K{t}4", f"{tag} wrong 32-byte commitment, default", "cek_commitment mismatch",
               opens(with_commitment(good, flipped)))
        expect(f"K{t}5", f"{tag} wrong 32-byte commitment, legacy mode", "cek_commitment mismatch",
               opens(with_commitment(good, flipped), require_cek_commitment=False))
        expect(f"K{t}6", f"{tag} 31-byte commitment, legacy mode", "cek_commitment mismatch",
               opens(with_commitment(good, commit[:31]), require_cek_commitment=False))
        expect(f"K{t}7", f"{tag} 33-byte commitment, legacy mode", "cek_commitment mismatch",
               opens(with_commitment(good, commit + b"\x00"), require_cek_commitment=False))

    print(f"PYBINDING total={total} failed={failed}")
    return min(failed, 100)


if __name__ == "__main__":
    sys.exit(main())
