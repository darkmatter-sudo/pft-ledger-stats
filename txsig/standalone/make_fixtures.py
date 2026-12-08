#!/usr/bin/env python3
"""Build real txsig fixtures on a throwaway standalone postfiatd (txsig/standalone/standalone.sh).

The Post Fiat testnet has no regular keys, no SignerLists and (in recent windows) no secp256k1
signers, so the window alone cannot exercise those paths. This script makes postfiatd itself create
them on a private standalone ledger: it funds throwaway accounts from the standalone genesis
account, sets regular keys and signer lists, and submits single-signed (Ed25519 + secp256k1,
master + regular key) and multi-signed transactions, closing ledgers with `ledger_accept`. Every
signature is produced by postfiatd (`submit` with a secret, `sign_for`, `sign` offline), never by
txsig code. Throwaway seeds stay in this process's memory; nothing secret is printed or written.

Outputs (--out DIR):
  manifest.json        the scenario: role -> address/public key/key type, ledger range, expected
                       class/auth/auth_state per tx hash
  unsubmitted.jsonl    validly-signed transactions that postfiatd's authorization would refuse
                       (signed offline, never submitted), each with its expected reasons and the
                       parent-ledger state txsig needs, in the record format of verify_txsig.py
Then record the closed ledgers with verify_txsig.py --source (see standalone/README in txsig/).
"""

import argparse
import json
import os
import sys
import urllib.request

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, ".."))
import lib_txsig as L  # noqa: E402

GENESIS = "rHb9CJAWyB4rj91VRWn96DkukG4bwdtyTh"
# standalone genesis account: postfiatd derives it from the documented passphrase "masterpassphrase"
GENESIS_SECRET = ("passphrase", "masterpassphrase", "secp256k1")
DROPS = 1_000_000


class Node:
    def __init__(self, url):
        self.url = url

    def __call__(self, method, params=None):
        body = json.dumps({"method": method, "params": [params or {}]}).encode()
        with urllib.request.urlopen(urllib.request.Request(self.url, body), timeout=30) as r:
            res = json.load(r)["result"]
        if res.get("status") != "success":
            raise RuntimeError(f"{method}: {res.get('error')} {res.get('error_message', '')}")
        return res


def cred(secret):
    """(field, value, key_type) -> RPC params; field is "seed" (throwaway wallets) or "passphrase"."""
    kind, value, key_type = secret
    return {kind: value, "key_type": key_type}


class Wallet:
    def __init__(self, node, role, key_type):
        w = node("wallet_propose", {"key_type": key_type})
        self.role, self.key_type = role, key_type
        self.address, self.pub = w["account_id"], w["public_key_hex"]
        self._seed = ("seed", w["master_seed"], key_type)  # memory only

    def public(self):
        return {"address": self.address, "public_key": self.pub, "key_type": self.key_type}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:15005")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    node = Node(a.url)
    seqs = {}
    expect = {}
    submitted = []

    def submit(tx, secret, account, role, note, **exp):
        tx = dict(tx, Account=account, Fee="12")
        seqs.setdefault(account, node("account_info", {"account": account})["account_data"]["Sequence"])
        tx["Sequence"] = seqs[account]
        seqs[account] += 1
        res = node("submit", {"tx_json": tx, **cred(secret)})
        if res["engine_result"] != "tesSUCCESS":
            raise RuntimeError(f"{role} {note}: {res['engine_result']}")
        h = res["tx_json"]["hash"]
        print(f"SUBMIT {role:<12} {note:<40} {h} {res['engine_result']}")
        submitted.append(h)
        if exp:
            expect[h] = dict(exp, role=role, note=note)
        return h

    def multisign(tx, account, signers, role, note, **exp):
        tx = dict(tx, Account=account, Fee=str(12 * (1 + len(signers))), SigningPubKey="")
        seqs.setdefault(account, node("account_info", {"account": account})["account_data"]["Sequence"])
        tx["Sequence"] = seqs[account]
        seqs[account] += 1
        signed = None
        for acct, secret in signers:
            src = signed or tx
            r = node("sign_for", {"account": acct, **cred(secret), "tx_json": src, "offline": True})
            signed = r["tx_json"]
        res = node("submit_multisigned", {"tx_json": signed})
        if res["engine_result"] != "tesSUCCESS":
            raise RuntimeError(f"{role} {note}: {res['engine_result']}")
        h = res["tx_json"]["hash"]
        print(f"SUBMIT {role:<12} {note:<40} {h} {res['engine_result']}")
        submitted.append(h)
        expect[h] = dict(exp, role=role, note=note)
        return h

    def close():
        r = node("ledger_accept")
        print(f"CLOSE  ledger {r['ledger_current_index'] - 1}")
        return r["ledger_current_index"] - 1

    W = {}
    for role, kt in [
        ("ed_master", "ed25519"),
        ("secp_master", "secp256k1"),
        ("reg_acct", "ed25519"),
        ("reg_key", "secp256k1"),
        ("ms_acct", "ed25519"),
        ("signer_ed", "ed25519"),
        ("signer_secp", "secp256k1"),
        ("signer_phantom", "ed25519"),
        ("signer_reg", "secp256k1"),
        ("signer_reg_key", "ed25519"),
        ("signer_reg_key2", "ed25519"),
        ("same_led", "secp256k1"),
        ("same_led_key", "ed25519"),
        ("nomaster", "ed25519"),
        ("nomaster_key", "secp256k1"),
        ("same_led_ms", "secp256k1"),
        ("outsider", "ed25519"),
    ]:
        W[role] = Wallet(node, role, kt)
    first = node("ledger_current")["ledger_current_index"]

    def pay(dest, xrp=1):
        return {"TransactionType": "Payment", "Destination": dest, "Amount": str(xrp * DROPS)}

    # ledger 1: fund every account that must exist (signer_phantom, the key-only wallets and the
    # outsider's signing use stay unfunded except outsider, which is a real but unlisted account)
    for role in (
        "ed_master",
        "secp_master",
        "reg_acct",
        "ms_acct",
        "signer_ed",
        "signer_secp",
        "signer_reg",
        "same_led",
        "nomaster",
        "same_led_ms",
        "outsider",
    ):
        submit(pay(W[role].address, 1000), GENESIS_SECRET, GENESIS, "genesis", f"fund {role}")
    close()
    # ledger 2: regular keys, signer list, disable master
    s = lambda r: W[r]._seed  # noqa: E731
    submit(
        {"TransactionType": "SetRegularKey", "RegularKey": W["reg_key"].address},
        s("reg_acct"),
        W["reg_acct"].address,
        "reg_acct",
        "SetRegularKey -> reg_key",
    )
    submit(
        {"TransactionType": "SetRegularKey", "RegularKey": W["signer_reg_key"].address},
        s("signer_reg"),
        W["signer_reg"].address,
        "signer_reg",
        "SetRegularKey -> signer_reg_key",
    )
    submit(
        {"TransactionType": "SetRegularKey", "RegularKey": W["nomaster_key"].address},
        s("nomaster"),
        W["nomaster"].address,
        "nomaster",
        "SetRegularKey -> nomaster_key",
    )
    entries = [("signer_ed", 1), ("signer_secp", 2), ("signer_phantom", 1), ("signer_reg", 1)]
    submit(
        {
            "TransactionType": "SignerListSet",
            "SignerQuorum": 3,
            "SignerEntries": [
                {"SignerEntry": {"Account": W[r].address, "SignerWeight": w}} for r, w in entries
            ],
        },
        s("ms_acct"),
        W["ms_acct"].address,
        "ms_acct",
        "SignerListSet quorum 3 (1,2,1,1)",
    )
    close()
    submit(
        {"TransactionType": "AccountSet", "SetFlag": 4},
        s("nomaster"),
        W["nomaster"].address,
        "nomaster",
        "AccountSet asfDisableMaster (master key)",
        cls="single",
        key_type="ed25519",
        auth="master",
        auth_state="parent",
    )
    # ledger 3: the signatures under test
    submit(
        pay(GENESIS),
        s("ed_master"),
        W["ed_master"].address,
        "ed_master",
        "Payment, Ed25519 master",
        cls="single",
        key_type="ed25519",
        auth="master",
        auth_state="parent",
    )
    submit(
        pay(GENESIS),
        s("secp_master"),
        W["secp_master"].address,
        "secp_master",
        "Payment, secp256k1 master",
        cls="single",
        key_type="secp256k1",
        auth="master",
        auth_state="parent",
    )
    submit(
        pay(GENESIS),
        s("reg_key"),
        W["reg_acct"].address,
        "reg_acct",
        "Payment, secp256k1 regular key",
        cls="single",
        key_type="secp256k1",
        auth="regular",
        auth_state="parent",
    )
    multisign(
        pay(GENESIS),
        W["ms_acct"].address,
        [(W["signer_ed"].address, s("signer_ed")), (W["signer_secp"].address, s("signer_secp"))],
        "ms_acct",
        "Payment, multisign ed+secp weight 3/3",
        cls="multi",
        key_type="ed25519+secp256k1",
        auth="signer_list",
        auth_state="parent",
        weight=3,
        quorum=3,
    )
    submit(
        {"TransactionType": "SetRegularKey", "RegularKey": W["same_led_key"].address},
        s("same_led"),
        W["same_led"].address,
        "same_led",
        "SetRegularKey -> same_led_key (same ledger)",
    )
    submit(
        pay(GENESIS),
        s("same_led_key"),
        W["same_led"].address,
        "same_led",
        "Payment, regular key set earlier in ledger",
        cls="single",
        key_type="ed25519",
        auth="regular",
        auth_state="intra_ledger",
    )
    submit(
        {
            "TransactionType": "SignerListSet",
            "SignerQuorum": 1,
            "SignerEntries": [{"SignerEntry": {"Account": W["signer_ed"].address, "SignerWeight": 1}}],
        },
        s("same_led_ms"),
        W["same_led_ms"].address,
        "same_led_ms",
        "SignerListSet quorum 1 (same ledger)",
    )
    multisign(
        pay(GENESIS),
        W["same_led_ms"].address,
        [(W["signer_ed"].address, s("signer_ed"))],
        "same_led_ms",
        "Payment, multisign, list set earlier in ledger",
        cls="multi",
        key_type="ed25519",
        auth="signer_list",
        auth_state="intra_ledger+parent",
        weight=1,
        quorum=1,
    )
    close()
    # ledger 4: master disabled -> regular key; multisign with phantom + regular-key signer
    submit(
        pay(GENESIS),
        s("nomaster_key"),
        W["nomaster"].address,
        "nomaster",
        "Payment, regular key, master disabled",
        cls="single",
        key_type="secp256k1",
        auth="regular",
        auth_state="parent",
    )
    multisign(
        {"TransactionType": "AccountSet"},
        W["ms_acct"].address,
        [
            (W["signer_secp"].address, s("signer_secp")),
            (W["signer_phantom"].address, s("signer_phantom")),
            (W["signer_reg"].address, s("signer_reg_key")),
        ],
        "ms_acct",
        "AccountSet, multisign secp+phantom+regular",
        cls="multi",
        key_type="ed25519+secp256k1",
        auth="signer_list",
        auth_state="parent",
        weight=4,
        quorum=3,
    )
    # validly-signed but unauthorized: signed by postfiatd offline, never submitted
    unsub = []

    def offline(role, tx, secret, account, reasons, note, multi=None):
        tx = dict(
            tx,
            Account=account,
            Fee="36",
            Sequence=seqs.get(account)
            or node("account_info", {"account": account})["account_data"]["Sequence"],
        )
        if multi:
            tx["SigningPubKey"] = ""
            r = None
            for acct, sec in multi:
                r = node(
                    "sign_for",
                    {"account": acct, **cred(sec), "tx_json": r["tx_json"] if r else tx, "offline": True},
                )
            blob = r["tx_blob"]
        else:
            blob = node("sign", {"tx_json": tx, **cred(secret), "offline": True})["tx_blob"]
        dec = L.decode_tx(bytes.fromhex(blob))
        h = dec["id"].hex().upper()
        rec = {
            "ledger_hash": "",
            "reported_hashes": [h],
            "txs": [{"blob": blob, "meta": None}],
            "keylets": [k.hex().upper() for k in L.needed_keylets(dec) + [L.AMENDMENTS_KEYLET]],
            "control": note,
            "expect_reasons": sorted(reasons),
        }
        unsub.append(rec)
        print(f"OFFLINE {role:<12} {note:<40} {h} expect={','.join(sorted(reasons))}")

    close()
    # pre-signed while signer_reg_key is signer_reg's regular key; rotated in a ledger of its own
    # (in one ledger with a tx signed by the old key, canonical order may apply the rotation first)
    offline(
        "ms_acct",
        pay(GENESIS),
        None,
        W["ms_acct"].address,
        ["quorum_not_met", "signer_key_not_authorized"],
        "listed signer, rotated-out regular key",
        multi=sorted(
            [(W["signer_reg"].address, s("signer_reg_key")), (W["signer_secp"].address, s("signer_secp"))]
        ),
    )
    submit(
        {"TransactionType": "SetRegularKey", "RegularKey": W["signer_reg_key2"].address},
        s("signer_reg"),
        W["signer_reg"].address,
        "signer_reg",
        "SetRegularKey -> signer_reg_key2",
    )
    last = close()
    for h in submitted:  # tesSUCCESS at submit is provisional: every tx must be in a closed ledger
        t = node("tx", {"transaction": h})
        if t["meta"]["TransactionResult"] != "tesSUCCESS" or not first <= t["ledger_index"] <= last:
            raise RuntimeError(f"{h}: {t['meta']['TransactionResult']} in ledger {t.get('ledger_index')}")
    print(f"APPLIED all {len(submitted)} submitted txs tesSUCCESS in ledgers {first}-{last}")

    offline(
        "ed_master",
        pay(GENESIS),
        s("secp_master"),
        W["ed_master"].address,
        ["key_not_authorized"],
        "signed by another account's master key",
    )
    offline(
        "nomaster",
        pay(GENESIS),
        s("nomaster"),
        W["nomaster"].address,
        ["master_disabled"],
        "signed by a disabled master key",
    )
    offline(
        "reg_acct",
        pay(GENESIS),
        s("ed_master"),
        W["reg_acct"].address,
        ["key_not_authorized"],
        "neither master nor regular key",
    )
    offline(
        "ms_acct",
        pay(GENESIS),
        None,
        W["ms_acct"].address,
        ["quorum_not_met"],
        "multisign weight 2 < quorum 3",
        multi=[(W["signer_secp"].address, s("signer_secp"))],
    )
    offline(
        "ms_acct",
        pay(GENESIS),
        None,
        W["ms_acct"].address,
        ["quorum_not_met", "signer_not_in_list"],
        "multisign with an unlisted signer",
        multi=sorted([(W["signer_secp"].address, s("signer_secp")), (W["outsider"].address, s("outsider"))]),
    )
    offline(
        "ed_master",
        pay(GENESIS),
        None,
        W["ed_master"].address,
        ["no_signer_list"],
        "multisign on an account without a SignerList",
        multi=[(W["signer_ed"].address, s("signer_ed"))],
    )

    parent = node("ledger", {"ledger_index": last})["ledger"]
    for rec in unsub:
        rec["ledger_index"], rec["parent_hash"] = last + 1, parent["ledger_hash"]
        rec["parent_state"] = {
            k: _entry(node, bytes.fromhex(k), parent["ledger_hash"]) for k in rec.pop("keylets")
        }
    with open(os.path.join(a.out, "unsubmitted.jsonl"), "w") as fh:
        for rec in unsub:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    manifest = {
        "first_ledger": first,
        "last_ledger": last,
        "genesis": GENESIS,
        "build": node("server_info")["info"]["build_version"],
        "wallets": {r: w.public() for r, w in W.items()},
        "signer_list": {
            "account": W["ms_acct"].address,
            "quorum": 3,
            "entries": {W[r].address: wt for r, wt in entries},
        },
        "expect": expect,
    }
    with open(os.path.join(a.out, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1, sort_keys=True)
    print(f"FIXTURES ledgers={first}-{last} submitted={len(expect)} unsubmitted={len(unsub)}")


def _entry(node, k, ledger_hash):
    """Binary ledger object at keylet k of the pinned ledger, None if absent."""
    try:
        return node("ledger_entry", {"index": k.hex().upper(), "ledger_hash": ledger_hash, "binary": True})[
            "node_binary"
        ]
    except RuntimeError as e:
        if "entryNotFound" in str(e):
            return None
        raise


if __name__ == "__main__":
    main()
