import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "txsig"))
import controls as C  # noqa: E402
import lib_txsig as L  # noqa: E402
import verify_txsig as V  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "txsig")


def records(name):
    with gzip.open(os.path.join(FIX, name), "rt") as fh:
        return [json.loads(x) for x in fh]


def manifest():
    with open(os.path.join(FIX, "manifest.json")) as fh:
        return json.load(fh)


def all_rows(recs):
    rows = []
    for rec in recs:
        rows += V.verify_ledger(rec)[0]
    return rows


# ---------------------------------------------------------------- primitives


@pytest.mark.parametrize(
    "msg,digest",
    [
        (b"", "9c1185a5c5e9fc54612808977ee8f548b2258d31"),
        (b"abc", "8eb208f7e05d987a9b044a8e98c6b087f15a0bfc"),
        (b"message digest", "5d0689ef49d2fae572b881b123a85ffa21595f36"),
        (b"a" * 1_000_000, "52783243c1697bdbe16d37f97f68f08325dc1528"),
    ],
)
def test_ripemd160_published_vectors(msg, digest):
    assert L.ripemd160(msg).hex() == digest


def test_genesis_account_id_from_public_key():
    # the standalone genesis key ("masterpassphrase") and its well-known address
    pub = bytes.fromhex("0330E7FC9D56BB25D6893BA3F317AE5BCF33B3291BD63DB32654A313222F7FD020")
    assert L.encode_address(L.account_id(pub)) == "rHb9CJAWyB4rj91VRWn96DkukG4bwdtyTh"
    assert L.decode_address("rHb9CJAWyB4rj91VRWn96DkukG4bwdtyTh") == L.account_id(pub)


def test_every_fixture_wallet_address_matches_its_key():
    for role, w in manifest()["wallets"].items():
        assert L.encode_address(L.account_id(bytes.fromhex(w["public_key"]))) == w["address"], role


def test_prefixes_and_amendment_ids_are_the_postfiatd_values():
    assert L.PREFIX_TXID.hex() == "54584e00"
    assert L.PREFIX_SIGN.hex() == "53545800"
    assert L.PREFIX_MULTISIGN.hex() == "534d5400"
    assert L.AMENDMENTS_KEYLET == L.sha512half(b"\x00\x66")
    assert L.REQUIRE_FULLY_CANONICAL_SIG.hex().upper().startswith("00C1FC4A53E60AB0")


def test_vl_prefix_round_trip():
    for n in (0, 1, 192, 193, 12480, 12481, 918744):
        p = L.vl_prefix(n)
        assert L._vl_len(p + b"\x00" * n, 0) == (n, len(p))


# ---------------------------------------------------------------- codec


def test_testnet_blobs_parse_and_ids_match_reported_hashes():
    for rec in records("testnet_sample.jsonl.gz"):
        ids = {L.tx_id(bytes.fromhex(t["blob"])).hex().upper() for t in rec["txs"]}
        assert ids == set(rec["reported_hashes"])


def test_signing_body_drops_only_not_signing_fields():
    rec = records("standalone.jsonl.gz")
    for r in rec:
        for t in r["txs"]:
            blob = bytes.fromhex(t["blob"])
            kept = {(a, b) for a, b, *_ in L.parse_object(L.signing_body(blob))}
            full = {(a, b) for a, b, *_ in L.parse_object(blob)}
            assert full - kept <= L.NOT_SIGNING
            assert kept == full - L.NOT_SIGNING


@pytest.mark.parametrize(
    "hexdata,why",
    [
        ("12", "truncated UInt16"),
        ("120000220000000012" + "0000", "TransactionType after Flags: not canonical order"),
        ("0D00", "type escape byte below 16"),
        ("C1", "type 12 is not a serialized type"),
        ("7300", "VL length 0 ok, then nothing: valid"),
    ],
)
def test_codec_strictness(hexdata, why):
    data = bytes.fromhex(hexdata)
    if why.endswith("valid"):
        assert L.parse_object(data)[0][:2] == (7, 3)
    else:
        with pytest.raises(L.CodecError):
            L.parse_object(data)


def test_meta_parses_for_every_recorded_tx():
    for name in ("standalone.jsonl.gz", "testnet_sample.jsonl.gz"):
        for rec in records(name):
            idx = sorted(L.meta_changes(bytes.fromhex(t["meta"]))[0] for t in rec["txs"])
            assert idx == list(range(len(rec["txs"])))


# ---------------------------------------------------------------- verification


def test_testnet_sample_passes():
    rows = all_rows(records("testnet_sample.jsonl.gz"))
    assert rows and all(r["result"] == "pass" for r in rows)
    assert {r["key_type"] for r in rows} == {"ed25519"}
    assert {r["auth"] for r in rows} == {"master"}


def test_standalone_fixtures_pass_with_expected_classification():
    rows = {r["hash"]: r for r in all_rows(records("standalone.jsonl.gz"))}
    assert all(r["result"] == "pass" for r in rows.values())
    exp = manifest()["expect"]
    assert len(exp) == 9
    for h, e in exp.items():
        r = rows[h]
        assert (r["class"], r["key_type"], r["auth"], r["auth_state"]) == (
            e["cls"],
            e["key_type"],
            e["auth"],
            e["auth_state"],
        ), e["note"]
        if e["cls"] == "multi":
            assert (r["weight"], r["quorum"]) == (e["weight"], e["quorum"]), e["note"]


def test_standalone_covers_each_key_type_and_path():
    rows = all_rows(records("standalone.jsonl.gz"))
    single = {(r["key_type"], r["auth"]) for r in rows if r["class"] == "single"}
    assert {("ed25519", "master"), ("secp256k1", "master")} <= single
    assert {("ed25519", "regular"), ("secp256k1", "regular")} <= single
    multi = [r for r in rows if r["class"] == "multi"]
    assert {r["key_type"] for r in multi} >= {"ed25519", "ed25519+secp256k1"}
    assert {r["auth_state"] for r in rows} == {"parent", "intra_ledger", "intra_ledger+parent"}
    assert all(r["low_s"] == "yes" for r in rows if "secp256k1" in r["key_type"])


def test_amendment_rule_read_from_recorded_state():
    rec = records("standalone.jsonl.gz")[0]
    st = L.AuthState(
        {bytes.fromhex(k): (bytes.fromhex(v) if v else None) for k, v in rec["parent_state"].items()}
    )
    assert st.require_canonical is True
    assert L.AuthState({}).require_canonical is False


def test_missing_state_is_reported_not_guessed():
    rec = records("testnet_sample.jsonl.gz")[0]
    rec["parent_state"] = {}
    rows, _ = V.verify_ledger(rec)
    assert rows[0]["reasons"] == "state_not_recorded"


def test_reported_hash_set_mismatch_is_a_ledger_failure():
    rec = records("testnet_sample.jsonl.gz")[0]
    rec["reported_hashes"] = ["00" * 32]
    rows, led = V.verify_ledger(rec)
    assert led["set_match"] == "no"
    assert rows[0]["reasons"].startswith("hash_mismatch")


# ---------------------------------------------------------------- negative controls


def test_unsubmitted_controls_fail_with_exact_reasons():
    with open(os.path.join(FIX, "unsubmitted.jsonl")) as fh:
        recs = [json.loads(x) for x in fh]
    assert len(recs) == 7
    for rec in recs:
        (row,), _ = V.verify_ledger(rec)
        assert set(row["reasons"].split(";")) == set(rec["expect_reasons"]), rec["control"]


def test_mechanical_controls_all_match():
    results = C.controls_for("standalone", records("standalone.jsonl.gz"))
    results += C.controls_for("testnet", records("testnet_sample.jsonl.gz"))
    names = {n.split(":", 1)[1] for n, *_ in results}
    for want in (
        "ed25519:signature_altered",
        "secp256k1:signature_altered",
        "ed25519:body_altered_fee",
        "ed25519:key_altered",
        "ed25519:account_altered",
        "secp256k1:high_s_same_signature",
        "multi:signer_signature_altered",
        "multi:signer_weight_lowered",
        "multi:quorum_raised",
        "ed25519:state_master_disabled",
        "secp256k1:state_master_disabled",
    ):
        assert want in names, want
    for name, exp, got in results:
        assert exp == got, name


def test_controls_cli_passes_on_fixtures(capsys):
    rc = C.main(
        [
            "--standalone",
            os.path.join(FIX, "standalone.jsonl.gz"),
            "--unsubmitted",
            os.path.join(FIX, "unsubmitted.jsonl"),
            "--window",
            os.path.join(FIX, "testnet_sample.jsonl.gz"),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert out.strip().splitlines()[-1].endswith("fails=0")


def test_verify_cli_offline_round_trip(tmp_path, capsys):
    rc = V.main(["--offline", os.path.join(FIX, "standalone.jsonl.gz"), "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "fails=0" in out.splitlines()[-1]
    s = json.loads((tmp_path / "summary.json").read_text())
    assert s["txs"] == 27 and s["consecutive"] is True
    assert s["by_class"] == {"multi": 3, "single": 24}
