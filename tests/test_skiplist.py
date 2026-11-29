"""Tests for skiplist/ on real recorded LedgerHashes objects (tests/fixtures/skiplist/record.jsonl)."""

import copy
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "skiplist"))
import pft_skiplist as sk  # noqa: E402
import report_skiplist as rep  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "skiplist", "record.jsonl")
# Documented XRPL constant: the LedgerHashes (skip list) object ID, the same on every
# rippled-family ledger (xrpl.org "LedgerHashes" reference).
XRPL_SKIP_INDEX = "B4979A36CDC7F3D3D5C31A4EAE2AC7D7209DDA877588B9AFC66799692AB0D66B"


@pytest.fixture(scope="module")
def rec():
    return sk.Record(offline=FIX)


@pytest.fixture(scope="module")
def meta(rec):
    return rec.get("meta")


def answer(rec, src, kind, ident, at):
    index = sk.recent_keylet() if kind == "recent" else sk.page_keylet(ident << sk.PAGE_SHIFT)
    s = sk.Source(src, None, rec, None)
    return copy.deepcopy(s.object(index, at)), index


def headers(rec, src):
    s = sk.Source(src, None, rec, None)
    return lambda seq: s.header(seq)


def page_of(meta):
    return (meta["at"] - 1) >> sk.PAGE_SHIFT


# --- keylets ---------------------------------------------------------------------------------


def test_recent_keylet_is_xrpl_constant(rec, meta):
    assert sk.recent_keylet() == XRPL_SKIP_INDEX
    for src in sk.SOURCES:
        ans, _ = answer(rec, src, "recent", meta["at"], meta["at"])
        assert ans["index"] == XRPL_SKIP_INDEX


def test_page_keylet_matches_served_index(rec, meta):
    b = page_of(meta)
    for src in sk.SOURCES:
        ans, idx = answer(rec, src, "page", b, meta["at"])
        assert ans["index"] == idx == sk.page_keylet(b << 16)
    ans, idx = answer(rec, "public", "page", 0, meta["at"])
    assert ans["index"] == idx == sk.page_keylet(0)


def test_page_keylet_groups_by_65536():
    b = 129
    assert sk.page_keylet(b << 16) == sk.page_keylet((b << 16) + 65535)
    assert sk.page_keylet(b << 16) != sk.page_keylet((b + 1) << 16)
    assert sk.page_keylet(b << 16) != sk.page_keylet((b - 1) << 16)
    assert sk.page_keylet(0) != sk.recent_keylet()


def test_page_keylet_u32_big_endian():
    # namespace 's' as u16 big-endian, then the page number as u32 big-endian
    want = sk.sha512half(b"\x00s", (5).to_bytes(4, "big")).hex().upper()
    assert sk.page_keylet(5 << 16) == want


# --- sequence rules --------------------------------------------------------------------------


def test_page_rules():
    assert sk.page_first(0) == 256
    assert sk.page_first(3) == 3 << 16
    assert sk.page_last_expected(0, 10**6) == 65280
    assert sk.page_last_expected(3, (3 << 16) + 300) == (3 << 16) + 256
    assert sk.page_last_expected(3, (3 << 16) + 257) == (3 << 16) + 256
    assert sk.page_last_expected(3, (3 << 16) + 256) == 3 << 16
    assert sk.page_last_expected(0, 256) is None


def test_entry_seqs():
    assert sk.entry_seqs("recent", 100, 3) == [98, 99, 100]
    assert sk.entry_seqs("page", 1024, 3) == [512, 768, 1024]


# --- checks on real objects ------------------------------------------------------------------


def floor(meta, src):
    return meta["floors"][src] + sk.MARGIN


@pytest.mark.parametrize("src", sk.SOURCES)
def test_real_recent_list_clean(rec, meta, src):
    at = meta["at"]
    ans, idx = answer(rec, src, "recent", at, at)
    f, rows = sk.check_object("recent", at, at, ans, idx, floor(meta, src), headers(rec, src))
    assert f == []
    kinds = [k for _, k in rows]
    assert kinds.count("OK") == 3 and kinds.count("OUT_OF_HISTORY") == 253
    assert [s for s, k in rows if k == "OK"] == [at - 3, at - 2, at - 1]


def test_real_current_page_clean(rec, meta):
    at, b = meta["at"], page_of(meta)
    ans, idx = answer(rec, "public", "page", b, at)
    newest = (at - 1) - (at - 1) % 256
    f, rows = sk.check_object("page", b, at, ans, idx, newest - 256, headers(rec, "public"))
    assert f == []
    assert [(s, k) for s, k in rows if k == "OK"] == [(newest - 256, "OK"), (newest, "OK")]
    assert len(rows) == (newest - (b << 16)) // 256 + 1


def test_real_page0_full_and_out_of_history(rec, meta):
    ans, idx = answer(rec, "public", "page", 0, meta["at"])
    assert len(ans["node"]["Hashes"]) == 255 and ans["node"]["LastLedgerSequence"] == 65280
    f, rows = sk.check_object("page", 0, meta["at"], ans, idx, floor(meta, "public"), headers(rec, "public"))
    assert f == [] and {k for _, k in rows} == {"OUT_OF_HISTORY"} and len(rows) == 255


# --- controlled mutants of real objects (each must be named) ----------------------------------


def recent_check(rec, meta, src, mutate, hdr=None):
    at = meta["at"]
    ans, idx = answer(rec, src, "recent", at, at)
    mutate(ans)
    return sk.check_object("recent", at, at, ans, idx, floor(meta, src), hdr or headers(rec, src))


def kinds(findings):
    return sorted({f[0] for f in findings})


def test_mutant_hash_entry(rec, meta):
    f, rows = recent_check(rec, meta, "local", lambda a: a["node"]["Hashes"].__setitem__(-1, "0" * 64))
    assert kinds(f) == ["HASH_MISMATCH"] and f[0][1] == meta["at"] - 1


def test_mutant_sequence(rec, meta):
    def m(a):
        a["node"]["LastLedgerSequence"] += 1

    f, _ = recent_check(rec, meta, "local", m)
    assert "SEQ_RULE" in kinds(f)
    assert any("1 entries map to ledgers >=" in x[2] for x in f)


def test_mutant_sequence_count(rec, meta):
    f, _ = recent_check(rec, meta, "public", lambda a: a["node"]["Hashes"].pop(0))
    assert kinds(f) == ["SEQ_RULE"]


def test_mutant_index(rec, meta):
    f, _ = recent_check(rec, meta, "local", lambda a: a.__setitem__("index", sk.flip(a["index"])))
    assert kinds(f) == ["KEYLET"]


def test_mutant_entry_type(rec, meta):
    f, _ = recent_check(rec, meta, "local", lambda a: a["node"].__setitem__("LedgerEntryType", "Amendments"))
    assert kinds(f) == ["KEYLET"]


def test_mutant_answer_for_other_ledger(rec, meta):
    f, _ = recent_check(rec, meta, "local", lambda a: a.__setitem__("ledger_index", meta["at"] - 1))
    assert kinds(f) == ["KEYLET"]


def test_mutant_header(rec, meta):
    real = headers(rec, "public")

    def hdr(seq):
        h = dict(real(seq))
        if seq == meta["at"] - 2:
            h["close_time"] += 1
        return h

    f, _ = recent_check(rec, meta, "public", lambda a: None, hdr)
    assert kinds(f) == ["HASH_MISMATCH"] and f[0][1] == meta["at"] - 2


def test_mutant_header_reported_hash(rec, meta):
    real = headers(rec, "local")

    def hdr(seq):
        h = dict(real(seq))
        if seq == meta["at"] - 1:
            h["ledger_hash"] = "0" * 64  # fields intact: entry == recomputed, reported hash wrong
        return h

    f, _ = recent_check(rec, meta, "local", lambda a: None, hdr)
    assert kinds(f) == ["HASH_MISMATCH"] and "header reported" in f[0][2]


def test_page_seq_rule_not_flag(rec, meta):
    at, b = meta["at"], page_of(meta)
    ans, idx = answer(rec, "public", "page", b, at)
    ans["node"]["LastLedgerSequence"] += 1
    f, _ = sk.check_object("page", b, at, ans, idx, at, headers(rec, "public"))
    assert kinds(f) == ["SEQ_RULE"] and len(f) == 2


def test_missing_page_is_seq_rule():
    f, rows = sk.check_object("page", 7, 10**6, {"error": "entryNotFound"}, sk.page_keylet(7 << 16), 0, None)
    assert kinds(f) == ["SEQ_RULE"] and rows == []


def test_source_disagreement(rec, meta):
    at = meta["at"]
    pair = {s: answer(rec, s, "recent", at, at)[0] for s in sk.SOURCES}
    assert sk.compare("recent", at, pair) == []
    pair["public"]["node"]["Hashes"][0] = sk.flip(pair["public"]["node"]["Hashes"][0])
    d = sk.compare("recent", at, pair)
    assert len(d) == 1 and d[0][0] == "DISAGREE" and "entry 0" in d[0][2]
    pair["public"]["node"]["LastLedgerSequence"] -= 1
    assert sk.compare("recent", at, pair)[0][2] == "LastLedgerSequence/count differ"


# --- end to end offline (CLI) ------------------------------------------------------------------


def test_offline_recent_pass_and_tamper(tmp_path, meta, capsys):
    assert sk.main(["recent", "--data", str(tmp_path), "--offline", FIX]) == 0
    res = json.loads((tmp_path / "recent.json").read_text())
    for s in sk.SOURCES:
        assert res["counts"][s]["OK"] == 3 and res["counts"][s]["OUT_OF_HISTORY"] == 253
        assert res["sources"][s]["ooh_bounded"] is True
    capsys.readouterr()
    rc = sk.main(
        [
            "recent",
            "--data",
            str(tmp_path / "t"),
            "--offline",
            FIX,
            "--tamper",
            f"hash:public:recent:{meta['at']}",
        ]
    )
    text = capsys.readouterr().out
    assert rc == 1
    assert "FINDING public HASH_MISMATCH" in text and "FINDING both DISAGREE" in text


@pytest.mark.parametrize(
    "spec,kind",
    [
        ("seq:local:recent:{at}", "SEQ_RULE"),
        ("index:local:recent:{at}", "KEYLET"),
        ("header:local:{h}", "HASH_MISMATCH"),
        ("disagree:public:recent:{at}", "DISAGREE"),
    ],
)
def test_offline_tamper_kinds(tmp_path, meta, capsys, spec, kind):
    s = spec.format(at=meta["at"], h=meta["at"] - 1)
    assert sk.main(["recent", "--data", str(tmp_path), "--offline", FIX, "--tamper", s]) == 1
    assert f" {kind} " in capsys.readouterr().out


def test_offline_missing_answer_is_rpc_error(tmp_path, capsys):
    assert sk.main(["long", "--data", str(tmp_path), "--offline", FIX]) == 2
    assert "offline record has no answer" in capsys.readouterr().out


# --- RPC client --------------------------------------------------------------------------------


def test_limiter_caps_two_per_second():
    t = [0.0]
    slept = []

    def sleep(d):
        slept.append(d)
        t[0] += d

    lim = sk.Limiter(0.5, clock=lambda: t[0], sleep=sleep)
    for _ in range(9):
        lim.wait()
    assert t[0] == pytest.approx(4.0)  # 9 request starts need 4 s at 2/s


def test_gap_below_half_second_refused(tmp_path):
    # offline, so a mutant that drops the check cannot reach any network
    with pytest.raises(SystemExit):
        sk.main(["recent", "--data", str(tmp_path), "--offline", FIX, "--gap", "0.4"])


def test_refuses_write_methods():
    def post(body):
        raise AssertionError("a write method reached the transport")

    s = sk.Source("local", "http://x", sk.Record(), sk.Limiter(0), post=post, sleep=lambda d: None)
    with pytest.raises(ValueError):
        s.raw("submit", {})


def test_pruned_header_recorded(tmp_path):
    answers = iter(
        [
            {"result": {"error": "lgrNotFound", "status": "error"}},
            {
                "result": {
                    "status": "success",
                    "info": {"complete_ledgers": "500-900", "validated_ledger": {"seq": 900}},
                }
            },
        ]
    )
    r = sk.Record(str(tmp_path / "r.jsonl"))
    s = sk.Source(
        "local", "http://x", r, sk.Limiter(0), post=lambda body: next(answers), sleep=lambda d: None
    )
    assert s.header(400) == {"pruned": True, "floor": 500}
    assert sk.Record(offline=str(tmp_path / "r.jsonl")).get(
        s.key("ledger", {"ledger_index": 400, "transactions": False})
    ) == {"pruned": True, "floor": 500}


def test_hole_in_history_is_retried_not_pruned():
    # lgrNotFound for 505 while complete_ledgers = "494-504,506-900": a hole, not pruning
    hdr = {f: "0" * 64 for f in ("ledger_hash", "parent_hash", "transaction_hash", "account_hash")}
    hdr |= {
        "ledger_index": "505",
        "total_coins": "1",
        "parent_close_time": 1,
        "close_time": 2,
        "close_time_resolution": 10,
        "close_flags": 0,
        "closed": True,
    }
    answers = iter(
        [
            {"result": {"error": "lgrNotFound", "status": "error"}},
            {
                "result": {
                    "status": "success",
                    "info": {"complete_ledgers": "494-504,506-900", "validated_ledger": {"seq": 900}},
                }
            },
            {"result": {"error": "lgrNotFound", "status": "error"}},
            {"result": {"status": "success", "ledger": hdr}},
        ]
    )
    s = sk.Source(
        "local", "http://x", sk.Record(), sk.Limiter(0), post=lambda b: next(answers), sleep=lambda d: None
    )
    got = s.header(505)
    assert "pruned" not in got and got["ledger_index"] == "505" and s.calls == 4


def test_retry_then_success():
    answers = iter(
        [{"result": {"error": "slowDown", "status": "error"}}, {"result": {"status": "success", "x": 1}}]
    )
    s = sk.Source(
        "local", "http://x", sk.Record(), sk.Limiter(0), post=lambda b: next(answers), sleep=lambda d: None
    )
    assert s.raw("server_info", {})["x"] == 1 and s.calls == 2


# --- report ------------------------------------------------------------------------------------


def test_report_deterministic(tmp_path):
    for mode in ("recent", "long"):
        res = {
            "meta": {
                "at": 10,
                "seed": 1,
                "floors": {"local": 1, "public": 1},
                "overlap": [11, 10],
                "samples": [10],
            },
            "at": 10,
            "objects": 1,
            "compared": 1,
            "counts": {s: dict.fromkeys(sk.KINDS, 0) for s in sk.SOURCES},
            "findings": [],
            "sources": {
                s: {
                    "floor": 1,
                    "floor_seen": 1,
                    "checked_min": None,
                    "checked_max": None,
                    "headers_checked": 0,
                    "ooh_max": None,
                    "ooh_bounded": True,
                    "objects_present": 1,
                    "entries": 9,
                    "pruned_objects": 0,
                    "pruned_headers": 0,
                }
                for s in sk.SOURCES
            },
        }
        (tmp_path / f"{mode}.json").write_text(json.dumps(res))
    a = rep.build(str(tmp_path))
    assert a == rep.build(str(tmp_path)) and "No findings" in a
    res["meta"]["at"] = 11
    (tmp_path / "long.json").write_text(json.dumps(res))
    with pytest.raises(ValueError):
        rep.build(str(tmp_path))


def test_cli_report_in_isolated_mode(tmp_path):
    # python3 -I leaves the script directory off sys.path; the report import must still work
    test_report_deterministic(tmp_path)
    (tmp_path / "long.json").write_text((tmp_path / "recent.json").read_text())
    cli = os.path.join(ROOT, "skiplist", "pft_skiplist.py")
    out = tmp_path / "R.md"
    r = subprocess.run(
        [sys.executable, "-I", cli, "report", "--data", str(tmp_path), "--out", str(out)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert out.read_text() == rep.build(str(tmp_path))
