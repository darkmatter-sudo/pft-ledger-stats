"""Tests for txapi/ (account_tx / tx audit). Offline; hand-built ledgers, metas and pages."""

import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "txapi"))
import lib_txapi as L  # noqa: E402
import reconcile_txapi as R  # noqa: E402
import report_txapi as P  # noqa: E402

FIELDS = {"Account", "Destination", "Owner", "Issuer", "RegularKey"}
A, B, C, D = (L.account_id(bytes([i]) * 20) for i in (1, 2, 3, 4))


def acct_meta(ti, *accts):
    return {
        "TransactionIndex": ti,
        "TransactionResult": "tesSUCCESS",
        "AffectedNodes": [
            {"ModifiedNode": {"LedgerEntryType": "AccountRoot", "FinalFields": {"Account": a}}} for a in accts
        ],
    }


def tx_rec(h, ti, *accts):
    meta = acct_meta(ti, *accts)
    t = {"hash": h, "Account": accts[0], "TransactionType": "Payment", "metaData": meta}
    return t


def make_truth(spec):
    """spec: {ledger_index: [(hash, ti, accounts...)]} -> truth dict with a valid parent chain."""
    truth, prev = {}, "0" * 64
    for li in sorted(spec):
        led = {
            "ledger_index": li,
            "ledger_hash": f"{li:064X}",
            "parent_hash": prev,
            "transactions": [tx_rec(h, ti, *acc) for h, ti, *acc in spec[li]],
        }
        truth[li] = L.truth_ledger(led, FIELDS)
        prev = led["ledger_hash"]
    return truth


SPEC = {10: [("H1", 0, A, B), ("H2", 1, C)], 11: [], 12: [("H3", 0, A), ("H4", 1, B, A)], 13: [("H5", 0, A)]}


def rows_for(truth, account, lo, hi, fwd):
    tidx = L.truth_index(truth)
    out = []
    for li, ti, h in L.expected(truth, account, lo, hi, fwd):
        t = tidx[h][1]
        out.append([h, li, ti, t["tx_sha"], t["meta_sha"], True])
    return out


def pages_of(rows, limit, lo=10, hi=13):
    pages = []
    for i in range(0, max(len(rows), 1), limit):
        chunk = rows[i : i + limit]
        nxt = rows[i + limit] if i + limit < len(rows) else None
        pages.append(
            {"rows": chunk, "marker": {"ledger": nxt[1], "seq": nxt[2]} if nxt else None, "li_min": lo, "li_max": hi}
        )
    return pages


def run(pages, truth, limit=1, fwd=True, account=A, lo=10, hi=13, stop="end"):
    key = ("own", 0, account, limit, fwd)
    f, _ = L.reconcile_run(key, pages, truth, L.truth_index(truth), lo, hi, stop)
    return sorted({x["class"] for x in f}), f


# --- addresses and affected accounts ---------------------------------------------------------------


def test_account_zero_and_one():
    assert L.account_id(bytes(20)) == L.ACCOUNT_ZERO
    assert L.account_id(bytes(19) + b"\1") == "rrrrrrrrrrrrrrrrrrrrBZbvji"


def test_affected_accounts_rules():
    mpt = (5).to_bytes(4, "big").hex() + (bytes([4]) * 20).hex()
    meta = {
        "AffectedNodes": [
            {
                "CreatedNode": {
                    "LedgerEntryType": "Offer",
                    "NewFields": {
                        "Account": A,
                        "TakerPays": "100",
                        "TakerGets": {"currency": "USD", "issuer": B, "value": "1"},
                    },
                }
            },
            {
                "ModifiedNode": {
                    "LedgerEntryType": "RippleState",
                    "FinalFields": {
                        "LowLimit": {"currency": "USD", "issuer": C, "value": "0"},
                        "HighLimit": {"currency": "USD", "issuer": L.ACCOUNT_ZERO, "value": "0"},
                    },
                    "PreviousFields": {"Account": "rPREVIOUSisIGNORED"},
                }
            },
            {"ModifiedNode": {"LedgerEntryType": "AccountRoot", "PreviousFields": {"Account": "rNoFinalFields"}}},
            {"DeletedNode": {"LedgerEntryType": "MPToken", "FinalFields": {"MPTokenIssuanceID": mpt, "Flags": 0}}},
        ]
    }
    assert L.affected_accounts(meta, FIELDS) == sorted({A, B, C, D})


def test_affected_accounts_ignores_non_account_fields():
    meta = {"AffectedNodes": [{"ModifiedNode": {"FinalFields": {"Account": A, "Balance": "1", "Domain": B}}}]}
    assert L.affected_accounts(meta, FIELDS) == [A]


def test_tx_sha_ignores_server_keys_only():
    t = {"Account": A, "Fee": "10"}
    assert L.tx_sha(t) == L.tx_sha(
        {
            **t,
            "hash": "X",
            "ctid": "C",
            "date": 1,
            "inLedger": 2,
            "ledger_index": 2,
            "metaData": {},
            "meta": {},
            "validated": True,
            "warning": "load",
        }
    )
    assert L.tx_sha(t) != L.tx_sha({**t, "Fee": "11"})


def test_meta_sha_drops_only_synthetic_keys():
    m = acct_meta(0, A)
    assert L.meta_sha(m) == L.meta_sha(
        {**m, "nftoken_id": "00", "nftoken_ids": [], "offer_id": "1", "mpt_issuance_id": "2"}
    )
    assert L.meta_sha(m) != L.meta_sha({**m, "delivered_amount": "1"})
    assert L.meta_sha(m) != L.meta_sha({**m, "TransactionResult": "tecPATH_DRY"})


def test_truth_ledger_sorted_by_index():
    tr = make_truth({5: [("Y", 1, A), ("X", 0, B)]})
    assert [t["hash"] for t in tr[5]["txs"]] == ["X", "Y"]


# --- reconcile_run: clean and one control per class ----------------------------------------------


@pytest.mark.parametrize("limit", [1, 2, 7, 200])
@pytest.mark.parametrize("fwd", [True, False])
def test_clean_runs(limit, fwd):
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, fwd)
    assert len(rows) == 4
    assert run(pages_of(rows, limit), truth, limit, fwd) == ([], [])


def test_empty_account_clean():
    truth = make_truth(SPEC)
    assert run(pages_of([], 7), truth, 7, account=D)[0] == []


def test_missing():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)
    cls, f = run(pages_of(rows[:1] + rows[2:], 200), truth, 200)
    assert cls == ["MISSING"] and f[0]["detail"] == rows[1][0]


def test_extra_not_affected_and_not_in_truth():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)
    h2 = rows_for(truth, C, 10, 13, True)[0]
    cls, f = run(pages_of(rows[:1] + [h2] + rows[1:], 200), truth, 200)
    assert cls == ["EXTRA"] and "account not affected" in f[0]["detail"]
    ghost = ["GHOST", 12, 5, "x", "y", True]
    cls, f = run(pages_of(rows[:3] + [ghost] + rows[3:], 200), truth, 200)
    assert cls == ["EXTRA"] and "not in truth" in f[0]["detail"]


def test_duplicate():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)
    cls, _ = run(pages_of(rows[:2] + rows[1:], 2), truth, 2)
    assert "DUPLICATE" in cls and "MISSING" not in cls


@pytest.mark.parametrize("fwd", [True, False])
def test_order(fwd):
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, fwd)
    rows[1], rows[2] = rows[2], rows[1]
    cls, _ = run(pages_of(rows, 200), truth, 200, fwd)
    assert cls == ["ORDER"]


def test_marker_page_too_long():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)
    cls, f = run(pages_of(rows, 200), truth, 1)
    assert cls == ["MARKER"] and "> limit 1" in f[0]["detail"]


def test_marker_mismatch_and_repeat():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)
    pages = pages_of(rows, 1)
    pages[0]["marker"] = {"ledger": 13, "seq": 0}
    cls, f = run(pages, truth, 1)
    assert cls == ["MARKER"] and any("!= next row" in x["detail"] for x in f)
    pages = pages_of(rows, 1)
    pages[1]["marker"] = pages[0]["marker"]
    assert any("repeats marker" in x["detail"] for x in run(pages, truth, 1)[1])


def test_marker_short_page_and_open_marker():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)
    pages = pages_of(rows, 7)
    pages[0]["marker"] = {"ledger": 99, "seq": 0}
    cls, f = run(pages, truth, 7)
    assert cls == ["MARKER"]
    assert {"short" in x["detail"] for x in f} == {True} or any("open marker" in x["detail"] for x in f)
    assert any("open marker" in x["detail"] for x in f)


def test_marker_error_page():
    truth = make_truth(SPEC)
    cls, f = run([{"rows": [], "error": "lgrNotFound"}], truth, 7)
    assert "MARKER" in cls and "MISSING" in cls


def test_meta_mismatch():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)
    rows[2][4] = "deadbeef"
    cls, f = run(pages_of(rows, 200), truth, 200)
    assert cls == ["META"] and f[0]["detail"].endswith("meta")
    rows = rows_for(truth, A, 10, 13, True)
    rows[0][5] = False
    assert run(pages_of(rows, 200), truth, 200)[1][0]["detail"].endswith("validated")


def test_range_below_min_aggregated_and_echo():
    truth = make_truth(SPEC)
    pages = pages_of(rows_for(truth, A, 10, 13, True), 200, lo=12, hi=13)
    cls, f = run(pages, truth, 200, lo=12, hi=13)
    assert cls == ["RANGE"] and f[0]["detail"] == "1 rows below ledger_index_min 12 (lowest 10)"
    pages = pages_of(rows_for(truth, A, 12, 13, True), 200, lo=12, hi=99)
    cls, f = run(pages, truth, 200, lo=12, hi=13)
    assert cls == ["RANGE"] and "echoed" in f[0]["detail"]


def test_range_above_max():
    truth = make_truth(SPEC)
    pages = pages_of(rows_for(truth, A, 10, 13, True), 200, lo=10, hi=12)
    cls, f = run(pages, truth, 200, lo=10, hi=12)
    assert cls == ["RANGE"] and f[0]["detail"] == "1 rows above ledger_index_max 12"


def test_forward_probe_then_restart_is_not_duplicate():
    """Forward run: probe page from older history (seq false), then a restart at the first in-range row."""
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, True)  # H1@10, H3@12, H4@12, H5@13
    probe = {"rows": rows[:2], "marker": {"ledger": 12, "seq": 1}, "li_min": 12, "li_max": 13, "seq": False}
    seq = pages_of(rows[1:], 2, lo=12, hi=13)
    cls, f = run([probe] + seq, truth, 2, lo=12, hi=13)
    assert cls == ["RANGE"] and "1 rows below" in f[0]["detail"]
    # the same probe counted as a sequence page would duplicate H3
    probe["seq"] = True
    assert "DUPLICATE" in run([probe] + seq, truth, 2, lo=12, hi=13)[0]


def test_backward_cut_below_min_is_not_open_marker():
    truth = make_truth(SPEC)
    rows = rows_for(truth, A, 10, 13, False)  # H5@13, H4@12, H3@12, H1@10
    pages = pages_of(rows[:4], 2, lo=12, hi=13)  # page 2 holds H3@12 and H1@10 -> cut there
    pages = pages[:2]
    pages[1]["marker"] = {"ledger": 9, "seq": 0}
    cls, f = run(pages, truth, 2, fwd=False, lo=12, hi=13, stop="below_min")
    assert cls == ["RANGE"]
    cls, f = run(pages, truth, 2, fwd=False, lo=12, hi=13, stop="guard")
    assert "MARKER" in cls and any("open marker" in x["detail"] for x in f)


# --- lookups -------------------------------------------------------------------------------------


def test_lookup_clean_error_meta():
    truth = make_truth(SPEC)
    tidx = L.truth_index(truth)
    t = tidx["H3"][1]
    rec = {
        "hash": "H3",
        "ledger_index": 12,
        "ti": 0,
        "tx_sha": t["tx_sha"],
        "meta_sha": t["meta_sha"],
        "validated": True,
    }
    assert L.reconcile_lookup(rec, tidx) == []
    assert L.reconcile_lookup({"hash": "H3", "error": "txnNotFound"}, tidx)[0][0] == "MISSING"
    assert L.reconcile_lookup({**rec, "ledger_index": 13}, tidx)[0] == ("META", "H3 differs: ledger_index")


def test_lookup_load_warning_is_not_meta():
    # run live-1: own-node `tx` results carried "warning": "load" next to the tx fields (48/240 lookups)
    t = {"Account": A, "Fee": "10", "TransactionType": "Payment"}
    truth = {"tx_sha": L.tx_sha(t), "meta_sha": L.meta_sha({}), "ledger_index": 12, "ti": 0}
    rec = {"hash": "H", "ledger_index": 12, "ti": 0, "validated": True, "meta_sha": L.meta_sha({})}
    assert L.reconcile_lookup({**rec, "tx_sha": L.tx_sha({**t, "warning": "load"})}, {"H": (12, truth)}) == []


# --- I/O, RPC client -----------------------------------------------------------------------------


def test_jsonl_repairs_torn_tail(tmp_path):
    p = tmp_path / "x.jsonl"
    p.write_text('{"a":1}\n{"a":', encoding="utf-8")
    w = L.Jsonl(str(p))
    w.write({"a": 2})
    w.close()
    assert L.read_jsonl(str(p)) == [{"a": 1}, {"a": 2}]


class StubRpc(L.Rpc):
    def __init__(self, answers, **kw):
        super().__init__(
            "stub",
            "http://stub.invalid",
            rate=1e9,
            cap=kw.pop("cap", 100),
            log=lambda m: None,
            sleep=lambda s: None,
            **kw,
        )
        self.answers = list(answers)

    def _post(self, body):
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def test_rpc_retries_count_and_cap():
    r = StubRpc([OSError("x"), {"result": {"status": "error", "error": "slowDown"}}, {"result": {"ok": 1}}])
    assert r.call("tx", {}) == {"ok": 1}
    assert r.counts() == {"requests": 3, "by_method": {"tx": 3}, "retries": {"tx": 2}}
    r = StubRpc([{"result": {"status": "error", "error": "txnNotFound"}}])
    assert r.call("tx", {})["error"] == "txnNotFound" and r.n == 1  # final errors are not retried
    r = StubRpc([{"result": {}}] * 5, cap=2)
    r.call("tx", {})
    r.call("tx", {})
    with pytest.raises(L.CapReached):
        r.call("tx", {})
    assert r.n == 2


# --- whole-directory reconcile, negative mode, report --------------------------------------------


def write_dir(d, truth, accounts, segs, drop=None):
    plan = {
        "seed": "t",
        "window": [min(truth), max(truth)],
        "segments": segs,
        "limits": [1, 7, 200],
        "lookups_per_segment": 2,
        "accounts": [{"account": a, "stratum": "active-before"} for a in accounts],
        "servers": {"own": {"rate": 5, "cap": 100}, "public": {"url": "u", "rate": 1, "cap": 100}},
        "plan_requests": {"requests": 3, "by_method": {"ledger": 3}, "retries": {}},
    }
    (d / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (d / "truth.jsonl").write_text("".join(L.canon(truth[li]) + "\n" for li in sorted(truth)), encoding="utf-8")
    lines, segl = [], []
    for srv in ("own", "public"):
        for i, (lo, hi) in enumerate(segs):
            segl.append(
                {"server": srv, "seg": i, "range": [lo, hi], "complete": [1, 99], "state": "full", "inside": True}
            )
            for a in accounts:
                for lim in (1, 7, 200):
                    for fwd in (True, False):
                        if drop == (srv, i, a, lim, fwd):
                            continue
                        base = {"server": srv, "seg": i, "account": a, "limit": lim, "fwd": fwd, "attempt": 0}
                        lines.append({**base, "kind": "start"})
                        for n, p in enumerate(pages_of(rows_for(truth, a, lo, hi, fwd), lim, lo, hi)):
                            lines.append({**base, "kind": "page", "page": n, **p})
                        lines.append({**base, "kind": "done"})
    (d / "pages.jsonl").write_text("".join(L.canon(x) + "\n" for x in lines), encoding="utf-8")
    (d / "segments.jsonl").write_text("".join(L.canon(x) + "\n" for x in segl), encoding="utf-8")
    (d / "lookups.jsonl").write_text("", encoding="utf-8")
    (d / "requests.json").write_text(
        json.dumps(
            {
                "own": {"requests": 1, "by_method": {}, "retries": {}},
                "public": {"requests": 1, "by_method": {}, "retries": {}},
            }
        ),
        encoding="utf-8",
    )


def test_directory_clean_negative_and_report(tmp_path, capsys):
    truth = make_truth(SPEC)
    write_dir(tmp_path, truth, [A, B, D], [[10, 11], [12, 13]])
    assert R.main([str(tmp_path), "--json", str(tmp_path / "r.json")]) == 0
    s = json.loads((tmp_path / "r.json").read_text())
    assert s["totals"] == {} and s["input_errors"] == []
    assert s["truth"]["sampled_pairs"] == 6  # A: H1 H3 H4 H5, B: H1 H4
    assert R.main([str(tmp_path), "--negative"]) == 0
    out = capsys.readouterr().out
    assert "NEGATIVE RESULT 3/3" in out and out.count("NEGATIVE PASS") == 3
    P.main([str(tmp_path), "--out", str(tmp_path / "a.md"), "--name", "t"])
    P.main([str(tmp_path), "--out", str(tmp_path / "b.md"), "--name", "t"])
    assert (tmp_path / "a.md").read_bytes() == (tmp_path / "b.md").read_bytes()


def test_negative_fails_when_detection_is_broken(tmp_path, monkeypatch, capsys):
    truth = make_truth(SPEC)
    write_dir(tmp_path, truth, [A], [[10, 13]])
    real = L.reconcile_run
    calls = []

    def blind(*a):
        calls.append(1)
        f, st = real(*a)
        return (f if len(calls) == 1 else []), st

    monkeypatch.setattr(L, "reconcile_run", blind)
    assert R.main([str(tmp_path), "--negative"]) == 1
    assert "NEGATIVE RESULT 0/3" in capsys.readouterr().out


def test_integrity_errors(tmp_path):
    truth = make_truth(SPEC)
    write_dir(tmp_path, truth, [A], [[10, 13]], drop=("public", 0, A, 7, False))
    plan, tr, complete, starts, lookups, segs, req = R.load(str(tmp_path))
    errs = R.integrity(plan, tr, complete, starts, segs)
    assert len(errs) == 1 and errs[0].startswith("INCOMPLETE paging runs: 1")
    del tr[11]
    tr[12]["parent_hash"] = "X"
    segs[0]["inside"] = False
    errs = R.integrity(plan, tr, complete, starts, segs)
    assert any(e.startswith("truth gap") for e in errs) and any("outside" in e for e in errs)
    tr2 = make_truth(SPEC)
    tr2[12]["parent_hash"] = "X"
    assert any("parent chain broken at 12" in e for e in R.integrity(plan, tr2, complete, starts, segs))
    assert R.main([str(tmp_path)]) == 1
