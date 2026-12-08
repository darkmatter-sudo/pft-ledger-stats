"""txsig/ shared helpers (Python 3 stdlib only): binary STObject codec, transaction signing data,
signature checks, tx hash and parent-ledger authorization.

Nothing here trusts a server-reported value: tx IDs, account IDs, signing data and signer weights
are rebuilt from the serialized bytes. Signature math is reused from dunl/lib_dunl.py (pure-Python
Ed25519 and ECDSA secp256k1 over SHA-512-Half, the scheme of postfiatd's verify()).

Sources (postfiatd 1.0.9 = rippled codebase; paths in postfiatorg/postfiatd):
  field ids / notSigning     include/xrpl/protocol/detail/sfields.macro
  type ids                   include/xrpl/protocol/SField.h (STYPE list)
  hash prefixes              include/xrpl/protocol/HashPrefix.h  TXN / STX / SMT
  single-sign data           STX\\0 || tx serialized without notSigning fields (STTx::getSigningData)
  multi-sign data            SMT\\0 || same || signer AccountID (20 raw bytes) (Sign.h
                             finishMultiSigningData)
  tx ID                      SHA-512Half(TXN\\0 || tx_blob)
  account ID                 RIPEMD-160(SHA-256(33-byte public key)) (calcAccountID)
  authorization              Transactor::checkSingleSign / checkMultiSign, STTx::checkMultiSign
"""

import hashlib
import os
import struct
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "dunl"))
import lib_dunl  # noqa: E402

PREFIX_TXID = b"TXN\x00"
PREFIX_SIGN = b"STX\x00"
PREFIX_MULTISIGN = b"SMT\x00"

# (type, field) ids from sfields.macro
F_FLAGS = (2, 2)
F_SEQUENCE = (2, 4)
F_TX_TYPE = (1, 2)
F_LE_TYPE = (1, 1)
F_SIGNER_WEIGHT = (1, 3)
F_TX_RESULT = (16, 3)
F_TX_INDEX = (2, 28)
F_SIGNER_QUORUM = (2, 35)
F_LEDGER_INDEX = (5, 6)
F_SIGNING_PUB_KEY = (7, 3)
F_TXN_SIGNATURE = (7, 4)
F_ACCOUNT = (8, 1)
F_REGULAR_KEY = (8, 8)
F_DELEGATE = (8, 12)
F_CREATED = (14, 3)
F_DELETED = (14, 4)
F_MODIFIED = (14, 5)
F_FINAL = (14, 7)
F_NEW = (14, 8)
F_SIGNER_ENTRY = (14, 11)
F_SIGNER = (14, 16)
F_SIGNERS = (15, 3)
F_SIGNER_ENTRIES = (15, 4)
F_AFFECTED = (15, 8)
OBJECT_END = (14, 1)
ARRAY_END = (15, 1)

# SField::notSigning in sfields.macro: excluded from the signing data (top level only, like
# STObject::add(s, omitSigningFields))
NOT_SIGNING = {(7, 4), (7, 6), (7, 18), (14, 37), (15, 3), (15, 31)}

LT_ACCOUNT_ROOT = 0x0061
LT_SIGNER_LIST = 0x0053
LSF_DISABLE_MASTER = 0x00100000
TF_FULLY_CANONICAL_SIG = 0x80000000
# keylet::amendments() = SHA-512Half(0x0066); features.macro amendment ids = SHA-512Half(name)
AMENDMENTS_KEYLET = bytes.fromhex("7DB0788C020F02780A673DC74757F23823FA3014C1866E72CC4CD8B226CD6EF4")
F_AMENDMENTS = (19, 3)
REQUIRE_FULLY_CANONICAL_SIG = hashlib.sha512(b"RequireFullyCanonicalSig").digest()[:32]
TF_INNER_BATCH_TXN = 0x40000000
# transactions.macro (postfiatd 758fc05); pseudo types per STTx.cpp isPseudoTx
PSEUDO_TX_TYPES = {100: "EnableAmendment", 101: "SetFee", 102: "UNLModify", 1501: "ValidatorVote"}
TX_TYPES = {
    0: "Payment",
    1: "EscrowCreate",
    2: "EscrowFinish",
    3: "AccountSet",
    4: "EscrowCancel",
    5: "SetRegularKey",
    7: "OfferCreate",
    8: "OfferCancel",
    10: "TicketCreate",
    12: "SignerListSet",
    13: "PaymentChannelCreate",
    14: "PaymentChannelFund",
    15: "PaymentChannelClaim",
    16: "CheckCreate",
    17: "CheckCash",
    18: "CheckCancel",
    19: "DepositPreauth",
    20: "TrustSet",
    21: "AccountDelete",
    25: "NFTokenMint",
    26: "NFTokenBurn",
    27: "NFTokenCreateOffer",
    28: "NFTokenCancelOffer",
    29: "NFTokenAcceptOffer",
    30: "Clawback",
    31: "AMMClawback",
    35: "AMMCreate",
    36: "AMMDeposit",
    37: "AMMWithdraw",
    38: "AMMVote",
    39: "AMMBid",
    40: "AMMDelete",
    49: "DIDSet",
    50: "DIDDelete",
    51: "OracleSet",
    52: "OracleDelete",
    54: "MPTokenIssuanceCreate",
    55: "MPTokenIssuanceDestroy",
    56: "MPTokenIssuanceSet",
    57: "MPTokenAuthorize",
    58: "CredentialCreate",
    59: "CredentialAccept",
    60: "CredentialDelete",
    61: "NFTokenModify",
    64: "DelegateSet",
    71: "Batch",
}

FIXED = {
    1: 2,
    2: 4,
    3: 8,
    4: 16,
    5: 32,
    9: 12,
    10: 4,
    11: 8,
    16: 1,
    17: 20,
    20: 12,
    21: 24,
    22: 48,
    23: 64,
    26: 20,
}
VL_TYPES = {7, 8, 19}
B58 = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"


class CodecError(ValueError):
    pass


def sha512half(*parts):
    return hashlib.sha512(b"".join(parts)).digest()[:32]


# ---------------------------------------------------------------- RIPEMD-160
# Pure Python (OpenSSL 3 no longer ships it in the default provider). Bosselaers' reference
# constants; tests pin the published test vectors.
_RL = [
    0,
    1,
    2,
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    14,
    15,
    7,
    4,
    13,
    1,
    10,
    6,
    15,
    3,
    12,
    0,
    9,
    5,
    2,
    14,
    11,
    8,
    3,
    10,
    14,
    4,
    9,
    15,
    8,
    1,
    2,
    7,
    0,
    6,
    13,
    11,
    5,
    12,
    1,
    9,
    11,
    10,
    0,
    8,
    12,
    4,
    13,
    3,
    7,
    15,
    14,
    5,
    6,
    2,
    4,
    0,
    5,
    9,
    7,
    12,
    2,
    10,
    14,
    1,
    3,
    8,
    11,
    6,
    15,
    13,
]
_RR = [
    5,
    14,
    7,
    0,
    9,
    2,
    11,
    4,
    13,
    6,
    15,
    8,
    1,
    10,
    3,
    12,
    6,
    11,
    3,
    7,
    0,
    13,
    5,
    10,
    14,
    15,
    8,
    12,
    4,
    9,
    1,
    2,
    15,
    5,
    1,
    3,
    7,
    14,
    6,
    9,
    11,
    8,
    12,
    2,
    10,
    0,
    4,
    13,
    8,
    6,
    4,
    1,
    3,
    11,
    15,
    0,
    5,
    12,
    2,
    13,
    9,
    7,
    10,
    14,
    12,
    15,
    10,
    4,
    1,
    5,
    8,
    7,
    6,
    2,
    13,
    14,
    0,
    3,
    9,
    11,
]
_SL = [
    11,
    14,
    15,
    12,
    5,
    8,
    7,
    9,
    11,
    13,
    14,
    15,
    6,
    7,
    9,
    8,
    7,
    6,
    8,
    13,
    11,
    9,
    7,
    15,
    7,
    12,
    15,
    9,
    11,
    7,
    13,
    12,
    11,
    13,
    6,
    7,
    14,
    9,
    13,
    15,
    14,
    8,
    13,
    6,
    5,
    12,
    7,
    5,
    11,
    12,
    14,
    15,
    14,
    15,
    9,
    8,
    9,
    14,
    5,
    6,
    8,
    6,
    5,
    12,
    9,
    15,
    5,
    11,
    6,
    8,
    13,
    12,
    5,
    12,
    13,
    14,
    11,
    8,
    5,
    6,
]
_SR = [
    8,
    9,
    9,
    11,
    13,
    15,
    15,
    5,
    7,
    7,
    8,
    11,
    14,
    14,
    12,
    6,
    9,
    13,
    15,
    7,
    12,
    8,
    9,
    11,
    7,
    7,
    12,
    7,
    6,
    15,
    13,
    11,
    9,
    7,
    15,
    11,
    8,
    6,
    6,
    14,
    12,
    13,
    5,
    14,
    13,
    13,
    7,
    5,
    15,
    5,
    8,
    11,
    14,
    14,
    6,
    14,
    6,
    9,
    12,
    9,
    12,
    5,
    15,
    8,
    8,
    5,
    12,
    9,
    12,
    5,
    14,
    6,
    8,
    13,
    6,
    5,
    15,
    13,
    11,
    11,
]
_KL = [0x00000000, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E]
_KR = [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0x00000000]
_M32 = 0xFFFFFFFF


def _rf(j, x, y, z):
    if j < 16:
        return x ^ y ^ z
    if j < 32:
        return (x & y) | (~x & z)
    if j < 48:
        return (x | ~y) ^ z
    if j < 64:
        return (x & z) | (y & ~z)
    return x ^ (y | ~z)


def _rol(x, n):
    x &= _M32
    return ((x << n) | (x >> (32 - n))) & _M32


def ripemd160(data):
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    msg = data + b"\x80" + b"\x00" * ((55 - len(data)) % 64) + struct.pack("<Q", 8 * len(data))
    for off in range(0, len(msg), 64):
        x = struct.unpack("<16I", msg[off : off + 64])
        al, bl, cl, dl, el = h
        ar, br, cr, dr, er = h
        for j in range(80):
            r = j // 16
            t = _rol(al + _rf(j, bl, cl, dl) + x[_RL[j]] + _KL[r], _SL[j]) + el
            al, el, dl, cl, bl = el, dl, _rol(cl, 10), bl, t & _M32
            t = _rol(ar + _rf(79 - j, br, cr, dr) + x[_RR[j]] + _KR[r], _SR[j]) + er
            ar, er, dr, cr, br = er, dr, _rol(cr, 10), br, t & _M32
        t = (h[1] + cl + dr) & _M32
        h[1] = (h[2] + dl + er) & _M32
        h[2] = (h[3] + el + ar) & _M32
        h[3] = (h[4] + al + br) & _M32
        h[4] = (h[0] + bl + cr) & _M32
        h[0] = t
    return struct.pack("<5I", *h)


def account_id(pubkey):
    """20-byte AccountID of a 33-byte public key (ED-prefixed Ed25519 or compressed secp256k1)."""
    return ripemd160(hashlib.sha256(pubkey).digest())


def encode_address(aid):
    payload = b"\x00" + aid
    raw = payload + hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return B58[0] * (len(raw) - len(raw.lstrip(b"\x00"))) + out


def decode_address(addr):
    n = 0
    for ch in addr:
        i = B58.find(ch)
        if i < 0:
            raise ValueError(f"bad base58 character in {addr!r}")
        n = n * 58 + i
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    raw = b"\x00" * (len(addr) - len(addr.lstrip(B58[0]))) + raw
    if len(raw) != 25 or raw[0] != 0:
        raise ValueError(f"not a classic address: {addr!r}")
    if hashlib.sha256(hashlib.sha256(raw[:21]).digest()).digest()[:4] != raw[21:]:
        raise ValueError(f"bad checksum: {addr!r}")
    return raw[1:21]


def account_keylet(aid):
    return sha512half(b"\x00\x61", aid)


def signer_list_keylet(aid):
    return sha512half(b"\x00\x53", aid, b"\x00\x00\x00\x00")


# ---------------------------------------------------------------- binary codec


def vl_prefix(n):
    if n <= 192:
        return bytes([n])
    if n <= 12480:
        n -= 193
        return bytes([193 + (n >> 8), n & 0xFF])
    if n <= 918744:
        n -= 12481
        return bytes([241 + (n >> 16), (n >> 8) & 0xFF, n & 0xFF])
    raise CodecError(f"VL length {n} too large")


def _vl_len(data, i):
    if i >= len(data):
        raise CodecError("truncated VL length")
    n = data[i]
    i += 1
    if n > 240:
        if n > 254 or i + 1 >= len(data):
            raise CodecError("bad VL length")
        n = 12481 + (n - 241) * 65536 + data[i] * 256 + data[i + 1]
        i += 2
    elif n > 192:
        if i >= len(data):
            raise CodecError("truncated VL length")
        n = 193 + (n - 193) * 256 + data[i]
        i += 1
    return n, i


def _field_id(data, i):
    if i >= len(data):
        raise CodecError("truncated field id")
    b = data[i]
    i += 1
    t, f = b >> 4, b & 0x0F
    if t == 0:
        if i >= len(data):
            raise CodecError("truncated field id")
        t = data[i]
        i += 1
        if t < 16:
            raise CodecError("non-canonical type code")
    if f == 0:
        if i >= len(data):
            raise CodecError("truncated field id")
        f = data[i]
        i += 1
        if f < 16:
            raise CodecError("non-canonical field code")
    return t, f, i


def _need(data, i, n, what):
    if i + n > len(data):
        raise CodecError(f"truncated {what}")
    return i + n


def _skip_value(data, i, t):
    """Index just past the value of type t starting at i (STObject/STArray recurse)."""
    if t in FIXED:
        return _need(data, i, FIXED[t], f"type {t}")
    if t in VL_TYPES:
        n, i = _vl_len(data, i)
        return _need(data, i, n, f"VL type {t}")
    if t == 6:  # STAmount: native 8, MPT 33, IOU 48
        _need(data, i, 1, "Amount")
        if data[i] & 0x80:
            return _need(data, i, 48, "IOU Amount")
        if data[i] & 0x20:
            return _need(data, i, 33, "MPT Amount")
        return _need(data, i, 8, "Amount")
    if t == 24:  # STIssue: XRP 20, IOU 40, MPT 44 (issuer, noAccount, sequence)
        _need(data, i, 20, "Issue")
        if data[i : i + 20] == bytes(20):
            return i + 20
        _need(data, i, 40, "Issue")
        if data[i + 20 : i + 40] == bytes(19) + b"\x01":
            return _need(data, i, 44, "MPT Issue")
        return i + 40
    if t == 25:  # STXChainBridge: Account(VL) Issue Account(VL) Issue
        for kind in (8, 24, 8, 24):
            i = _skip_value(data, i, kind)
        return i
    if t == 18:  # STPathSet
        while True:
            _need(data, i, 1, "PathSet")
            b = data[i]
            i += 1
            if b == 0x00:
                return i
            if b == 0xFF:
                continue
            if b & ~0x31:
                raise CodecError(f"bad path element type {b:#x}")
            n = 20 * ((b & 0x01 != 0) + (b & 0x10 != 0) + (b & 0x20 != 0))
            i = _need(data, i, n, "path element")
    if t == 14:
        _fields, i = _parse(data, i, OBJECT_END)
        return i
    if t == 15:
        while True:
            t2, f2, j = _field_id(data, i)
            if (t2, f2) == ARRAY_END:
                return j
            if t2 != 14:
                raise CodecError("STArray element is not an STObject")
            i = _skip_value(data, j, 14)
    raise CodecError(f"unsupported field type {t}")


def _parse(data, i, end):
    out = []
    prev = (0, 0)
    while i < len(data):
        start = i
        t, f, j = _field_id(data, i)
        if (t, f) == end:
            return out, j
        if (t, f) <= prev:
            raise CodecError(f"field ({t},{f}) out of canonical order")
        prev = (t, f)
        vstart = j
        if t in VL_TYPES:
            n, vstart = _vl_len(data, j)
        k = _skip_value(data, j, t)
        out.append((t, f, start, k, vstart))
        i = k
    if end is not None:
        raise CodecError("missing end marker")
    return out, i


def parse_object(data):
    """Top-level STObject bytes -> [(type, field, start, end, value_start)]; ValueError on
    truncation, unknown types, non-canonical order or trailing bytes."""
    fields, i = _parse(data, 0, None)
    if i != len(data):
        raise CodecError("trailing bytes")
    return fields


def decode_object(data):
    """-> {(type, field): value}. Leaf values are bytes (VL content for VL types); STObject values
    are dicts, STArray values are lists of (inner field id, dict)."""
    return _decode(data, parse_object(data))


def _decode(data, fields):
    out = {}
    for t, f, _s, e, v in fields:
        if t == 14:
            inner, _ = _parse(data, v, OBJECT_END)
            out[(t, f)] = _decode(data, inner)
        elif t == 15:
            items = []
            i = v
            while True:
                t2, f2, j = _field_id(data, i)
                if (t2, f2) == ARRAY_END:
                    break
                inner, i = _parse(data, j, OBJECT_END)
                items.append(((t2, f2), _decode(data, inner)))
            out[(t, f)] = items
        else:
            out[(t, f)] = bytes(data[v:e])
    return out


def u(b):
    return int.from_bytes(b, "big")


# ---------------------------------------------------------------- transactions


def tx_id(blob):
    return sha512half(PREFIX_TXID, blob)


def signing_body(blob, fields=None):
    """Top-level serialization without the notSigning fields."""
    fields = parse_object(blob) if fields is None else fields
    return b"".join(blob[s:e] for t, f, s, e, _v in fields if (t, f) not in NOT_SIGNING)


def decode_tx(blob):
    fields = parse_object(blob)
    obj = _decode(blob, fields)
    for need in (F_TX_TYPE, F_ACCOUNT, F_SIGNING_PUB_KEY):
        if need not in obj:
            raise CodecError(f"missing field {need}")
    signers = []
    for fid, s in obj.get(F_SIGNERS, []):
        if fid != F_SIGNER:
            raise CodecError("Signers element is not a Signer")
        for need in (F_ACCOUNT, F_SIGNING_PUB_KEY, F_TXN_SIGNATURE):
            if need not in s:
                raise CodecError(f"Signer missing field {need}")
        signers.append({"account": s[F_ACCOUNT], "key": s[F_SIGNING_PUB_KEY], "sig": s[F_TXN_SIGNATURE]})
    ttype = u(obj[F_TX_TYPE])
    return {
        "type": ttype,
        "type_name": PSEUDO_TX_TYPES.get(ttype) or TX_TYPES.get(ttype, f"type{ttype}"),
        "account": obj[F_ACCOUNT],
        "delegate": obj.get(F_DELEGATE),
        "flags": u(obj.get(F_FLAGS, b"\x00" * 4)),
        "key": obj[F_SIGNING_PUB_KEY],
        "sig": obj.get(F_TXN_SIGNATURE),
        "signers": signers if F_SIGNERS in obj else None,
        "body": signing_body(blob, fields),
        "id": tx_id(blob),
    }


def key_type(key):
    if len(key) == 33 and key[0] == 0xED:
        return "ed25519"
    if len(key) == 33 and key[0] in (2, 3):
        return "secp256k1"
    return "unknown"


def check_sig(key, message, sig):
    """-> (ok, low_s). low_s is None for Ed25519 (no malleable form: lib_dunl requires S < L)."""
    kt = key_type(key)
    if kt == "unknown" or not sig:
        return False, None
    try:
        ok = lib_dunl.verify(key.hex(), message, sig)
    except ValueError:
        ok = False
    return ok, (lib_dunl.der_low_s(sig) if kt == "secp256k1" else None)


# ---------------------------------------------------------------- ledger state


def decode_account_root(blob):
    o = decode_object(blob)
    if u(o.get(F_LE_TYPE, b"")) != LT_ACCOUNT_ROOT:
        raise CodecError("not an AccountRoot")
    return state_from_fields(LT_ACCOUNT_ROOT, o)


def decode_signer_list(blob):
    o = decode_object(blob)
    if u(o.get(F_LE_TYPE, b"")) != LT_SIGNER_LIST:
        raise CodecError("not a SignerList")
    return state_from_fields(LT_SIGNER_LIST, o)


def state_from_fields(lt, o):
    if lt == LT_ACCOUNT_ROOT:
        return {
            "account": o[F_ACCOUNT],
            "flags": u(o.get(F_FLAGS, b"\x00" * 4)),
            "regular_key": o.get(F_REGULAR_KEY),
        }
    entries = {}
    for fid, e in o.get(F_SIGNER_ENTRIES, []):
        if fid != F_SIGNER_ENTRY:
            raise CodecError("SignerEntries element is not a SignerEntry")
        entries[e[F_ACCOUNT]] = u(e[F_SIGNER_WEIGHT])
    return {"quorum": u(o[F_SIGNER_QUORUM]), "entries": entries}


def meta_changes(meta_blob):
    """Binary tx metadata -> (TransactionIndex, [(kind, ledger_entry_type, index, fields)])
    for AccountRoot and SignerList nodes. kind = created|modified|deleted; fields = the final
    (or new) field dict, None for deleted."""
    o = decode_object(meta_blob)
    out = []
    for fid, node in o.get(F_AFFECTED, []):
        kind = {F_CREATED: "created", F_MODIFIED: "modified", F_DELETED: "deleted"}.get(fid)
        if kind is None:
            raise CodecError(f"unknown AffectedNodes element {fid}")
        lt = u(node[F_LE_TYPE])
        if lt not in (LT_ACCOUNT_ROOT, LT_SIGNER_LIST):
            continue
        fields = None if kind == "deleted" else node.get(F_NEW if kind == "created" else F_FINAL, {})
        out.append((kind, lt, node[F_LEDGER_INDEX], fields))
    return u(o[F_TX_INDEX]), out


class AuthState:
    """Account/SignerList state as of just before a transaction: the parent ledger's objects,
    overlaid with the changes of the transactions applied earlier in the same ledger."""

    def __init__(self, parent):
        # parent: {keylet bytes: blob bytes or None (absent at the parent ledger)}
        self.parent = parent
        blob = parent.get(AMENDMENTS_KEYLET)
        self.require_canonical = blob is not None and REQUIRE_FULLY_CANONICAL_SIG in amendments(blob)
        self.overlay = {}
        self.overlaid = set()

    def apply_meta(self, changes):
        for kind, lt, index, fields in changes:
            if kind == "deleted":
                self.overlay[index] = None
            elif kind == "created":
                self.overlay[index] = state_from_fields(lt, fields)
            else:
                # FinalFields carry the whole final object (sMD_Default fields), Account included
                if lt == LT_ACCOUNT_ROOT and F_ACCOUNT not in fields:
                    raise CodecError("AccountRoot FinalFields without Account")
                self.overlay[index] = state_from_fields(lt, fields)
            self.overlaid.add(index)

    def _parent(self, index, lt):
        if index not in self.parent:
            raise KeyError(index.hex().upper())
        blob = self.parent[index]
        if blob is None:
            return None
        return decode_account_root(blob) if lt == LT_ACCOUNT_ROOT else decode_signer_list(blob)

    def get(self, index, lt):
        """-> (state or None, source) ; source = parent|intra_ledger. KeyError if not recorded."""
        if index in self.overlay:
            return self.overlay[index], "intra_ledger"
        return self._parent(index, lt), "parent"

    def account(self, aid):
        st, src = self.get(account_keylet(aid), LT_ACCOUNT_ROOT)
        if st is not None and st["account"] != aid:
            raise CodecError("AccountRoot at keylet belongs to another account")
        return st, src

    def signer_list(self, aid):
        return self.get(signer_list_keylet(aid), LT_SIGNER_LIST)


def auth_account(tx):
    """Account whose keys must authorize the tx: sfDelegate if present, else sfAccount
    (Transactor::checkSign)."""
    return tx["delegate"] if tx["delegate"] is not None else tx["account"]


def needed_keylets(tx):
    """Keylets the authorization check of decoded tx reads."""
    ks = [account_keylet(auth_account(tx))]
    if tx["signers"] is not None:
        ks.append(signer_list_keylet(auth_account(tx)))
        ks += [account_keylet(s["account"]) for s in tx["signers"]]
    return ks


def amendments(blob):
    """Enabled amendment ids (set of 32-byte ids) from a binary Amendments ledger object."""
    v = decode_object(blob).get(F_AMENDMENTS, b"")
    if len(v) % 32:
        raise CodecError("Amendments vector length")
    return {v[i : i + 32] for i in range(0, len(v), 32)}


def canonical_required(tx, state):
    """postfiatd requires low-S when RequireFullyCanonicalSig is enabled, else only if the tx sets
    tfFullyCanonicalSig (STTx checkSingleSign/checkMultiSign + Transactor::checkSign)."""
    if tx["flags"] & TF_FULLY_CANONICAL_SIG:
        return True
    return state is not None and state.require_canonical


def verify_tx(blob, reported_hash, state):
    """-> dict with class/key_type/auth and reasons (empty list = pass). `state` is an AuthState
    (or None to skip authorization). Reasons:
      parse_error, hash_mismatch, bad_signature, missing_signature, unknown_key_type,
      noncanonical_sig (high-S secp256k1 signature while RequireFullyCanonicalSig is enabled at
      the parent ledger or tfFullyCanonicalSig is set), account_missing,
      master_disabled, key_not_authorized, signers_not_sorted, signer_is_account,
      no_signer_list, signer_not_in_list, signer_key_not_authorized, signer_master_disabled,
      quorum_not_met."""
    res = {
        "class": "",
        "key_type": "",
        "auth": "",
        "auth_state": "",
        "low_s": "",
        "signers": 0,
        "weight": "",
        "quorum": "",
        "reasons": [],
    }
    R = res["reasons"]
    try:
        tx = decode_tx(blob)
    except (CodecError, KeyError, IndexError) as e:
        res["class"] = "unparsed"
        R.append("parse_error")
        res["detail"] = str(e)
        return res
    res["tx_type"] = tx["type_name"]
    res["account"] = encode_address(tx["account"])
    res["delegate"] = encode_address(tx["delegate"]) if tx["delegate"] is not None else ""
    if reported_hash is not None and tx["id"].hex().upper() != reported_hash.upper():
        R.append("hash_mismatch")
    if tx["type"] in PSEUDO_TX_TYPES:
        res["class"] = "pseudo"
        if tx["key"] or tx["sig"] or tx["signers"] is not None:
            R.append("pseudo_signed")
        return res
    if tx["signers"] is None and not tx["key"] and tx["flags"] & TF_INNER_BATCH_TXN:
        res["class"] = "batch_inner"
        return res
    if tx["signers"] is not None:
        res["class"] = "multi"
        _verify_multi(tx, state, res)
    else:
        res["class"] = "single"
        _verify_single(tx, state, res)
    return res


def _verify_single(tx, state, res):
    R = res["reasons"]
    kt = key_type(tx["key"])
    res["key_type"] = kt
    if kt == "unknown":
        R.append("unknown_key_type")
        return
    if not tx["sig"]:
        R.append("missing_signature")
    else:
        ok, low = check_sig(tx["key"], PREFIX_SIGN + tx["body"], tx["sig"])
        res["low_s"] = "" if low is None else ("yes" if low else "no")
        if not ok:
            R.append("bad_signature")
        if low is False and canonical_required(tx, state):
            R.append("noncanonical_sig")
    if state is None:
        return
    aid = auth_account(tx)
    acct, src = state.account(aid)
    res["auth_state"] = src
    if acct is None:
        R.append("account_missing")
        return
    # rule order of checkSingleSign with fixMasterKeyAsRegularKey
    signer = account_id(tx["key"])
    if acct["regular_key"] is not None and signer == acct["regular_key"]:
        res["auth"] = "regular"
    elif signer == aid:
        res["auth"] = "master"
        if acct["flags"] & LSF_DISABLE_MASTER:
            R.append("master_disabled")
    else:
        res["auth"] = "none"
        R.append("key_not_authorized")


def _verify_multi(tx, state, res):
    R = res["reasons"]
    signers = tx["signers"]
    res["signers"] = len(signers)
    res["key_type"] = "+".join(sorted({key_type(s["key"]) for s in signers})) or "none"
    if tx["key"]:
        R.append("multi_with_signing_key")
    if not signers:
        R.append("missing_signature")
    ids = [s["account"] for s in signers]
    if ids != sorted(set(ids)):
        R.append("signers_not_sorted")
    if auth_account(tx) in ids:
        R.append("signer_is_account")
    lows = []
    for s in signers:
        if key_type(s["key"]) == "unknown":
            R.append("unknown_key_type")
            continue
        ok, low = check_sig(s["key"], PREFIX_MULTISIGN + tx["body"] + s["account"], s["sig"])
        if low is not None:
            lows.append(low)
        if not ok and "bad_signature" not in R:
            R.append("bad_signature")
        if low is False and canonical_required(tx, state) and "noncanonical_sig" not in R:
            R.append("noncanonical_sig")
    res["low_s"] = "" if not lows else ("yes" if all(lows) else "no")
    if state is None:
        return
    acct, src = state.account(auth_account(tx))
    sl, src2 = state.signer_list(auth_account(tx))
    srcs = {src, src2}
    if acct is None:
        R.append("account_missing")
    if sl is None:
        R.append("no_signer_list")
        res["auth_state"] = "+".join(sorted(srcs))
        return
    weight = 0
    res["auth"] = "signer_list"
    for s in signers:
        if s["account"] not in sl["entries"]:
            if "signer_not_in_list" not in R:
                R.append("signer_not_in_list")
            continue
        sacct, ssrc = state.account(s["account"])
        srcs.add(ssrc)
        sid = account_id(s["key"])
        if sid == s["account"]:
            if sacct is not None and sacct["flags"] & LSF_DISABLE_MASTER:
                if "signer_master_disabled" not in R:
                    R.append("signer_master_disabled")
                continue
        elif sacct is None or sacct["regular_key"] != sid:
            if "signer_key_not_authorized" not in R:
                R.append("signer_key_not_authorized")
            continue
        weight += sl["entries"][s["account"]]
    res["weight"] = weight
    res["quorum"] = sl["quorum"]
    res["auth_state"] = "+".join(sorted(srcs))
    if weight < sl["quorum"]:
        R.append("quorum_not_met")
