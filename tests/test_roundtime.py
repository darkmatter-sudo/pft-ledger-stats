"""Tests for roundtime/ on real two-host records (tests/fixtures/roundtime/{validator,sentry}.ndjson,
a simultaneous 3-minute capture of ledgers 8462991..8463050). Negative cases are derived from the
real records by removing or changing single lines."""

import copy
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "roundtime"))
import analyze_roundtime as an  # noqa: E402
import collect_roundtime as co  # noqa: E402
import lib_roundtime as L  # noqa: E402

FIXD = os.path.join(ROOT, "tests", "fixtures", "roundtime")
FIX_A, FIX_B = os.path.join(FIXD, "validator.ndjson"), os.path.join(FIXD, "sentry.ndjson")
FIRST, LAST = 8462991, 8463050


@pytest.fixture(scope="module")
def ev_a():
    return L.load(FIX_A)


@pytest.fixture(scope="module")
def ev_b():
    return L.load(FIX_B)


def write(path, events):
    with open(path, "w") as fh:
        for e in events:
            fh.write(json.dumps(e, separators=(",", ":"), sort_keys=True) + "\n")
    return str(path)


def without_ledger(events, li):
    return [e for e in events if not (e["ev"] == "ledger" and e["li"] == li)]


# ---------------------------------------------------------------- percentiles / stats
def test_percentile_nearest_rank():
    v = list(range(1, 11))
    assert [L.percentile(v, p) for p in (50, 90, 95, 99, 100)] == [5, 9, 10, 10, 10]
    assert L.percentile([7, 1, 3], 50) == 3  # unsorted input
    assert L.percentile([1, 2, 3, 4], 50) == 2  # rank ceil(0.5 * 4) = 2, not the mean 2.5
    assert L.percentile([4.0], 99) == 4.0
    assert L.percentile([], 50) is None


def test_mean_and_dist():
    d = L.dist([3.0, 1.0, 2.0])
    assert (d["n"], d["min"], d["max"], d["mean"], d["p50"]) == (3, 1.0, 3.0, 2.0, 2.0)
    assert L.dist([]) == {"n": 0}


def test_pearson():
    assert L.pearson([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)
    assert L.pearson([1, 2, 3, 4], [8, 6, 4, 2]) == pytest.approx(-1.0)
    assert L.pearson([1, 2, 3], [1, 3, 2]) == pytest.approx(0.5)
    assert L.pearson([1, 2, 3], [5, 5, 5]) is None
    assert L.pearson([1, 2], [1, 2]) is None


# ---------------------------------------------------------------- interval math (real records)
def test_intervals_from_real_record(ev_a):
    hv = L.host_view(ev_a)
    assert hv["host"] == "validator"
    assert (len(hv["order"]), hv["order"][0], hv["order"][-1]) == (60, FIRST, LAST)
    assert len(hv["intervals"]) == 59 and hv["missing"] == 0
    first = hv["intervals"][0]
    # hand-computed from the two fixture lines of ledgers 8462991/8462992
    assert first["li"] == FIRST + 1
    assert first["dm"] == pytest.approx(683757.917291 - 683754.594286)
    assert first["dct"] == 849250080 - 849250073
    assert hv["runs"] == [list(range(FIRST, LAST + 1))]


def test_interval_never_spans_a_connection(ev_a):
    evs = copy.deepcopy(ev_a)
    for e in evs:
        if e["ev"] == "ledger" and e["li"] > FIRST + 29:
            e["c"] = 2
    hv = L.host_view(evs)
    assert len(hv["intervals"]) == 58
    assert [len(r) for r in hv["runs"]] == [30, 30]


def test_interval_never_spans_a_session(ev_a):
    evs = copy.deepcopy(ev_a)
    for e in evs:
        if e["ev"] == "ledger" and e["li"] > FIRST + 9:
            e["s"] = 2
    assert len(L.host_view(evs)["intervals"]) == 58


def test_missing_ledger_splits_run(ev_a):
    hv = L.host_view(without_ledger(ev_a, FIRST + 20))
    assert hv["missing"] == 1
    assert len(hv["intervals"]) == 57
    assert [len(r) for r in hv["runs"]] == [20, 39]


def test_duplicate_ledger_counted_first_wins(ev_a):
    evs = copy.deepcopy(ev_a)
    dup = dict(next(e for e in evs if e["ev"] == "ledger" and e["li"] == FIRST + 5), m=1.0)
    evs.append(dup)
    hv = L.host_view(evs)
    assert hv["counts"]["dup"] == 1
    assert hv["ledgers"][FIRST + 5]["m"] != 1.0


# ---------------------------------------------------------------- lc association
def test_lc_association_real(ev_a, ev_b):
    a, b = L.host_view(ev_a), L.host_view(ev_b)
    assert (a["counts"]["lc"], a["counts"]["lc_assoc"]) == (60, 58)
    assert (b["counts"]["lc"], b["counts"]["lc_assoc"]) == (60, 60)
    # the two real samples where ledger_closed still showed the previous ledger are not used
    assert 8463038 not in a["lc"] and 8463039 not in a["lc"]


def test_lc_assoc_flag_alone_not_trusted(ev_a):
    evs = copy.deepcopy(ev_a)
    for e in evs:
        if e["ev"] == "lc" and e["after"] == FIRST + 3:
            e["lcl"] = e["after"] - 1  # flag says true, indices disagree
    assert FIRST + 3 not in L.host_view(evs)["lc"]


# ---------------------------------------------------------------- slow-round thresholds
def synth(dms, conv=None):
    """Host view from synthetic arrival gaps (one session/connection)."""
    evs = [{"ev": "session", "host": "x", "s": 1}, {"ev": "conn", "s": 1, "c": 1, "res": 10}]
    m, ct = 100.0, 1000
    for i, d in enumerate([0.0, *dms]):
        m += d
        ct += 1
        evs.append(
            {"ev": "ledger", "s": 1, "c": 1, "li": 10 + i, "lh": "AA", "ct": ct, "txn": i, "t": m, "m": m}
        )
        if conv is not None:
            evs.append(
                {
                    "ev": "lc",
                    "after": 10 + i,
                    "lcl": 10 + i,
                    "assoc": True,
                    "conv": conv[i],
                    "prop": 20 + i,
                    "q": 17,
                }
            )
    return L.host_view(evs)


def test_slow_threshold_is_factor_times_median():
    hv = synth([3.0, 3.0, 3.0, 4.5, 4.25, 9.0, 3.0])
    sl = L.slow_rounds(hv)
    assert sl["threshold_s"] == pytest.approx(4.5)
    assert [i["dm"] for i in sl["slow"]] == [4.5, 9.0]  # >= threshold, 4.25 is not slow


def test_slow_absolute_threshold_counts():
    sl = L.slow_rounds(synth([3.0, 4.0, 5.9, 6.0, 10.0, 12.0]))
    assert sl["abs"] == {"4": 5, "6": 3, "10": 2}


def test_correlations_and_slow_means():
    hv = synth([3.0, 3.0, 9.0, 3.0], conv=[2.0, 2.0, 2.0, 5.0, 2.0])
    sl = L.slow_rounds(hv)
    c = L.correlations(hv, {i["li"] for i in sl["slow"]})
    assert c["n"] == 4
    assert c["slow_n"] == 1 and c["slow_mean_conv"] == 5.0 and c["rest_mean_conv"] == 2.0
    assert c["r_dm_conv"] == pytest.approx(1.0)


# ---------------------------------------------------------------- mean-span tolerance
def test_span_real_within_tolerance(ev_a, ev_b):
    for evs in (ev_a, ev_b):
        (c,) = L.span_checks(L.host_view(evs))
        assert c["ok"] and c["tol_s"] == 12.0 and c["intervals"] == 59
        assert abs(c["diff_s"]) < 2


def test_span_tolerance_boundary(ev_a):
    hv = L.host_view(ev_a)
    (c,) = L.span_checks(hv)
    last = hv["ledgers"][LAST]
    for extra, ok in ((0.0, True), (12.0 - c["diff_s"] - 1e-6, True), (12.0 - c["diff_s"] + 0.01, False)):
        evs = copy.deepcopy(ev_a)
        for e in evs:
            if e["ev"] == "ledger" and e["li"] == LAST:
                e["m"] = last["m"] + extra
        (c2,) = L.span_checks(L.host_view(evs))
        assert c2["ok"] is ok, extra


def test_span_negative_diff_fails(ev_a):
    evs = copy.deepcopy(ev_a)
    for e in evs:
        if e["ev"] == "ledger" and e["li"] == LAST:
            e["ct"] += 20  # close_time runs 20 s ahead of the measured arrivals
    (c,) = L.span_checks(L.host_view(evs))
    assert not c["ok"] and c["diff_s"] < -12


def test_span_uses_connection_resolution(ev_a):
    evs = copy.deepcopy(ev_a)
    for e in evs:
        if e["ev"] == "conn":
            e["res"] = 30
    (c,) = L.span_checks(L.host_view(evs))
    assert c["tol_s"] == 32.0


# ---------------------------------------------------------------- cross-host
def test_cross_real(ev_a, ev_b):
    x = L.cross(L.host_view(ev_a), L.host_view(ev_b))
    assert (x["both"], x["only_a"], x["only_b"], x["overlap"]) == (60, 0, 0, [FIRST, LAST])
    assert x["mismatch"] == []
    a = {e["li"]: e for e in ev_a if e["ev"] == "ledger"}
    b = {e["li"]: e for e in ev_b if e["ev"] == "ledger"}
    want = sorted(b[li]["t"] - a[li]["t"] for li in a)
    assert x["delta"]["min"] == pytest.approx(want[0]) and x["delta"]["max"] == pytest.approx(want[-1])
    assert x["delta"]["p50"] == pytest.approx(want[29])  # nearest rank 30 of 60


def test_cross_only_one_outside_overlap(ev_a, ev_b):
    b = L.host_view([e for e in ev_b if not (e["ev"] == "ledger" and e["li"] < FIRST + 5)])
    x = L.cross(L.host_view(ev_a), b)
    assert x["overlap"] == [FIRST + 5, LAST] and x["overlap_ledgers"] == 55
    assert x["only_a"] == 5 and x["only_a_in_overlap"] == [] and x["neither_in_overlap"] == []


def test_cross_hash_mismatch(ev_a, ev_b):
    evs = copy.deepcopy(ev_b)
    for e in evs:
        if e["ev"] == "ledger" and e["li"] == FIRST + 7:
            e["lh"] = "0" * 64
    x = L.cross(L.host_view(ev_a), L.host_view(evs))
    assert x["mismatch"] == [FIRST + 7]


def test_cross_hash_compare_case_insensitive(ev_a, ev_b):
    evs = copy.deepcopy(ev_b)
    for e in evs:
        if e["ev"] == "ledger":
            e["lh"] = e["lh"].lower()
    assert L.cross(L.host_view(ev_a), L.host_view(evs))["mismatch"] == []


def test_cross_only_one_and_neither(ev_a, ev_b):
    a = L.host_view(without_ledger(without_ledger(ev_a, FIRST + 10), FIRST + 30))
    b = L.host_view(without_ledger(ev_b, FIRST + 30))
    x = L.cross(a, b)
    assert x["only_b_in_overlap"] == [FIRST + 10]
    assert x["only_a_in_overlap"] == []
    assert x["neither_in_overlap"] == [FIRST + 30]
    assert (x["both"], x["only_a"], x["only_b"]) == (58, 0, 1)


# ---------------------------------------------------------------- report
def run_an(tmp_path, a, b, name="r"):
    d = tmp_path / name
    d.mkdir()
    rc = an.main(["--a", a, "--b", b, "--report", str(d / "REPORT.md"), "--json", str(d / "results.json")])
    return rc, (d / "REPORT.md").read_text(), json.loads((d / "results.json").read_text())


def test_report_real_pass(tmp_path):
    rc, text, res = run_an(tmp_path, FIX_A, FIX_B)
    assert rc == 0 and "- RESULT: PASS" in text
    assert "- both hosts: 60; only validator: 0; only sentry: 0" in text
    assert "- ledgers compared: 60; hash disagreements: 0" in text
    assert "- validator gaps: none" in text
    assert res["problems"] == []


def test_report_hash_mismatch_fails(tmp_path, ev_b):
    evs = copy.deepcopy(ev_b)
    for e in evs:
        if e["ev"] == "ledger" and e["li"] == FIRST + 7:
            e["lh"] = "F" * 64
    rc, text, _ = run_an(tmp_path, FIX_A, write(tmp_path / "sentry.ndjson", evs))
    assert rc == 1
    assert f"- DISAGREE ledger {FIRST + 7}" in text and "- RESULT: FAIL" in text


def test_report_span_failure_fails(tmp_path, ev_a):
    evs = copy.deepcopy(ev_a)
    for e in evs:
        if e["ev"] == "ledger" and e["li"] == LAST:
            e["m"] += 30
    rc, text, _ = run_an(tmp_path, write(tmp_path / "validator.ndjson", evs), FIX_B)
    assert rc == 1 and "outside the mean-span tolerance" in text and "| NO |" in text


def test_report_empty_record_fails(tmp_path, ev_a):
    evs = [e for e in ev_a if e["ev"] != "ledger"]
    rc, text, _ = run_an(tmp_path, write(tmp_path / "validator.ndjson", evs), FIX_B)
    assert rc == 1 and "validator: no ledgers" in text


def test_report_lists_gaps(tmp_path, ev_a):
    evs = without_ledger(copy.deepcopy(ev_a), FIRST + 20)
    evs.insert(
        3,
        {
            "ev": "gap",
            "s": 1,
            "from": FIRST + 20,
            "to": FIRST + 20,
            "count": 1,
            "reason": "stream_skip",
            "t": 0,
        },
    )
    _, text, _ = run_an(tmp_path, write(tmp_path / "validator.ndjson", evs), FIX_B)
    assert "- validator gaps stream_skip: 1 range(s), 1 ledger(s)" in text
    assert "missing inside range 1" in text
    assert "only sentry 1" in text


def test_report_byte_identical_and_isolated(tmp_path):
    """Two runs, the second one as `python3 -I` in another directory: identical bytes."""
    _, t1, _ = run_an(tmp_path, FIX_A, FIX_B, "one")
    d = tmp_path / "two"
    d.mkdir()
    p = subprocess.run(
        [
            sys.executable,
            "-I",
            os.path.join(ROOT, "roundtime", "analyze_roundtime.py"),
            "--a",
            FIX_A,
            "--b",
            FIX_B,
            "--report",
            str(d / "REPORT.md"),
            "--json",
            str(d / "results.json"),
        ],
        cwd=str(d),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert p.returncode == 0, p.stderr
    assert (d / "REPORT.md").read_text() == t1
    assert (d / "results.json").read_bytes() == (tmp_path / "one" / "results.json").read_bytes()


def test_report_names_inputs_by_basename(tmp_path):
    _, text, _ = run_an(tmp_path, FIX_A, FIX_B)
    assert FIXD not in text and "| validator | validator.ndjson |" in text


# ---------------------------------------------------------------- collector (no network)
def test_drop_torn_tail(tmp_path):
    p = tmp_path / "record.ndjson"
    p.write_bytes(b'{"ev":"a"}\n{"ev":"b"}\n{"ev":"tor')
    assert co.drop_torn_tail(str(p)) == 10
    assert p.read_bytes() == b'{"ev":"a"}\n{"ev":"b"}\n'
    assert co.drop_torn_tail(str(p)) == 0


def test_scan_keeps_first_window_end(tmp_path):
    p = tmp_path / "record.ndjson"
    write(
        p,
        [
            {"ev": "session", "end": 111.0},
            {"ev": "ledger", "li": 7},
            {"ev": "session", "end": 999.0},
            {"ev": "ledger", "li": 9},
        ],
    )
    assert co.scan(str(p)) == (2, 111.0, 9)
    assert co.scan(str(tmp_path / "none")) == (0, None, None)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_limiter_one_request_per_second():
    clk = FakeClock()
    lim = co.Limiter(clock=clk)
    assert lim.wait_s() == 0.0
    lim.mark()
    clk.now = 0.4
    assert lim.wait_s() == pytest.approx(0.6)
    clk.now = 1.0
    assert lim.wait_s() == 0.0


class FakeRecorder(co.Recorder):
    """Recorder with a scripted socket: poll() advances a fake clock, answers come from `answers`."""

    def __init__(self, tmp_path, answers):
        super().__init__(str(tmp_path), "t", 1, "ws://x/", None)
        self.clk = FakeClock()
        self.lim = co.Limiter(clock=self.clk)
        self.sent, self.out, self.answers = [], [], answers
        self.s, self.c, self.c_seen, self.jump, self.skipped = 1, 1, True, "reconnect", 0
        self.ws = self
        self.done = set()
        self.resumed = False

    def open_ws(self):
        return self

    def emit(self, obj):
        self.out.append(obj)

    def log(self, msg):
        pass

    def send(self, text):
        self.sent.append((self.clk.now, json.loads(text)))

    def poll(self, timeout):
        if self.sent and self.sent[-1][1]["id"] not in self.done:
            rid = self.sent[-1][1]["id"]
            self.done.add(rid)
            return {"id": rid, "status": "success", "result": self.answers[self.sent[-1][1]["command"]]}, 0, 0
        self.clk.now += max(0.0, timeout)
        return None


def lc_answers(after, lcl):
    return {
        "server_info": {
            "info": {
                "last_close": {"converge_time_s": 2.5, "proposers": 24},
                "validation_quorum": 17,
                "server_state": "full",
                "validated_ledger": {"seq": after},
            }
        },
        "ledger_closed": {"ledger_index": lcl, "ledger_hash": "AB"},
    }


def test_requests_spaced_and_allowlisted(tmp_path):
    r = FakeRecorder(tmp_path, lc_answers(5, 5))
    for _ in range(4):
        r.request("server_info")
    times = [t for t, _ in r.sent]
    assert all(b - a >= co.MIN_GAP_S for a, b in zip(times, times[1:], strict=False))
    with pytest.raises(ValueError):
        r.request("submit")
    with pytest.raises(ValueError):
        r.request("stop")
    assert len(r.sent) == 4


def test_sample_associates_only_same_ledger(tmp_path):
    for lcl, assoc in ((5, True), (4, False)):
        r = FakeRecorder(tmp_path, lc_answers(5, lcl))
        r.want = 5
        r.sample()
        (o,) = [e for e in r.out if e["ev"] == "lc"]
        assert (o["after"], o["lcl"], o["assoc"], o["conv"], o["q"]) == (5, lcl, assoc, 2.5, 17)
        assert [c["command"] for _, c in r.sent] == ["server_info", "ledger_closed"]


def ledger_msg(li):
    return {
        "type": "ledgerClosed",
        "ledger_index": li,
        "ledger_hash": "AA",
        "ledger_time": 1000 + li,
        "txn_count": 0,
    }


def test_stream_gap_labels(tmp_path):
    r = FakeRecorder(tmp_path, {})
    r.prev_li = 10
    r.on_message(ledger_msg(11), 1.0, 1.0)
    r.on_message(ledger_msg(14), 2.0, 2.0)  # same connection: stream_skip
    r.on_message(ledger_msg(14), 3.0, 3.0)  # duplicate: dropped
    r.on_message(ledger_msg(12), 3.0, 3.0)  # older: dropped
    r.c_seen, r.jump = False, "reconnect"
    r.on_message(ledger_msg(17), 4.0, 4.0)
    r.c_seen, r.jump = False, "restart"
    r.on_message(ledger_msg(20), 5.0, 5.0)
    gaps = [(g["from"], g["to"], g["count"], g["reason"]) for g in r.out if g["ev"] == "gap"]
    assert gaps == [(12, 13, 2, "stream_skip"), (15, 16, 2, "reconnect"), (18, 19, 2, "restart")]
    assert [e["li"] for e in r.out if e["ev"] == "ledger"] == [11, 14, 17, 20]


def test_newer_ledger_supersedes_pending_sample(tmp_path):
    r = FakeRecorder(tmp_path, {})
    r.prev_li = 10
    r.on_message(ledger_msg(11), 1.0, 1.0)
    r.on_message(ledger_msg(12), 2.0, 2.0)
    assert r.want == 12 and r.skipped == 1


def test_connect_labels_restart_then_reconnect(tmp_path):
    answers = {"ledger": {"ledger": {"close_time_resolution": 10}}, "subscribe": {"ledger_index": 42}}
    r = FakeRecorder(tmp_path, answers)
    r.c, r.resumed = 0, True
    r.connect()
    assert (r.c, r.jump, r.c_seen) == (1, "restart", False)
    r.connect()
    assert (r.c, r.jump) == (2, "reconnect")
    conns = [(e["c"], e["res"], e["sub_li"]) for e in r.out if e["ev"] == "conn"]
    assert conns == [(1, 10, 42), (2, 10, 42)]
    assert [c["command"] for _, c in r.sent] == ["ledger", "subscribe", "ledger", "subscribe"]
    r2 = FakeRecorder(tmp_path, answers)
    r2.c, r2.resumed = 0, False
    r2.connect()
    assert r2.jump == "reconnect"


def test_collector_cli_refuses_bad_hours(tmp_path):
    p = subprocess.run(
        [
            sys.executable,
            "-I",
            os.path.join(ROOT, "roundtime", "collect_roundtime.py"),
            "record",
            "--out",
            str(tmp_path),
            "--host",
            "x",
            "--hours",
            "0",
            "--url",
            "ws://127.0.0.1:9/",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert p.returncode == 2 and "--hours must be > 0" in p.stderr
    assert not (tmp_path / "record.ndjson").exists()
