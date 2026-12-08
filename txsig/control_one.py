#!/usr/bin/env python3
"""Run ONE txsig negative control in detail, using the controls.py / lib_txsig.py of a given
txsig directory (e.g. a fresh clone at a pinned commit). Offline only.

  python3 txsig/control_one.py --txsig-dir <clone>/txsig \\
      --standalone <clone>/tests/fixtures/txsig/standalone.jsonl.gz [--name signer_weight_lowered]

Prints the fixture ledger and transaction hash, the parent SignerList before/after the
mutation, the clean (unmutated) reason set, the mutated reason set computed here, and the
same control's result as computed by controls.controls_for() (the code path behind the
CONTROL lines in the logs). Ends with `RESULT ... ok` (exit 0) or `RESULT ... FAIL` (exit 1).
"""

import argparse
import os
import sys

GENERIC = {"parse_error", "bad_signature", "hash_mismatch", "key_not_authorized"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--txsig-dir", required=True)
    ap.add_argument("--standalone", required=True)
    ap.add_argument("--name", default="signer_weight_lowered")
    a = ap.parse_args(argv)
    if a.name != "signer_weight_lowered":
        print(f"unsupported control {a.name}")
        return 2
    sys.path.insert(0, os.path.abspath(a.txsig_dir))
    import controls as C  # noqa: E402
    import lib_txsig as L  # noqa: E402

    print(f"controls.py = {os.path.relpath(C.__file__, os.path.dirname(os.path.abspath(a.txsig_dir)))}")
    recs = C.load(a.standalone)
    ri, ti, d = C.first_tx(recs, lambda d: d["signers"] is not None and len(d["signers"]) == 2)
    rec = recs[ri]
    blob = bytes.fromhex(rec["txs"][ti]["blob"])
    h = L.tx_id(blob).hex().upper()
    print(f"fixture ledger_index={rec['ledger_index']} ledger_hash={rec['ledger_hash']}")
    print(f"fixture tx_hash={h}")
    print(f"tx account={L.encode_address(d['account'])} signers={len(d['signers'])}")
    for s in d["signers"]:
        print(f"  signer account={L.encode_address(s['account'])} key={s['key'].hex().upper()}")
    sl = L.signer_list_keylet(d["account"])
    before = L.decode_signer_list(bytes.fromhex(rec["parent_state"][sl.hex().upper()]))
    signed_w = sum(before["entries"][s["account"]] for s in d["signers"])
    print(f"parent SignerList keylet={sl.hex().upper()} quorum={before['quorum']}")
    for aid, w in sorted(before["entries"].items()):
        print(f"  entry account={L.encode_address(aid)} weight={w}")
    print(f"before: signed weight={signed_w} quorum={before['quorum']}")

    heavy = max(d["signers"], key=lambda s: C.weight_of(rec, sl, s["account"]))["account"]
    mutated = C.lower_weight(bytes.fromhex(rec["parent_state"][sl.hex().upper()]), heavy)
    after = L.decode_signer_list(mutated)
    signed_w2 = sum(after["entries"][s["account"]] for s in d["signers"])
    print(f"mutation: lower weight of {L.encode_address(heavy)} by 1 in the parent SignerList")
    for aid, w in sorted(after["entries"].items()):
        print(f"  entry account={L.encode_address(aid)} weight={w}")
    print(f"after: signed weight={signed_w2} quorum={after['quorum']}")

    clean = C.run([rec]).get(h, set())
    print(f"clean reasons for {h}: {{{','.join(sorted(clean))}}}")
    got = C.state_control(recs, ri, ti, sl, lambda b: C.lower_weight(b, heavy))
    print(f"mutated reasons for {h}: {{{','.join(sorted(got))}}}")
    via = [(n, e, g) for n, e, g in C.controls_for("standalone", recs) if n.endswith(":" + a.name)]
    for n, e, g in via:
        ok = "ok" if e == g else "MISMATCH"
        print(f"CONTROL {n} expected={','.join(sorted(e))} got={','.join(sorted(g))} {ok}")

    checks = [
        ("clean tx has no reasons", clean == set()),
        ("mutated reasons == {quorum_not_met}", got == {"quorum_not_met"}),
        ("no generic parse/signature/hash/key reason", not (got & GENERIC)),
        ("signed weight below quorum after mutation", signed_w2 < after["quorum"] <= signed_w),
        ("controls_for() agrees", len(via) == 1 and via[0][2] == got and via[0][1] == {"quorum_not_met"}),
    ]
    for msg, ok in checks:
        print(f"CHECK {'ok' if ok else 'FAIL'} {msg}")
    fails = sum(not ok for _, ok in checks)
    print(
        f"RESULT control={a.name} tx_hash={h} reasons={{{','.join(sorted(got))}}} fails={fails} "
        f"{'ok' if fails == 0 else 'FAIL'}"
    )
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
