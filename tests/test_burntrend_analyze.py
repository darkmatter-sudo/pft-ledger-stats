"""Tests for burntrend/analyze_burntrend.py and consistency_burntrend.py. Offline; hand-built points."""

import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BT = os.path.join(HERE, "..", "burntrend")
sys.path.insert(0, BT)
import analyze_burntrend as A  # noqa: E402
import consistency_burntrend as C  # noqa: E402

DAY0 = 850003200  # 2026-12-08T00:00:00Z in Ripple-epoch seconds
TC0 = 99_999_999_964_000_000


def pt(li, t, tc, src="f.json"):
    return {"ledger_index": li, "close_time": t, "total_coins": tc, "ledger_hash": None, "source": src,
            "blob": "b" * 40, "n_files": 1}


def test_day_week_iso():
    assert A.iso(DAY0) == "2026-12-08T00:00:00Z"
    assert A.day_of(DAY0 - 1) == "2026-12-07"
    assert A.week_of(DAY0) == "2026-W50"


@pytest.mark.parametrize("burn,dt,want",
                         [(100, 86400, 100.0), (1, 3, 28800.0), (5, 0, None), (1, 7, 12342.9)])
def test_rate_per_day(burn, dt, want):
    assert A.rate_per_day(burn, dt) == want


def test_intervals_known_answer():
    pts = [pt(10, DAY0, TC0), pt(13, DAY0 + 9, TC0 - 30), pt(1000, DAY0 + 9 + 7200, TC0 - 330)]
    ivs = A.intervals(pts)
    got = [(i["dl"], i["dt"], i["burn"], i["kind"]) for i in ivs]
    assert got == [(3, 9, 30, "dense"), (987, 7200, 300, "gap")]
    assert ivs[0]["mean_close_s"] == 3.0 and ivs[0]["rate_day"] == 288000.0
    assert ivs[1]["rate_day"] == 3600.0 and ivs[1]["mean_close_s"] == 7.295


def test_dense_boundary_is_inclusive():
    m = A.DENSE_MAX_S
    ivs = A.intervals([pt(1, DAY0, TC0), pt(2, DAY0 + m, TC0), pt(3, DAY0 + 2 * m + 1, TC0)])
    assert [i["kind"] for i in ivs] == ["dense", "gap"]


def test_day_buckets_use_interval_start_and_only_dense():
    pts = [pt(1, DAY0 - 10, TC0), pt(4, DAY0 + 2, TC0 - 12), pt(7, DAY0 + 11, TC0 - 24),
           pt(9000, DAY0 + 86400 * 3, TC0 - 999)]
    a = A.analyse(pts)
    assert [(d["key"], d["burn"], d["dt"], d["dl"]) for d in a["days"]] == [("2026-12-07", 12, 12, 3),
                                                                           ("2026-12-08", 12, 9, 3)]
    assert a["n_gaps"] == 1 and a["gap_burn"] == 975 and a["dense_burn"] == 24
    assert a["total_burn"] == 999 and a["total_dl"] == 8999
    assert a["weeks"][0]["key"] == "2026-W50" and a["weeks"][0]["burn"] == 24


def test_nonmonotonic_flagged():
    a = A.analyse([pt(1, DAY0, TC0), pt(2, DAY0 + 3, TC0 + 1), pt(3, DAY0 + 6, TC0 - 10)])
    assert [(i["li_a"], i["li_b"]) for i in a["nonmonotonic"]] == [(1, 2)]


def test_top_lists():
    pts = [pt(1, DAY0, TC0), pt(2, DAY0 + 3, TC0 - 40), pt(3, DAY0 + 6, TC0 - 50),
           pt(1203, DAY0 + 3606, TC0 - 150), pt(2403, DAY0 + 7206, TC0 - 450)]
    a = A.analyse(pts)
    assert [i["li_b"] for i in a["top_ledgers"]] == [2, 3]
    assert (a["n_single_ledgers"], a["max_single_burn"], a["max_single_ties"]) == (2, 40, 1)
    assert [i["li_a"] for i in a["top_intervals"]] == [1203, 3]


def write_points(tmp_path, pts, conflicts=()):
    p = tmp_path / "points.json"
    files = [{"path": "f.json", "blob": "b" * 40, "points": len(pts)}]
    doc = {"commit": "c" * 40, "files": files, "points": pts, "conflicts": list(conflicts)}
    p.write_text(json.dumps(doc))
    return p


def dense_series(n=120, days=46):
    """n points evenly over `days`, 10 drops burned per point."""
    step = days * 86400 // (n - 1)
    return [pt(1 + i * 1000, DAY0 + i * step, TC0 - 10 * i) for i in range(n)]


def run(*args):
    return subprocess.run([sys.executable, os.path.join(BT, "analyze_burntrend.py"), *map(str, args)],
                          capture_output=True, text=True)


def test_cli_ok_and_report_deterministic(tmp_path):
    p = write_points(tmp_path, dense_series())
    cp = run("--points", p, "--out", tmp_path / "o1")
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "ANALYSIS fails=0" in cp.stdout
    run("--points", p, "--out", tmp_path / "o2")
    r1, r2 = (tmp_path / "o1" / "REPORT.md").read_bytes(), (tmp_path / "o2" / "REPORT.md").read_bytes()
    assert r1 == r2 and b"| non-monotonic intervals (total_coins rose) | 0 |" in r1


def test_cli_negative_altered_total_coins(tmp_path):
    pts = dense_series()
    pts[50]["total_coins"] += 1000  # one altered value: total_coins rises into point 50
    cp = run("--points", write_points(tmp_path, pts), "--out", tmp_path / "o")
    assert cp.returncode == 1
    assert f"NONMONOTONIC {pts[49]['ledger_index']}->{pts[50]['ledger_index']}" in cp.stdout
    assert "CHECK FAIL monotonic nonmonotonic=1" in cp.stdout


def test_cli_minimums_and_conflicts(tmp_path):
    cp = run("--points", write_points(tmp_path, dense_series(n=99)), "--out", tmp_path / "o")
    assert cp.returncode == 1 and "CHECK FAIL points 99>=100" in cp.stdout
    cp = run("--points", write_points(tmp_path, dense_series(days=44)), "--out", tmp_path / "o")
    assert cp.returncode == 1 and "CHECK FAIL span" in cp.stdout
    cp = run("--points", write_points(tmp_path, dense_series(), conflicts=[{"ledger_index": 1}]),
             "--out", tmp_path / "o")
    assert cp.returncode == 1 and "CHECK FAIL conflicts conflicts=1" in cp.stdout


def test_fresh_point_added_and_must_agree(tmp_path):
    pts = dense_series()
    p = write_points(tmp_path, pts)
    last = pts[-1]
    f = tmp_path / "fresh_point.json"
    f.write_text(json.dumps({"ledger_index": last["ledger_index"] + 5000,
                             "close_time": last["close_time"] + 15000,
                             "total_coins": last["total_coins"] - 17, "ledger_hash": "A" * 64,
                             "fetched_utc": "2026-12-18T00:00:00Z"}))
    cp = run("--points", p, "--fresh", f, "--out", tmp_path / "o")
    assert cp.returncode == 0 and "fresh=" + str(last["ledger_index"] + 5000) in cp.stdout
    f.write_text(json.dumps({"ledger_index": last["ledger_index"], "close_time": last["close_time"],
                             "total_coins": last["total_coins"] + 1, "ledger_hash": "A" * 64,
                             "fetched_utc": "2026-12-18T00:00:00Z"}))
    cp = run("--points", p, "--fresh", f, "--out", tmp_path / "o")
    assert cp.returncode != 0 and "disagrees with committed" in cp.stderr


# ------------------------------------------------------------- consistency windows


def test_consistency_match_and_negatives():
    points = {10: pt(10, 0, 1000), 13: pt(13, 9, 970)}
    lrows = [{"ledger_index": str(i)} for i in (11, 12, 13)]
    tx = [{"ledger_index": "11", "fee_drops": "10"}, {"ledger_index": "13", "fee_drops": "20"},
          {"ledger_index": "10", "fee_drops": "99"}, {"ledger_index": "14", "fee_drops": "99"}]
    r = C.check_window(10, 13, lrows, tx, points)
    assert (r["fee_sum"], r["burn"], r["n_tx"], r["verdict"]) == (30, 30, 2, "MATCH")
    assert C.check_window(10, 13, lrows, tx[:1], points)["verdict"] == "MISMATCH"  # a fee missing
    assert C.check_window(10, 13, lrows[:2], tx, points)["missing"] == 1  # ledger gap
    assert C.check_window(10, 13, lrows + lrows[:1], tx, points)["dupes"] == 1  # duplicate ledger
    bad = {**points, 13: pt(13, 9, 971)}
    assert C.check_window(10, 13, lrows, tx, bad)["verdict"] == "MISMATCH"  # altered total_coins
    assert C.check_window(10, 14, lrows, tx, points)["burn"] is None  # endpoint not a point
