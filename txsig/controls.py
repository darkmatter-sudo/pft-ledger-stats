#!/usr/bin/env python3
"""txsig negative controls: mutate real recorded transactions / ledger state and require the exact
failure reasons; also replay the postfiatd-signed unauthorized transactions of the standalone
fixtures. Offline only (records written by verify_txsig.py / make_fixtures.py).

  python3 txsig/controls.py --standalone tests/fixtures/txsig/standalone.jsonl.gz \\
      --unsubmitted tests/fixtures/txsig/unsubmitted.jsonl [--window txsig/data/window-N/record.jsonl.gz]

Each control prints `CONTROL <name> expected=<reasons> got=<reasons> ok|MISMATCH`; the clean
records must pass first (`CLEAN ... fails=0`). Ends with `CONTROLS n=N ok=N fails=F` (exit 1 if F>0).
"""

import argparse
import copy
import gzip
import json
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import lib_txsig as L  # noqa: E402
import verify_txsig as V  # noqa: E402

N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def load(path):
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt") as fh:
        return [json.loads(x) for x in fh]


def field(blob, fid):
    """(start, end, value_start) of top-level field fid."""
    for t, f, s, e, v in L.parse_object(blob):
        if (t, f) == fid:
            return s, e, v
    raise KeyError(fid)


def set_vl(blob, fid, value):
    """Replace a top-level VL field's content (re-encodes the length prefix)."""
    s, e, v = field(blob, fid)
    old_len = e - v
    head = blob[s : v - len(L.vl_prefix(old_len))]
    return blob[:s] + head + L.vl_prefix(len(value)) + value + blob[e:]


def set_fixed(blob, fid, value):
    s, e, v = field(blob, fid)
    assert len(value) == e - v
    return blob[:v] + value + blob[e:]


def flip(b, i):
    return b[:i] + bytes([b[i] ^ 0x01]) + b[i + 1 :]


def der(r, s):
    def enc(x):
        b = x.to_bytes((x.bit_length() + 7) // 8, "big")
        if b[0] & 0x80:
            b = b"\x00" + b
        return b"\x02" + bytes([len(b)]) + b

    body = enc(r) + enc(s)
    return b"\x30" + bytes([len(body)]) + body


def first_tx(recs, pred, sole=False):
    """First tx matching pred; sole=True also requires it to be its account's only tx in that
    ledger, so a parent-state mutation is what the check reads (not an intra-ledger overlay)."""
    for ri, rec in enumerate(recs):
        decoded = [L.decode_tx(bytes.fromhex(t["blob"])) for t in rec["txs"]]
        for ti, d in enumerate(decoded):
            if pred(d) and (not sole or sum(o["account"] == d["account"] for o in decoded) == 1):
                return ri, ti, d
    raise LookupError("no transaction matches the control's precondition")


def run(recs):
    reasons = {}
    for rec in recs:
        rows, led = V.verify_ledger(rec)
        for r in rows:
            reasons[r["hash"]] = set(filter(None, r["reasons"].split(";")))
    return reasons


def tx_control(recs, ri, ti, new_blob):
    """Swap one tx blob in a copy of the records; -> reasons of the mutated tx."""
    recs = copy.deepcopy(recs)
    recs[ri]["txs"][ti]["blob"] = new_blob.hex().upper()
    rows, _ = V.verify_ledger(recs[ri])
    h = L.tx_id(new_blob).hex().upper()
    return set(filter(None, next(r for r in rows if r["hash"] == h)["reasons"].split(";")))


def state_control(recs, ri, ti, keylet, mutate):
    recs = copy.deepcopy(recs)
    st = recs[ri]["parent_state"]
    st[keylet.hex().upper()] = mutate(bytes.fromhex(st[keylet.hex().upper()])).hex().upper()
    rows, _ = V.verify_ledger(recs[ri])
    h = L.tx_id(bytes.fromhex(recs[ri]["txs"][ti]["blob"])).hex().upper()
    return set(filter(None, next(r for r in rows if r["hash"] == h)["reasons"].split(";")))


def controls_for(name, recs):
    """-> [(control name, expected reasons, got reasons)] for one record set."""
    out = []
    single = lambda kt: lambda d: d["signers"] is None and L.key_type(d["key"]) == kt  # noqa: E731
    kts = [kt for kt in ("ed25519", "secp256k1") if any_tx(recs, single(kt))]
    for kt in kts:
        ri, ti, d = first_tx(recs, single(kt))
        blob = bytes.fromhex(recs[ri]["txs"][ti]["blob"])
        sig = d["sig"]
        i = 10 if kt == "ed25519" else 4 + 10  # inside R (Ed25519) / inside r after DER header
        out.append(
            (
                f"{name}:{kt}:signature_altered",
                {"hash_mismatch", "bad_signature"},
                tx_control(recs, ri, ti, set_vl(blob, L.F_TXN_SIGNATURE, flip(sig, i))),
            )
        )
        s, e, v = field(blob, (6, 8))  # Fee
        fee = blob[v:e]
        out.append(
            (
                f"{name}:{kt}:body_altered_fee",
                {"hash_mismatch", "bad_signature"},
                tx_control(
                    recs, ri, ti, set_fixed(blob, (6, 8), (int.from_bytes(fee, "big") + 1).to_bytes(8, "big"))
                ),
            )
        )
        other = other_key(recs, d)
        if other is not None:
            out.append(
                (
                    f"{name}:{kt}:key_altered",
                    {"hash_mismatch", "bad_signature", "key_not_authorized"},
                    tx_control(recs, ri, ti, set_vl(blob, L.F_SIGNING_PUB_KEY, other)),
                )
            )
        acct2 = other_recorded_account(recs[ri], d["account"])
        if acct2 is not None:
            out.append(
                (
                    f"{name}:{kt}:account_altered",
                    {"hash_mismatch", "bad_signature", "key_not_authorized"},
                    tx_control(recs, ri, ti, set_vl(blob, L.F_ACCOUNT, acct2)),
                )
            )
        out.append(
            (
                f"{name}:{kt}:truncated_blob",
                {"hash_mismatch", "parse_error"},
                tx_control(recs, ri, ti, blob[:-5]),
            )
        )
        master = lambda d, kt=kt: single(kt)(d) and L.account_id(d["key"]) == d["account"]  # noqa: E731
        if any_tx(recs, master, sole=True):
            ri2, ti2, d2 = first_tx(recs, master, sole=True)
            out.append(
                (
                    f"{name}:{kt}:state_master_disabled",
                    {"master_disabled"},
                    state_control(recs, ri2, ti2, L.account_keylet(d2["account"]), disable_master),
                )
            )
        if kt == "secp256k1":
            r, s_ = __import__("lib_dunl").der_decode(sig)
            out.append(
                (
                    f"{name}:{kt}:high_s_same_signature",
                    {"hash_mismatch", "noncanonical_sig"},
                    tx_control(recs, ri, ti, set_vl(blob, L.F_TXN_SIGNATURE, der(r, N - s_))),
                )
            )
    if any_tx(recs, lambda d: d["signers"] is not None):
        ri, ti, d = first_tx(recs, lambda d: d["signers"] is not None and len(d["signers"]) == 2)
        blob = bytes.fromhex(recs[ri]["txs"][ti]["blob"])
        sig = d["signers"][0]["sig"]
        assert blob.count(sig) == 1
        out.append(
            (
                f"{name}:multi:signer_signature_altered",
                {"hash_mismatch", "bad_signature"},
                tx_control(recs, ri, ti, blob.replace(sig, flip(sig, 10))),
            )
        )
        sl = L.signer_list_keylet(d["account"])
        heavy = max(d["signers"], key=lambda s: weight_of(recs[ri], sl, s["account"]))["account"]
        out.append(
            (
                f"{name}:multi:signer_weight_lowered",
                {"quorum_not_met"},
                state_control(recs, ri, ti, sl, lambda b: lower_weight(b, heavy)),
            )
        )
        out.append(
            (f"{name}:multi:quorum_raised", {"quorum_not_met"}, state_control(recs, ri, ti, sl, raise_quorum))
        )
    return out


def any_tx(recs, pred, sole=False):
    try:
        first_tx(recs, pred, sole)
        return True
    except LookupError:
        return False


def other_key(recs, d):
    """A real public key of the same type from another account in the records."""
    for rec in recs:
        for t in rec["txs"]:
            o = L.decode_tx(bytes.fromhex(t["blob"]))
            if (
                o["signers"] is None
                and o["key"]
                and L.key_type(o["key"]) == L.key_type(d["key"])
                and L.account_id(o["key"]) != d["account"]
            ):
                return o["key"]
    return None


def other_recorded_account(rec, aid):
    """Another account whose AccountRoot is in this ledger's recorded parent state."""
    for k, v in sorted(rec["parent_state"].items()):
        if v and bytes.fromhex(k) != L.AMENDMENTS_KEYLET:
            try:
                st = L.decode_account_root(bytes.fromhex(v))
            except L.CodecError:
                continue
            if st["account"] != aid:
                return st["account"]
    return None


def disable_master(blob):
    s, e, v = field(blob, L.F_FLAGS)
    return blob[:v] + (L.u(blob[v:e]) | L.LSF_DISABLE_MASTER).to_bytes(4, "big") + blob[e:]


def weight_of(rec, keylet, aid):
    return L.decode_signer_list(bytes.fromhex(rec["parent_state"][keylet.hex().upper()]))["entries"][aid]


def lower_weight(blob, aid):
    """Lower one SignerEntry's weight by 1 by rewriting its SignerWeight in place."""
    o = L.decode_signer_list(blob)
    w = o["entries"][aid]
    pat = b"\x13" + w.to_bytes(2, "big") + b"\x81\x14" + aid  # SignerWeight, then Account(VL 20)
    assert blob.count(pat) == 1
    return blob.replace(pat, b"\x13" + (w - 1).to_bytes(2, "big") + b"\x81\x14" + aid)


def raise_quorum(blob):
    q = L.decode_signer_list(blob)["quorum"]
    return set_fixed(blob, L.F_SIGNER_QUORUM, (q + 10).to_bytes(4, "big"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--standalone", required=True)
    ap.add_argument("--unsubmitted", required=True)
    ap.add_argument("--window", action="append", default=[])
    a = ap.parse_args(argv)
    sets = [("standalone", load(a.standalone))] + [
        (f"window{i + 1}", load(p)) for i, p in enumerate(a.window)
    ]
    fails = n = 0
    for name, recs in sets:
        clean = run(recs)
        bad = sum(1 for r in clean.values() if r)
        print(f"CLEAN {name} ledgers={len(recs)} txs={len(clean)} fails={bad}")
        fails += bad
    results = []
    for name, recs in sets:
        results += controls_for(name, recs)
    for rec in load(a.unsubmitted):
        got = next(iter(run([rec]).values()))
        results.append((f"unsubmitted:{rec['control']}", set(rec["expect_reasons"]), got))
    for cname, exp, got in results:
        n += 1
        ok = exp == got
        fails += not ok
        print(
            f"CONTROL {cname} expected={','.join(sorted(exp))} got={','.join(sorted(got))} "
            f"{'ok' if ok else 'MISMATCH'}"
        )
    print(f"CONTROLS n={n} ok={n - sum(e != g for _, e, g in results)} fails={fails}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
