"""exitattr tests: counter runs/events/reconcile, controls, bracket, classifier (synthetic I/O stall control,
shuffled-time control), log parsing and redaction, and the committed dataset (offline)."""

import copy
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import analyze_exitattr as A  # noqa: E402
import collect_exitattr as C  # noqa: E402
import lib_exitattr as L  # noqa: E402

DATA = os.path.join(os.path.dirname(HERE), "data")
T = 1_796_000_000 - (1_796_000_000 % 60) + 30  # a scrape time


# ---------- counter runs, events, reconciliation ----------


def test_runs_split_on_value_and_gap():
    s = [(0, 1), (15, 1), (30, 2), (45, 2), (200, 2), (215, 0)]
    assert L.runs_from_samples(s) == [[0, 15, 1, 2], [30, 45, 2, 2], [200, 200, 2, 1], [215, 215, 0, 1]]


def test_events_increment_reset_multi_gap():
    runs = [[0, 100, 2, 7], [115, 300, 3, 13], [315, 400, 0, 6], [415, 500, 2, 7], [600, 700, 3, 7]]
    ev, resets, gaps = L.events_from_runs("postfiatd", runs)
    assert [e["t_obs"] for e in ev] == [115, 415, 415, 600]
    assert [e["multi"] for e in ev] == [1, 2, 2, 1]
    assert resets == [{"container": "postfiatd", "t": 315, "before": 3, "after": 0}]
    assert gaps == [{"container": "postfiatd", "from": 500, "to": 600}]
    assert ev[-1]["across_gap"] is True and ev[0]["across_gap"] is False
    assert len({e["id"] for e in ev}) == len(ev)


def test_reset_counts_exits_made_before_first_sample():
    ev, resets, _ = L.events_from_runs("postfiatd", [[0, 10, 5, 1], [25, 30, 1, 1]])
    assert len(resets) == 1 and len(ev) == 1 and ev[0]["after_reset"] is True


def test_reconcile_ok_and_mismatch():
    runs = [[0, 100, 2, 7], [115, 300, 3, 13], [315, 400, 0, 6], [415, 500, 2, 7]]
    ev, _, _ = L.events_from_runs("postfiatd", runs)
    r = L.reconcile("postfiatd", runs, ev)
    assert r["ok"] and r["increments"] == 3 and r["segments"] == [(2, 3), (0, 2)]
    assert not L.reconcile("postfiatd", runs, ev[:-1])["ok"]


# ---------- controls ----------


def _runs_for_controls():
    w0, w1 = 0, 14 * 86400
    runs = {
        "postfiatd": [[w0, 5 * 86400, 0, 1], [5 * 86400 + 15, w1, 1, 1]],
        "postfiatd-sentry": [[w0, w1, 0, 1]],
    }
    ev, _, _ = L.events_from_runs("postfiatd", runs["postfiatd"])
    return runs, ev, w0, w1


def test_controls_deterministic_and_constrained():
    runs, ev, w0, w1 = _runs_for_controls()
    a = L.all_controls(runs, ev, [], [], w0, w1)
    b = L.all_controls(runs, ev, [], [], w0, w1)
    assert a == b and len(a) == L.CONTROLS_PER_EVENT
    ts = sorted(c["t_obs"] for c in a)
    assert all(y - x >= L.CONTROL_SPACING_S for x, y in zip(ts, ts[1:], strict=False))
    assert all(abs(c["t_obs"] - ev[0]["t_obs"]) >= L.CONTROL_QUIET_S for c in a)
    for c in a:  # whole slice inside one constant run
        assert any(
            r[0] <= c["t_obs"] - L.SLICE_BEFORE and c["t_obs"] + L.SLICE_AFTER <= r[1]
            for r in runs["postfiatd"]
        )


def test_controls_change_with_seed(monkeypatch):
    runs, ev, w0, w1 = _runs_for_controls()
    a = L.all_controls(runs, ev, [], [], w0, w1)
    monkeypatch.setattr(L, "SEED", "other-seed")
    assert L.all_controls(runs, ev, [], [], w0, w1) != a


# ---------- synthetic slices ----------


def synth(t=T, exit_at=None, io_stall_s=0.0, cpu_stall_s=0.0, peers=22, peer_dip=0, container="postfiatd"):
    """A slice shaped like a collected one: 15 s steps, statewatch run at :15, resources run at :20."""
    steps = list(range(t - L.SLICE_BEFORE, t + L.SLICE_AFTER + 1, 15))
    ser = {}

    def put(k, ts, v):
        ser.setdefault(k, []).append([ts, v])

    exits = 0
    for ts in steps:
        sw = ts - ((ts - 15) % 60) - 1  # last statewatch run (second 15) visible, rounded scrape offsets
        rs = ts - ((ts - 20) % 60) - 1
        if exit_at is not None and sw >= exit_at:
            exits = 1
        put(A.SW_TS, ts, sw)
        put(A.RS_TS, ts, rs)
        put("pft_statewatch_full_exits_total", ts, exits)
        for st in ("connected", "disconnected", "syncing", "tracking"):
            put(
                "pft_statewatch_state_duration_seconds_total:" + st,
                ts,
                2.0 * exits if st == "syncing" else 1.0,
            )
        in_dip = peer_dip and t - 60 <= ts <= t + 30
        put("pft_statewatch_peers", ts, peers - peer_dip if in_dip else peers)
        put("pft_statewatch_peer_disconnects_total", ts, 100)
        put("pft_statewatch_io_latency_ms", ts, 1)
        put("pft_statewatch_node_uptime_seconds", ts, 10_000 + ts - steps[0])
        after = exit_at is not None and rs >= exit_at
        put(
            "pft_resources_pressure_stall_seconds_total:io:full",
            ts,
            rs * 0.005 + (io_stall_s if after else 0),
        )
        put(
            "pft_resources_pressure_stall_seconds_total:io:some",
            ts,
            rs * 0.006 + (io_stall_s if after else 0),
        )
        put(
            "pft_resources_pressure_stall_seconds_total:cpu:some",
            ts,
            rs * 0.1 + (cpu_stall_s if after else 0),
        )
        put("pft_resources_pressure_stall_seconds_total:cpu:full", ts, rs * 0.05)
        put("pft_resources_pressure_stall_seconds_total:memory:some", ts, 0)
        put("pft_resources_cpu_usage_seconds_total", ts, rs * 0.6)
        put("pft_resources_cpu_throttled_periods_total", ts, 0)
    return {"id": "x", "container": container, "series": ser}


def flat_thr():
    return {c: {k: {"thr": v} for k, v in A.FLOOR.items()} for c in L.NODES}


def win(t=T, container="postfiatd", wid="x"):
    return {"id": wid, "container": container, "t_obs": t}


def test_bracket_reads_the_scrape_at_t_one_step_later():
    sl = synth(exit_at=T - 40)
    lo, hi = A.bracket(sl, T)
    assert hi > lo and hi - lo == 60
    f = A.features(win(), sl, None)
    assert f["exit_in_bracket"] is True and f["notfull_s"] == 2.0


def test_synthetic_io_stall_is_classified_io_stall():
    f = A.features(win(), synth(exit_at=T - 40, io_stall_s=9.0), None)
    cls, fired, reason = A.classify(f, flat_thr(), [f])
    assert cls == "io-stall" and reason is None and f["io_full_frac"] >= A.FLOOR["io_full_frac"]


def test_synthetic_io_stall_control_without_stall_is_unattributed():
    f = A.features(win(), synth(exit_at=T - 40, io_stall_s=0.0), None)
    cls, fired, reason = A.classify(f, flat_thr(), [f])
    assert cls == "unattributed" and fired == [] and "io_full_frac=" in reason and "log_missing" in reason


def test_cpu_and_peer_rules():
    f = A.features(win(), synth(exit_at=T - 40, cpu_stall_s=60.0), None)
    assert A.classify(f, flat_thr(), [f])[0] == "cpu-pressure"
    f = A.features(win(), synth(exit_at=T - 40, peer_dip=8), None)
    assert A.classify(f, flat_thr(), [f])[0] == "peer-loss"


def _pair(offset):
    a = A.features(win(wid="a"), synth(exit_at=T - 40), None)
    b = A.features(
        win(T + offset, "postfiatd-sentry", "b"),
        synth(T + offset, exit_at=T + offset - 40, container="postfiatd-sentry"),
        None,
    )
    return a, b


def test_network_wide_needs_the_other_node():
    a, b = _pair(0)
    assert A.classify(a, flat_thr(), [a, b])[0] == "network-wide"
    assert A.classify(a, flat_thr(), [a])[0] == "unattributed"  # same node only: no cross-host
    a, b = _pair(3600)
    assert A.classify(a, flat_thr(), [a, b])[0] == "unattributed"


def test_shuffled_time_control_removes_coincidence():
    """Shifting the other node's exits by random offsets (>= 10 min) must remove every network-wide match."""
    a, b = _pair(0)
    rng = random.Random("shuffle-test")
    for _ in range(200):
        bb = copy.deepcopy(b)
        d = rng.choice([-1, 1]) * rng.randint(600, 86400)
        bb["lo"] += d
        bb["hi"] += d
        assert A.classify(copy.deepcopy(a), flat_thr(), [a, bb])[0] != "network-wide"


def test_thresholds_use_floor_or_control_p95():
    fc = [{"container": "postfiatd", "io_lat_ms": v} for v in range(1, 101)]
    thr = A.thresholds(fc)["postfiatd"]["io_lat_ms"]
    assert thr["p95_controls"] == 96 and thr["thr"] == 96 and thr["floor"] == 50.0
    fc = [{"container": "postfiatd", "io_lat_ms": 1} for _ in range(10)]
    assert A.thresholds(fc)["postfiatd"]["io_lat_ms"]["thr"] == 50.0


# ---------- logs ----------

LOG = [
    "2026-12-09T06:16:30.042847344Z 2026-Dec-09 06:16:30.042 UTC LoadMonitor:WRN Job: Trusted validation run: 4193ms wait: 8ms",
    "2026-12-09T06:16:30.100000000Z 2026-Dec-09 06:16:30.100 UTC SQLiteDatabaseImp:WRN checkoutDb took 68 ms",
    "2026-12-09T06:16:32.345961561Z 2026-Dec-09 06:16:32.305 UTC NetworkOPs:NFO STATE->syncing",
    "2026-12-09T06:16:32.346041560Z 2026-Dec-09 06:16:32.336 UTC LedgerConsensus:NFO Consensus mode change before=observing, after=switchedLedger",
    "2026-12-09T06:16:34.599536865Z 2026-Dec-09 06:16:34.598 UTC NetworkOPs:NFO STATE->full",
]


def test_log_features_exit_signature():
    lo = A.log_ts(LOG[0]) - 20
    f = A.log_features({"status": "ok", "lines": LOG}, lo, lo + 60)
    assert f["stall_ms"] == 4193 and f["log_io_ms"] == 68 and f["switched_ledger"] is True
    assert abs(f["out_s_log"] - 2.253575) < 1e-3


def test_log_missing_carries_reason():
    f = A.log_features({"status": "log_missing", "reason": "rotated"}, 0, 60)
    assert f == {"log": "log_missing", "log_reason": "rotated"}


def test_redaction():
    s = "Peer 192.0.2.4:51235 [2001:db8::1]:51235 nHB1111111111111111111111111111111111111111111111111 rrrrrrrrrrrrrrrrrrrrBZbvji 06:16:30.088"
    out = C.redact(s)
    assert "192.0.2.4" not in out and "2001:db8" not in out and "nHB111" not in out and "rrrrrrrr" not in out
    assert out.endswith("06:16:30.088")


def test_selector_allowlist():
    with pytest.raises(ValueError):
        C.selector(["node_cpu_seconds_total"], "postfiatd")
    with pytest.raises(ValueError):
        C.selector(["pft_statewatch_peers"], 'postfiatd",job=~".*')


# ---------- committed dataset (offline) ----------

needs_data = pytest.mark.skipif(not os.path.exists(os.path.join(DATA, "raw", "meta.json")), reason="no data")


@needs_data
def test_committed_data_rederives_and_reconciles():
    r = A.analyze(DATA)
    assert all(r["rederived_equal"].values())
    assert all(x["ok"] for x in r["reconcile"])
    assert all(e["exit_in_bracket"] for e in r["events"] if "error" not in e)
    assert not any(c["exit_in_bracket"] for c in r["controls"] if "error" not in c)


@needs_data
def test_offline_rebuild_is_byte_identical(tmp_path):
    import report_exitattr as R

    if not os.path.exists(os.path.join(DATA, "results.json")):
        pytest.skip("no committed results.json yet")
    R.build(DATA, str(tmp_path), str(tmp_path / "results.json"))
    top = os.path.dirname(DATA)
    for rel, mine in (
        ("data/results.json", "results.json"),
        ("REPORT.md", "REPORT.md"),
        ("charts/timeline.svg", "charts/timeline.svg"),
        ("charts/features.svg", "charts/features.svg"),
    ):
        assert open(os.path.join(top, rel), "rb").read() == (tmp_path / mine).read_bytes(), rel
