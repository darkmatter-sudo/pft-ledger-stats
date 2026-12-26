"""supplytrend/: known-answer metrics, inventory dedupe/conflict rules and tamper negative controls.

Synthetic snapshots live in a throwaway git repo (the tools read git blobs at a pin); the binary case
copies the real committed statehash-format snapshot tests/fixtures/dirgraph/8733429.
"""

import gzip
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "supplytrend"))
import analyze_supplytrend as A  # noqa: E402
import inventory_supplytrend as I  # noqa: E402
import lib_supplytrend as S  # noqa: E402
import verify_supplytrend as V  # noqa: E402

BIN_FIX = os.path.join(ROOT, "tests", "fixtures", "dirgraph", "8733429")
PFT = S.DROPS
H1 = "A" * 64
H2 = "B" * 64
ACC = "C" * 64
GENESIS = "rHb9CJAWyB4rj91VRWn96DkukG4bwdtyTh"


def acct(addr, pft, oc=0):
    return {
        "LedgerEntryType": "AccountRoot",
        "Account": addr,
        "Balance": str(pft * PFT),
        "OwnerCount": oc,
        "Flags": 0,
        "Sequence": 1,
    }


ROWS = [
    acct("rA", 10),
    acct("rB", 20, 1),
    acct("rC", 30, 2),
    acct("rD", 40),
    {"LedgerEntryType": "Escrow", "Account": "rA", "Amount": str(5 * PFT)},
    {
        "LedgerEntryType": "Escrow",
        "Account": "rA",
        "Amount": {"currency": "USD", "issuer": "rB", "value": "1"},
    },
    {"LedgerEntryType": "PayChannel", "Account": "rB", "Amount": str(7 * PFT), "Balance": str(2 * PFT)},
    {"LedgerEntryType": "FeeSettings", "ReserveBase": 10 * PFT, "ReserveIncrement": 2 * PFT},
]
TOTAL = 110 * PFT  # 100 held by accounts + 5 escrow + 5 channel


def json_snapshot(index=100, rows=ROWS, total=TOTAL, lh=H1, close="2026-11-01T00:00:00Z"):
    hdr = {
        "format": "pft-state-snapshot/1",
        "ledger_index": index,
        "ledger_hash": lh,
        "account_hash": ACC,
        "close_time_iso": close,
        "total_coins": total,
        "objects_paged": len(rows),
    }
    text = "\n".join(json.dumps(x, sort_keys=True) for x in [hdr, *rows]) + "\n"
    return gzip.compress(text.encode(), mtime=0)


def make_repo(tmp, files):
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    for rel, data in files.items():
        p = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode())
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@example.invalid",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.invalid",
        GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",
        GIT_COMMITTER_DATE="2026-01-01T00:00:00Z",
    )
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", "-C", repo, *cmd], check=True, env=env, capture_output=True)
    pin = subprocess.run(
        ["git", "-C", repo, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    return repo, pin


def fresh_dir(repo, mutate=None):
    """Copy the binary fixture into repo/fresh as the 'fresh' snapshot; mutate(dict of bytes) may edit it."""
    d = os.path.join(repo, "fresh")
    os.makedirs(d)
    files = {}
    for n in ("header.json", "public-header.json", "MANIFEST.json"):
        with open(os.path.join(BIN_FIX, n), "rb") as fh:
            files[n] = fh.read()
    with open(os.path.join(BIN_FIX, "state.jsonl.gz"), "rb") as fh:
        files["state.jsonl"] = gzip.decompress(fh.read())
    if mutate:
        mutate(files)
    for n, b in files.items():
        with open(os.path.join(d, n), "wb") as fh:
            fh.write(b)
    return d


def run(tmp, files, mutate_fresh=None):
    repo, pin = make_repo(str(tmp), files)
    d = fresh_dir(repo, mutate_fresh)
    inv_path, ver_path = os.path.join(str(tmp), "inv.json"), os.path.join(str(tmp), "ver.json")
    rc = I.main(["--repo", repo, "--pin", pin, "--fresh", d, "--out", inv_path])
    with open(inv_path) as fh:
        inv = json.load(fh)
    V.main(["--repo", repo, "--inventory", inv_path, "--out", ver_path])
    with open(ver_path) as fh:
        ver = json.load(fh)
    return repo, rc, inv, {v["ledger_index"]: v for v in ver["snapshots"]}


def checks(v):
    return {c["check"]: c for c in v["checks"]}


RECORD = "ledger_index,ledger_hash,total_coins\n100," + H1 + "," + str(TOTAL) + "\n"
BASE = {"snap/a/snapshot-100.jsonl.gz": json_snapshot(), "other/ledgers.csv": RECORD}


# ---------------------------------------------------------------- known answers


def test_metrics_known_answer():
    h = S.holdings_from_json_rows(ROWS)
    assert (h.account_sum, h.escrow, h.paychan, h.supply_sum) == (100 * PFT, 5 * PFT, 5 * PFT, TOTAL)
    assert (h.escrow_objects, h.paychan_objects) == (1, 1)
    m = S.metrics(h, TOTAL)
    # reserve: rA min(10,10)=10, rB min(20,12)=12, rC min(30,14)=14, rD 10 -> 46 PFT locked
    assert m["reserve_locked"] == 46 * PFT
    assert m["circulating"] == 54 * PFT
    # Gini of [10,20,30,40]: (2*(1*10+2*20+3*30+4*40) - 5*100) / (4*100) = 100/400
    assert m["gini"] == 0.25
    assert m["hhi"] == 3000.0  # 10^2 + 20^2 + 30^2 + 40^2 (percent shares)
    assert (m["top1_share"], m["top10_share"], m["top100_share"]) == (0.4, 1.0, 1.0)
    assert m["median_balance"] == 20 * PFT
    # 10 PFT sits exactly on the lower edge of band 10-100
    assert (m["band_10_100_accounts"], m["band_10_100_drops"]) == (4, 100 * PFT)
    assert m["band_1_10_accounts"] == 0


def test_reserve_capped_at_balance():
    # rX holds 5 PFT but its reserve would be 10 + 3 * 2 = 16 PFT: only the 5 PFT it has are locked
    rows = [acct("rX", 5, 3), acct("rY", 50, 0), ROWS[-1]]
    m = S.metrics(S.holdings_from_json_rows(rows), 55 * PFT)
    assert m["reserve_locked"] == (5 + 10) * PFT
    assert m["circulating"] == 40 * PFT


def test_fee_settings_drops_variant():
    rows = [
        acct("rA", 50, 3),
        {
            "LedgerEntryType": "FeeSettings",
            "ReserveBaseDrops": str(PFT),
            "ReserveIncrementDrops": str(PFT // 5),
        },
    ]
    m = S.metrics(S.holdings_from_json_rows(rows), 50 * PFT)
    assert m["reserve_locked"] == PFT + 3 * (PFT // 5)


def test_delta_known_answer():
    p = S.holdings_from_json_rows([acct("rA", 10), acct("rB", 20)] + ROWS[-1:])
    c = S.holdings_from_json_rows([acct("rB", 25), acct("rC", 5)] + ROWS[-1:])
    d = S.delta(S.metrics(p, 30 * PFT), S.metrics(c, 30 * PFT - 7), p, c)
    assert d["burned"] == 7
    assert (d["accounts_created"], d["accounts_deleted"]) == (1, 1)
    assert (d["created_balance"], d["deleted_balance"]) == (5 * PFT, 10 * PFT)
    assert (d["changed_accounts"], d["abs_balance_change"]) == (1, 5 * PFT)


def test_address_and_native_amount_known_answers():
    assert S.account_address(bytes.fromhex("B5F762798A53D543A014CAF8B297CFF8F2F937E8")) == GENESIS
    assert S.native_amount(bytes.fromhex("4000000000000001")) == 1
    assert S.native_amount(bytes.fromhex("0000000000000000")) == 0
    with pytest.raises(S.SnapshotError):
        S.native_amount(bytes.fromhex("0000000000000001"))  # negative
    with pytest.raises(S.SnapshotError):
        S.native_amount(bytes.fromhex("D4838D7EA4C68000"))  # issued amount


def test_binary_fixture_reconciles_and_roots():
    hdr = json.load(open(os.path.join(BIN_FIX, "header.json")))
    with open(os.path.join(BIN_FIX, "state.jsonl.gz"), "rb") as fh:
        items = S.binary_items(S.read_lines(fh.read()))
    h = S.BinaryDecoder().holdings(items)
    assert h.supply_sum == S.total_coins_of_header_hex(hdr["header_hex"])
    assert S.state_root(items) == hdr["account_hash"]
    assert h.types["AccountRoot"] == len(h.accounts) and h.reserve_base is not None


def test_pft_formatting_exact():
    assert A.pft(99999999963673876) == "99,999,999,963.673876"
    assert A.pft(-1) == "-0.000001"


# ---------------------------------------------------------------- verify: clean + tamper controls


def test_clean_snapshots_verify(tmp_path):
    _repo, rc, inv, v = run(tmp_path, BASE)
    assert rc == 0 and inv["found"] == 2 and not inv["conflicts"]
    assert v[100]["status"] == "VERIFIED", v[100]
    assert v[8733429]["status"] == "VERIFIED", v[8733429]
    c = checks(v[8733429])
    assert (
        c["shamap_root"]["ok"] and c["header_hash"]["ok"] and "manifest_sha256=match" in c["decode"]["detail"]
    )


def test_tamper_balance_one_drop_fails_supply(tmp_path):
    rows = [dict(ROWS[0], Balance=str(10 * PFT + 1))] + ROWS[1:]
    _r, _rc, _i, v = run(tmp_path, dict(BASE, **{"snap/a/snapshot-100.jsonl.gz": json_snapshot(rows=rows)}))
    c = checks(v[100])
    assert v[100]["status"] == "EXCLUDED" and v[100]["reason"] == "failed: supply"
    assert c["supply"]["detail"].endswith("diff=-1")


def test_tamper_channel_balance_fails_supply(tmp_path):
    rows = ROWS[:6] + [dict(ROWS[6], Balance=str(1 * PFT))] + ROWS[7:]
    _r, _rc, _i, v = run(tmp_path, dict(BASE, **{"snap/a/snapshot-100.jsonl.gz": json_snapshot(rows=rows)}))
    assert v[100]["reason"] == "failed: supply"
    assert checks(v[100])["supply"]["detail"].endswith(f"diff={-PFT}")


def test_tamper_record_hash_disagrees(tmp_path):
    rec = RECORD.replace(H1, H2)
    _r, _rc, _i, v = run(tmp_path, dict(BASE, **{"other/ledgers.csv": rec}))
    assert v[100]["reason"] == "failed: header"
    assert checks(v[100])["header"]["detail"].startswith("agree=0 disagree=1")
    assert v[100]["header_records"][0]["bad"] == ["ledger_hash"]


def test_tamper_record_total_coins_disagrees(tmp_path):
    rec = RECORD.replace(str(TOTAL), str(TOTAL + 1))
    _r, _rc, _i, v = run(tmp_path, dict(BASE, **{"other/ledgers.csv": rec}))
    assert v[100]["reason"] == "failed: header"
    assert v[100]["header_records"][0]["bad"] == ["total_coins"]


def test_one_disagreeing_record_beats_agreeing_ones(tmp_path):
    files = dict(BASE, **{"third/anchors.csv": RECORD.replace(H1, H2)})
    _r, _rc, _i, v = run(tmp_path, files)
    assert v[100]["reason"] == "failed: header"
    assert checks(v[100])["header"]["detail"].startswith("agree=1 disagree=1")


def test_no_second_header_record_excludes(tmp_path):
    files = {"snap/a/snapshot-100.jsonl.gz": json_snapshot()}
    _r, _rc, _i, v = run(tmp_path, files)
    assert v[100]["reason"] == "failed: header"
    assert "no second committed header record" in checks(v[100])["header"]["detail"]


def test_tamper_binary_blob_fails_root_only(tmp_path):
    def flip(files):
        lines = files["state.jsonl"].decode().splitlines()
        for i, line in enumerate(lines):
            r = json.loads(line)
            if r["data"].startswith("110068"):  # a LedgerHashes object: no native amounts inside
                r["data"] = r["data"][:-2] + ("00" if r["data"][-2:] != "00" else "01")
                lines[i] = json.dumps(r, sort_keys=True)
                break
        else:
            raise AssertionError("no LedgerHashes row in fixture")
        files["state.jsonl"] = ("\n".join(lines) + "\n").encode()

    _r, _rc, _i, v = run(tmp_path, BASE, flip)
    c = checks(v[8733429])
    assert not c["shamap_root"]["ok"] and c["supply"]["ok"] and c["header_hash"]["ok"]
    assert "shamap_root" in v[8733429]["reason"]


def test_tamper_header_hex_fails_header_hash(tmp_path):
    def bump(files):
        h = json.loads(files["header.json"])
        hx = h["header_hex"]
        h["header_hex"] = hx[:-6] + ("%02X" % ((int(hx[-6:-4], 16) + 1) % 256)) + hx[-4:]  # close_time byte
        files["header.json"] = (json.dumps(h, sort_keys=True) + "\n").encode()

    _r, _rc, _i, v = run(tmp_path, BASE, bump)
    c = checks(v[8733429])
    assert not c["header_hash"]["ok"] and c["shamap_root"]["ok"]


def test_tamper_public_header_fails_header(tmp_path):
    def pub(files):
        p = json.loads(files["public-header.json"])
        p["ledger_hash"] = H2
        files["public-header.json"] = (json.dumps(p) + "\n").encode()

    _r, _rc, _i, v = run(tmp_path, BASE, pub)
    assert v[8733429]["reason"] == "failed: header"


def test_manifest_row_count_mismatch_fails_decode(tmp_path):
    def drop(files):
        lines = files["state.jsonl"].decode().splitlines()
        files["state.jsonl"] = ("\n".join(lines[:-1]) + "\n").encode()

    _r, _rc, _i, v = run(tmp_path, BASE, drop)
    assert "decode" in v[8733429]["reason"]


# ---------------------------------------------------------------- inventory rules


def test_identical_copy_is_duplicate(tmp_path):
    files = dict(BASE, **{"snap/b/snapshot-100.jsonl.gz": json_snapshot()})
    _r, rc, inv, v = run(tmp_path, files)
    assert (
        rc == 0
        and len(inv["duplicates"]) == 1
        and inv["duplicates"][0]["kept"] == "snap/a/snapshot-100.jsonl.gz"
    )
    assert v[100]["status"] == "VERIFIED"


def test_differing_copy_is_conflict(tmp_path):
    rows = ROWS[:3] + [acct("rD", 39), acct("rE", 1)] + ROWS[4:]
    files = dict(BASE, **{"snap/b/snapshot-100.jsonl.gz": json_snapshot(rows=rows)})
    _r, rc, inv, v = run(tmp_path, files)
    assert (
        rc == 1
        and inv["conflicts"][0]["ledger_index"] == 100
        and inv["conflicts"][0]["reason"].endswith("content")
    )
    assert 100 not in v


def test_control_paths_are_skipped(tmp_path):
    files = dict(BASE, **{"snap/tamper/snapshot-101.jsonl.gz": json_snapshot(index=101)})
    _r, _rc, inv, v = run(tmp_path, files)
    assert [s["path"] for s in inv["skipped"]] == ["snap/tamper/snapshot-101.jsonl.gz"] and 101 not in v


def test_analyzer_drops_excluded_and_rebuilds_identically(tmp_path):
    files = dict(
        BASE, **{"snap/c/snapshot-99.jsonl.gz": json_snapshot(index=99, lh=H2)}
    )  # no record: excluded
    repo, _rc, _inv, v = run(tmp_path, files)
    assert v[99]["status"] == "EXCLUDED"
    outs = []
    for n in ("o1", "o2"):
        out = os.path.join(str(tmp_path), n)
        A.main(
            [
                "--repo",
                repo,
                "--inventory",
                os.path.join(str(tmp_path), "inv.json"),
                "--verify",
                os.path.join(str(tmp_path), "ver.json"),
                "--out",
                out,
            ]
        )
        outs.append(out)
    for n in ("trend.csv", "metrics.json", "REPORT.md"):
        assert open(os.path.join(outs[0], n), "rb").read() == open(os.path.join(outs[1], n), "rb").read()
    csv_text = open(os.path.join(outs[0], "trend.csv")).read()
    assert [ln.split(",")[0] for ln in csv_text.splitlines()[1:]] == ["100", "8733429"]
    rep = open(os.path.join(outs[0], "REPORT.md")).read()
    assert "- 99 `snap/c/snapshot-99.jsonl.gz`: failed: header" in rep
    shutil.rmtree(outs[1])
