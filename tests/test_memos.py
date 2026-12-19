"""Tests for memos/ (lib_memos, collect_memos, analyze_memos, crosscheck_memos). Offline; synthetic data only
(no real MemoData appears in this file: every memo value below is made up)."""

import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "memos"))
sys.path.insert(0, os.path.join(HERE, "..", "hashverify"))
import analyze_memos as A  # noqa: E402
import collect_memos as C  # noqa: E402
import crosscheck_memos as X  # noqa: E402
import lib_memos as L  # noqa: E402
from lib_hashverify import ledger_hash, tx_tree  # noqa: E402


def hx(s):
    return s.encode().hex().upper()


# --- label decoding ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value,want",
    [
        (hx("pf.ptr"), ("pf.ptr", 6)),
        (hx("text/plain"), ("text/plain", 10)),
        (hx("task_ab12"), ("task_ab12", 9)),
        (hx("a" * 48), ("a" * 48, 48)),
        (None, ("missing", None)),
        ("", ("empty", 0)),
        ("ABC", ("malformed", None)),  # odd length
        ("ZZ", ("malformed", None)),  # not hex
        (123, ("malformed", None)),  # not a string
        ("FF00", ("other:binary", 2)),
        (hx("héllo"), ("other:binary", 6)),
        (hx("hello world"), ("other:text", 11)),
        (hx("me@example.org"), ("other:text", 14)),
        (hx("a" * 49), ("other:long-text", 49)),
        (hx("x" * 30 + " " + "y" * 30), ("other:long-text", 61)),
    ],
)
def test_label(value, want):
    assert L.label(value) == want


def test_label_never_returns_free_text():
    for text in ("hello world", "my secret note", "a=b c=d"):
        got, _ = L.label(hx(text))
        assert got.startswith("other:")


# --- parse_memos / tx_row ---------------------------------------------------------------------------


def memo(t=None, d=None, f=None):
    m = {}
    if t is not None:
        m["MemoType"] = t
    if d is not None:
        m["MemoData"] = d
    if f is not None:
        m["MemoFormat"] = f
    return {"Memo": m}


def test_no_memos():
    assert L.parse_memos({"TransactionType": "Payment"}) == ([], False, None)


def test_serialization_bytes_exact():
    rows, bad, ser = L.parse_memos({"Memos": [memo(hx("ab"), "FF", hx("v1"))]})
    assert not bad
    assert ser == bytes([0xF9, 0xEA, 0x7C, 2]) + b"ab" + bytes([0x7D, 1, 0xFF, 0x7E, 2]) + b"v1" + bytes(
        [0xE1, 0xF1]
    )
    assert rows == [{"type_label": "ab", "type_len": 2, "format_label": "v1", "format_len": 2, "data_len": 1}]


def test_serialization_two_byte_vl_prefix():
    data = "AB" * 200  # 200 bytes -> 2-byte VL prefix
    _, _, ser = L.parse_memos({"Memos": [memo(d=data)]})
    assert ser[2:5] == bytes([0x7D, 193, 200 - 193])
    assert len(ser) == 1 + 1 + 1 + 2 + 200 + 1 + 1


def test_missing_fields_are_labelled_missing():
    rows, bad, ser = L.parse_memos({"Memos": [memo(d="00")]})
    assert not bad and ser is not None
    assert rows[0]["type_label"] == "missing" and rows[0]["format_label"] == "missing"
    assert rows[0]["type_len"] is None and rows[0]["data_len"] == 1


def test_memo_without_data():
    rows, bad, _ = L.parse_memos({"Memos": [memo(t=hx("pf.ptr"))]})
    assert not bad and rows[0]["data_len"] is None


@pytest.mark.parametrize(
    "memos",
    [
        "not a list",
        [{"NotMemo": {}}],
        ["string item"],
        [{"Memo": "not a dict"}],
        [memo(t=hx("ok"), d="ABC")],  # odd-length MemoData
        [memo(t="ZZ", d="00")],  # non-hex MemoType
        [memo(t=hx("ok"), d="00", f="Q")],
    ],
)
def test_malformed_memos_flagged_and_not_serialized(memos):
    _, bad, ser = L.parse_memos({"Memos": memos})
    assert bad is True
    assert ser is None


def test_tx_row_has_no_memo_content():
    tx = {
        "TransactionType": "Payment",
        "Account": "rTEST",
        "Fee": "12",
        "hash": "AA" * 32,
        "Memos": [memo(hx("pf.ptr"), hx("SECRET-CONTENT-123"), hx("v4"))],
        "metaData": {"TransactionIndex": 3, "TransactionResult": "tesSUCCESS"},
    }
    row, ser = L.tx_row(tx, 7)
    text = json.dumps(row)
    assert "SECRET" not in text and hx("SECRET-CONTENT-123") not in text
    assert set(row["memos"][0]) == A.MEMO_KEYS
    assert row["account"] == L.account_token("rTEST") and len(row["account"]) == 12
    assert (row["tx_index"], row["fee"], row["memo_count"], row["ledger_index"]) == (3, 12, 1, 7)
    assert L.memo_bytes(row) == 6 + 18 + 2


# --- percentiles --------------------------------------------------------------------------------------


def test_percentile_boundaries():
    v = list(range(1, 11))
    assert [L.percentile(v, p) for p in (0, 10, 11, 50, 90, 91, 99, 100)] == [1, 1, 2, 5, 9, 10, 10, 10]
    assert L.percentile([], 50) is None
    assert all(L.percentile([7], p) == 7 for p in (0, 1, 50, 100))
    assert L.percentile([3, 1, 2], 50) == 2  # unsorted input


@pytest.mark.parametrize("p", [-1, 100.1, 101])
def test_percentile_out_of_range(p):
    with pytest.raises(ValueError):
        L.percentile([1, 2], p)


# --- synthetic ledgers for collector + analyzer -------------------------------------------------------

ZERO = "0" * 64


def header(idx, parent, txhash=ZERO, close=850000000):
    led = {
        "ledger_index": str(idx),
        "total_coins": "99999999999000000",
        "parent_hash": parent,
        "transaction_hash": txhash,
        "account_hash": "11" * 32,
        "parent_close_time": close - 3,
        "close_time": close,
        "close_time_resolution": 10,
        "close_flags": 0,
        "closed": True,
    }
    led["ledger_hash"] = ledger_hash(led)
    return led


def fake_tx(n, with_memo):
    """(json tx without hash/meta, blob bytes). The blob embeds the exact Memos serialization."""
    tx = {"TransactionType": "Payment", "Account": f"rACC{n % 2}", "Fee": "10"}
    if with_memo:
        tx["Memos"] = [memo(hx("pf.ptr"), "00" * (20 + n % 50), hx("v4"))]
    _, _, ser = L.parse_memos(tx)
    blob = b"\x12\x00\x00" + n.to_bytes(4, "big") + (ser or b"") + b"\x81\x14" + bytes(20)
    return tx, blob


class FakeRpc:
    """Serves synthetic `ledger` answers (JSON and binary) for a chain of ledgers."""

    def __init__(self, start, plan, drop_json_tx=None, bad_root=None):
        self.answers, parent = {}, "22" * 32
        for i, txs in enumerate(plan):
            idx = start + i
            blobs = [fake_tx(idx * 10 + k, m) for k, m in enumerate(txs)]
            metas = [bytes([k]) * 5 for k in range(len(blobs))]
            root, ids = tx_tree(
                [{"tx_blob": b.hex(), "meta": m.hex()} for (_, b), m in zip(blobs, metas, strict=True)]
            )
            if not blobs:
                root = ZERO
            if bad_root == idx:
                root = "33" * 32
            led = header(idx, parent, root, 850000000 + 3 * i)
            js = []
            for k, ((tx, _), h) in enumerate(zip(blobs, ids, strict=True)):
                js.append(
                    dict(tx, hash=h, metaData={"TransactionIndex": k, "TransactionResult": "tesSUCCESS"})
                )
            if drop_json_tx == idx:
                js = js[1:]
            bins = [{"tx_blob": b.hex(), "meta": m.hex()} for (_, b), m in zip(blobs, metas, strict=True)]
            self.answers[idx] = (
                dict(led, transactions=js),
                dict(ledger_hash=led["ledger_hash"], transactions=bins),
            )
            parent = led["ledger_hash"]
        self.calls = []

    def call(self, method, params, tag=""):
        self.calls.append((method, params.get("binary", False)))
        j, b = self.answers[params["ledger_index"]]
        if params.get("binary"):
            return {"ledger": b, "validated": True}
        return {"ledger": j, "ledger_hash": j["ledger_hash"], "validated": True}


PLAN = [[], [True, False], [], [False], [True]]
START = 1000


def collect(tmp_path, plan=PLAN, **kw):
    rpc = FakeRpc(START, plan, **kw)
    end = START + len(plan) - 1
    for idx in range(START, end + 1):
        lrow, rows = C.fetch_ledger(rpc, idx)
        C.append(str(tmp_path / "tx.jsonl"), rows)
        C.append(str(tmp_path / "ledgers.jsonl"), [lrow])
    endhash = rpc.answers[end][0]["ledger_hash"]
    w = {
        "start": START,
        "end": end,
        "pin": "p",
        "anchor": {"own_hash": endhash, "public_hash": endhash, "match": True},
    }
    (tmp_path / "window.json").write_text(json.dumps(w))
    return rpc


def test_fetch_ledger_checks_and_binary_only_when_needed(tmp_path):
    rpc = collect(tmp_path)
    led = A.load_jsonl(tmp_path / "ledgers.jsonl")
    assert all(r["hash_ok"] and r["root_ok"] and r["ids_ok"] for r in led)
    assert [r["binary_fetched"] for r in led] == [False, True, False, True, True]
    assert sum(1 for _, b in rpc.calls if b) == 3
    txs = A.load_jsonl(tmp_path / "tx.jsonl")
    m = [t for t in txs if t["memo_count"]]
    assert len(m) == 2 and all(t["memos_in_blob"] is True for t in m)
    assert all(t["memos_in_blob"] is None for t in txs if not t["memo_count"])


def test_fetch_ledger_bad_root_detected():
    rpc = FakeRpc(START, PLAN, bad_root=START + 1)
    lrow, _ = C.fetch_ledger(rpc, START + 1)
    assert lrow["root_ok"] is False and lrow["hash_ok"] is True


def test_fetch_ledger_json_missing_tx_detected():
    rpc = FakeRpc(START, PLAN, drop_json_tx=START + 1)
    lrow, rows = C.fetch_ledger(rpc, START + 1)
    assert lrow["ids_ok"] is False and lrow["tx_count"] == 1 and lrow["tree_count"] == 2


# --- analyzer checks and negative controls -------------------------------------------------------------


def load(tmp_path):
    w = json.loads((tmp_path / "window.json").read_text())
    return w, A.load_jsonl(tmp_path / "ledgers.jsonl"), A.load_jsonl(tmp_path / "tx.jsonl")


def failed(w, led, txs):
    return sorted(n for n, ok, _ in A.checks(w, led, txs) if not ok)


def test_clean_dataset_passes(tmp_path):
    collect(tmp_path)
    assert failed(*load(tmp_path)) == []


def test_reconcile_missing_tx_row(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    assert failed(w, led, txs[1:]) == ["reconcile"]


def test_reconcile_header_count_mismatch(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    led[1]["tree_count"] += 1
    assert failed(w, led, txs) == ["reconcile"]


def test_reconcile_txid_digest_mismatch(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    txs[0]["hash"] = "AB" * 32
    assert "reconcile" in failed(w, led, txs)


def test_orphan_tx_row(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    assert failed(w, led, txs + [dict(txs[0], ledger_index=5, hash="CD" * 32)]) == ["reconcile"]


def test_duplicate_tx(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    assert "unique_tx" in failed(w, led, txs + [txs[0]])


def test_missing_and_duplicate_ledger(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    assert failed(w, [led[0]] + led[2:], [t for t in txs if t["ledger_index"] != START + 1]) == [
        "chain",
        "coverage",
    ]
    assert "coverage" in failed(w, led + [led[2]], txs)


def test_chain_break(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    led[3]["parent_hash"] = "44" * 32
    assert failed(w, led, txs) == ["chain"]


def test_anchor_mismatch(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    w["anchor"]["own_hash"] = "55" * 32
    assert failed(w, led, txs) == ["anchor"]
    w["anchor"] = {}
    assert failed(w, led, txs) == ["anchor"]


def test_header_flag_false(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    led[2]["root_ok"] = False
    assert failed(w, led, txs) == ["headers"]


def test_memo_not_in_blob(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    next(t for t in txs if t["memo_count"])["memos_in_blob"] = False
    assert failed(w, led, txs) == ["memo_blob"]


def test_memodata_field_rejected(tmp_path):
    collect(tmp_path)
    w, led, txs = load(tmp_path)
    next(t for t in txs if t["memo_count"])["memos"][0]["MemoData"] = "00"
    assert failed(w, led, txs) == ["no_memodata"]
    w, led, txs = load(tmp_path)
    txs[0]["tx_blob"] = "00"
    assert failed(w, led, txs) == ["no_memodata"]


def test_main_exit_codes_and_determinism(tmp_path):
    collect(tmp_path)
    o1, o2 = tmp_path / "r1", tmp_path / "r2"
    assert A.main(["--data", str(tmp_path), "--out", str(o1)]) == 0
    assert A.main(["--data", str(tmp_path), "--out", str(o2)]) == 0
    for f in sorted(os.listdir(o1)):
        assert (o1 / f).read_bytes() == (o2 / f).read_bytes(), f
    s = json.loads((o1 / "summary.json").read_text())
    assert (s["txs"], s["memo_txs"], s["memos"]) == (4, 2, 2)
    assert s["memo_tx_share_pct"] == 50.0
    assert "memos_ser_bytes" in s and s["memos_ser_bytes"] > 0
    lines = (o1 / "series.csv").read_text().splitlines()
    assert lines[1].split(",")[:2] == [str(START), str(START + 4)]
    # negative control: a broken dataset still writes files but exits 1
    rows = (tmp_path / "tx.jsonl").read_text().splitlines()
    (tmp_path / "tx.jsonl").write_text("\n".join(rows[1:]) + "\n")
    assert A.main(["--data", str(tmp_path), "--out", str(tmp_path / "r3")]) == 1
    assert "| reconcile | FAIL |" in (tmp_path / "r3" / "REPORT.md").read_text()


# --- collector resume and RPC retries -------------------------------------------------------------------


def test_resume_cuts_torn_line_and_orphan_tx_rows(tmp_path):
    collect(tmp_path)
    led = (tmp_path / "ledgers.jsonl").read_text().splitlines()
    (tmp_path / "ledgers.jsonl").write_text(
        "\n".join(led[:3]) + "\n" + led[3][:20]
    )  # torn line for ledger 1003
    nxt, dropped = C.resume_state(str(tmp_path))
    assert nxt == START + 3 and dropped == 2  # tx rows of 1003 and 1004 dropped
    assert len(A.load_jsonl(tmp_path / "ledgers.jsonl")) == 3
    assert max(t["ledger_index"] for t in A.load_jsonl(tmp_path / "tx.jsonl")) == START + 1


def test_resume_empty_dir(tmp_path):
    assert C.resume_state(str(tmp_path)) == (None, 0)


class FakeResp:
    def __init__(self, status, body):
        self.status, self.body = status, body

    def read(self):
        return self.body


class FakeConn:
    def __init__(self, script):
        self.script = script

    def request(self, *a):
        pass

    def getresponse(self):
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        pass


def test_rpc_retries_logged_then_succeeds():
    script = [
        OSError("reset"),
        FakeResp(503, b""),
        FakeResp(200, json.dumps({"result": {"status": "error", "error": "lgrNotFound"}}).encode()),
        FakeResp(200, json.dumps({"result": {"status": "success", "x": 1}}).encode()),
    ]
    logs, sleeps = [], []
    r = L.Rpc(
        "https://example.invalid/",
        gap=0,
        log=logs.append,
        sleep=sleeps.append,
        conn_factory=lambda: FakeConn(script),
    )
    assert r.call("ledger", {}, tag=5)["x"] == 1
    assert [e["attempt"] for e in r.retry_events] == [1, 2, 3]
    assert sleeps == [2.0, 4.0, 8.0] and all(m.startswith("RETRY ledger 5") for m in logs)
    assert r.counts == {"ledger": 4}


def test_rpc_fatal_error_not_retried():
    script = [FakeResp(200, json.dumps({"result": {"status": "error", "error": "invalidParams"}}).encode())]
    r = L.Rpc(
        "https://example.invalid/",
        gap=0,
        log=lambda m: None,
        sleep=lambda s: None,
        conn_factory=lambda: FakeConn(script),
    )
    with pytest.raises(L.RpcError, match="fatal"):
        r.call("ledger", {})
    assert r.counts == {"ledger": 1}


def test_rpc_gives_up_after_retries():
    r = L.Rpc(
        "https://example.invalid/",
        gap=0,
        retries=2,
        log=lambda m: None,
        sleep=lambda s: None,
        conn_factory=lambda: FakeConn([OSError("x")] * 3),
    )
    with pytest.raises(L.RpcError, match="attempt 3"):
        r.call("ledger", {})


# --- cross-check ---------------------------------------------------------------------------------------


def test_select_seeded_and_balanced(tmp_path):
    collect(tmp_path, plan=[[True, False]] * 6)
    txs = A.load_jsonl(tmp_path / "tx.jsonl")
    a, b = X.select(txs, 7, 4), X.select(txs, 7, 4)
    assert a == b and [k for _, k in a].count("memo") == 2 and len(a) == 4
    assert X.select(txs, 8, 4) != a
    assert len(X.select(txs, 7, 50)) == 12  # fewer rows than asked: take all


def test_compare_and_offline_crosscheck_check(tmp_path):
    collect(tmp_path)
    txs = A.load_jsonl(tmp_path / "tx.jsonl")
    x = [
        {
            "seed": 1,
            "kind": "memo",
            "hash": t["hash"],
            "collected": t,
            "second": dict(t),
            "equal": True,
            "diff": [],
        }
        for t in txs
    ]
    assert X.compare(txs[0], dict(txs[0])) == []
    assert A.check_crosscheck(x, txs, len(txs))[0] is True
    assert A.check_crosscheck(x, txs, 50)[0] is False  # wrong row count
    bad = json.loads(json.dumps(x))
    m = next(r for r in bad if r["collected"]["memo_count"])
    m["second"]["memos"][0]["data_len"] += 1
    assert X.compare(m["collected"], m["second"]) == ["memos"]
    ok, detail = A.check_crosscheck(bad, txs, len(txs))
    assert not ok and "second_differs=1" in detail  # file's own equal flag is ignored
    stale = json.loads(json.dumps(x))
    stale[0]["collected"]["fee"] = 999
    stale[0]["second"]["fee"] = 999
    ok, detail = A.check_crosscheck(stale, txs, len(txs))
    assert not ok and "collected_not_in_tx_jsonl=1" in detail
