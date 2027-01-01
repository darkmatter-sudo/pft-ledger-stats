"""Tests for loadprofile/analyze_loadprofile.py. Offline; synthetic per-ledger CSVs built in tmp_path."""

import csv
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
LP = os.path.join(HERE, "..", "loadprofile")
sys.path.insert(0, LP)
import analyze_loadprofile as A  # noqa: E402

H0 = 850003200  # 2026-12-08T00:00:00Z (a Tuesday) in Ripple-epoch seconds; a whole UTC hour
HDR = ["ledger_index", "ledger_hash", "close_time", "close_time_iso", "txn_count"]


def lhash(li):
    return f"{li:064X}"


def write_ledgers(path, rows, header=HDR):
    """rows: (ledger_index, close_time, txn_count[, hash])."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for r in rows:
            li, ct, tx = r[:3]
            h = r[3] if len(r) > 3 else lhash(li)
            w.writerow([li, h, ct, A.iso(ct) if isinstance(ct, int) else "-", tx])


def steady(first_li, t0, n, step=3, tx=lambda i: 1):
    """n consecutive ledgers closing every `step` s from t0; txn_count from tx(i)."""
    return [(first_li + i, t0 + i * step, tx(i)) for i in range(n)]


@pytest.fixture
def two_windows(tmp_path):
    """Window a: 3 h 10 min from H0-300; window b overlaps a's last 100 ledgers and adds ~2 h after it."""
    a = steady(1000, H0 - 300, 3900, tx=lambda i: i % 3)
    b = steady(1000 + 3800, H0 - 300 + 3800 * 3, 2500, tx=lambda i: (i + 3800) % 3)
    write_ledgers(str(tmp_path / "a" / "ledgers.csv"), a)
    write_ledgers(str(tmp_path / "b" / "ledgers.csv"), b)
    return tmp_path


def make_manifest(root, specs):
    cwd = os.getcwd()
    os.chdir(root)
    try:
        A.write_manifest(specs, "inputs.tsv")
    finally:
        os.chdir(cwd)
    return os.path.join(root, "inputs.tsv")


# --- parsing ---------------------------------------------------------------------------------------------


def test_read_ledgers_valid(tmp_path):
    p = str(tmp_path / "x" / "l.csv")
    write_ledgers(p, [(5, H0, 0), (6, H0 + 3, 7)])
    assert A.read_ledgers(p) == [(5, lhash(5), H0, 0), (6, lhash(6), H0 + 3, 7)]


@pytest.mark.parametrize(
    "rows,reason",
    [
        ([(5, H0, "x")], "non-integer"),
        ([(5, "", 1)], "non-integer"),
        ([(0, H0, 1)], "invalid value"),
        ([(5, H0, -1)], "invalid value"),
        ([(5, H0, 1, "ABC")], "hash len 3"),
    ],
)
def test_read_ledgers_rejects_bad_values(tmp_path, rows, reason):
    p = str(tmp_path / "x" / "l.csv")
    write_ledgers(p, rows)
    with pytest.raises(A.InputError, match=reason):
        A.read_ledgers(p)


def test_read_ledgers_missing_column_and_empty(tmp_path):
    p = str(tmp_path / "x" / "l.csv")
    write_ledgers(
        p, [(5, H0, 1)], header=["ledger_index", "ledger_hash", "close_time", "close_time_iso", "txs"]
    )
    with pytest.raises(A.InputError, match="missing column"):
        A.read_ledgers(p)
    write_ledgers(p, [])
    with pytest.raises(A.InputError, match="no rows"):
        A.read_ledgers(p)


def test_resolutions_optional_column(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("ledger_index,close_time_resolution\n1,10\n2,10\n3,20\n")
    assert A.resolutions(str(p)) == ["10", "20"]
    q = tmp_path / "q.csv"
    q.write_text("ledger_index\n1\n")
    assert A.resolutions(str(q)) is None


# --- manifest ----------------------------------------------------------------------------------------------


def test_manifest_roundtrip_and_verify(two_windows):
    m = make_manifest(str(two_windows), ["a/ledgers.csv=A", "b/ledgers.csv=B"])
    rows = A.load_manifest(m)
    assert [r["label"] for r in rows] == ["A", "B"]
    assert (
        rows[0]["rows"] == "3900" and rows[0]["first_ledger"] == "1000" and rows[0]["last_ledger"] == "4899"
    )
    assert rows[0]["first_close_utc"] == "2026-12-07T23:55:00Z"
    data = A.verify_inputs(rows, str(two_windows))
    assert len(data["A"]) == 3900 and len(data["B"]) == 2500


@pytest.mark.parametrize(
    "col,value,reason",
    [
        ("sha256", "0" * 64, "sha256 is"),
        ("rows", "3899", "rows is 3900"),
        ("first_ledger", "999", "first_ledger is 1000"),
        ("last_close_utc", "2026-12-08T03:00:00Z", "last_close_utc is"),
    ],
)
def test_verify_rejects_each_manifest_mismatch(two_windows, col, value, reason):
    m = make_manifest(str(two_windows), ["a/ledgers.csv=A"])
    rows = A.load_manifest(m)
    rows[0][col] = value
    with pytest.raises(A.InputError, match=reason):
        A.verify_inputs(rows, str(two_windows))


def test_verify_rejects_changed_and_missing_input(two_windows):
    m = make_manifest(str(two_windows), ["a/ledgers.csv=A"])
    rows = A.load_manifest(m)
    with open(two_windows / "a" / "ledgers.csv", "a") as f:
        f.write("\n")  # one byte more, same rows
    with pytest.raises(A.InputError, match="sha256 is"):
        A.verify_inputs(rows, str(two_windows))
    os.remove(two_windows / "a" / "ledgers.csv")
    with pytest.raises(A.InputError, match="missing"):
        A.verify_inputs(rows, str(two_windows))


def test_load_manifest_errors(tmp_path):
    p = tmp_path / "m.tsv"
    p.write_text("label\tpath\n")
    with pytest.raises(A.InputError, match="header"):
        A.load_manifest(str(p))
    p.write_text("\t".join(A.MANIFEST_COLS) + "\n")
    with pytest.raises(A.InputError, match="no inputs"):
        A.load_manifest(str(p))
    row = "\t".join(["x"] * len(A.MANIFEST_COLS))
    p.write_text("\t".join(A.MANIFEST_COLS) + "\n" + row + "\n" + row + "\n")
    with pytest.raises(A.InputError, match="duplicate label"):
        A.load_manifest(str(p))
    p.write_text("\t".join(A.MANIFEST_COLS) + "\nx\ty\n")
    with pytest.raises(A.InputError, match="2 columns"):
        A.load_manifest(str(p))


# --- merge, overlaps, runs -------------------------------------------------------------------------------


def test_runs_of_splits_at_gaps():
    assert A.runs_of([1, 2, 3, 5, 6, 9]) == [(1, 3), (5, 6), (9, 9)]
    assert A.runs_of([]) == []


def test_merge_agreeing_overlap_and_overlaps():
    a = [(1, "H1", 10, 0), (2, "H2", 13, 1), (3, "H3", 16, 2)]
    b = [(3, "H3", 16, 2), (4, "H4", 19, 0)]
    merged, conflicts, sources = A.merge({"a": a, "b": b})
    assert conflicts == [] and sorted(merged) == [1, 2, 3, 4]
    assert sources[3] == ["a", "b"]
    assert A.overlaps({"a": a, "b": b}) == [("a", "b", 1, 3, 3)]


@pytest.mark.parametrize("k,field", [(1, "ledger_hash"), (2, "close_time"), (3, "txn_count")])
def test_merge_conflict_each_field_excludes_ledger(k, field):
    base = (3, "H3", 16, 2)
    other = list(base)
    other[k] = "HX" if k == 1 else other[k] + 1
    merged, conflicts, _ = A.merge({"a": [(2, "H2", 13, 1), base], "b": [tuple(other)]})
    assert [c[:3] for c in conflicts] == [(3, field, "a")]
    assert sorted(merged) == [2]


# --- hour buckets: boundaries and gaps -----------------------------------------------------------------


def test_hour_complete_needs_ledger_before_and_at_or_after_end():
    # run covers H0-3 .. H0+3600 exactly: hour H0 is complete
    led = {i: ("h", H0 - 3 + 3 * i, 1) for i in range(1202)}  # last close = H0 - 3 + 3603 = H0 + 3600
    b = A.hour_buckets(led)
    assert list(b) == [H0]
    assert b[H0]["ledgers"] == 1200  # closes H0 .. H0+3597
    assert b[H0]["tx"] == 1200 and len(b[H0]["intervals"]) == 1200


def test_hour_incomplete_when_run_ends_before_hour_end():
    led = {i: ("h", H0 - 3 + 3 * i, 1) for i in range(1201)}  # last close = H0 + 3597
    assert A.hour_buckets(led) == {}


def test_hour_incomplete_when_first_close_is_on_the_boundary():
    # first ledger closes exactly at H0: the previous ledger (which may have closed inside the hour... or
    # before it) is unknown, so hour H0 is not complete; H0+1h is.
    led = {i: ("h", H0 + 3 * i, 1) for i in range(2401)}  # H0 .. H0+7200
    assert list(A.hour_buckets(led)) == [H0 + 3600]


def test_gap_splits_runs_and_no_interval_across_gap():
    # two runs inside the same clock hour H0 with a one-ledger gap: neither run covers the whole hour
    led = {i: ("h", H0 - 3 + 3 * i, 1) for i in range(1202)}
    del led[600]
    assert A.hour_buckets(led) == {}
    # gap outside the hour (before it): the hour is still complete and its first interval is in-run
    led = {i: ("h", H0 - 30 + 3 * i, 1) for i in range(1212)}
    del led[2]
    b = A.hour_buckets(led)
    assert list(b) == [H0] and len(b[H0]["intervals"]) == b[H0]["ledgers"]


def test_interval_booked_to_later_ledger_hour():
    led = {0: ("h", H0 - 5, 0), 1: ("h", H0 + 4, 0), 2: ("h", H0 + 3600, 0)}
    b = A.hour_buckets(led)
    assert b[H0]["intervals"] == [9] and b[H0]["ledgers"] == 1


# --- statistics ------------------------------------------------------------------------------------------


def test_pctl_nearest_rank():
    v = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert A.pctl(v, 50) == 5 and A.pctl(v, 90) == 9 and A.pctl(v, 100) == 10 and A.pctl(v, 0) == 1
    assert A.pctl([], 50) is None


def test_ranks_ties_average():
    assert A.ranks([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]


def test_spearman_known_values():
    assert A.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert A.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # hand-computed: ranks x 1,2,3,4,5; y 2,1,4,3,5 -> d^2 sum 4 -> 1 - 6*4/(5*24) = 0.8
    assert A.spearman([1, 2, 3, 4, 5], [2, 1, 4, 3, 5]) == pytest.approx(0.8)
    assert A.spearman([1, 2], [1, 2]) is None
    assert A.spearman([1, 1, 1], [1, 2, 3]) is None


def profile_from(tx_by_hour):
    return [
        {"hour_utc": h, "hours": 1, "tx_mean": float(tx_by_hour[h]), "ledgers_mean": 1200.0}
        if h in tx_by_hour
        else {"hour_utc": h, "hours": 0}
        for h in range(24)
    ]


def test_quietest_wraps_midnight():
    tx = {h: 100 for h in range(24)}
    tx[23], tx[0] = 10, 10
    assert A.quietest(profile_from(tx))[0] == 23


def test_quietest_ties_earliest_and_needs_both_hours():
    tx = {h: 100 for h in range(24)}
    tx[3], tx[4], tx[10], tx[11] = 5, 5, 5, 5
    assert A.quietest(profile_from(tx))[0] == 3
    del tx[4]  # hour 4 has no data: 3-5 and 4-6 are not candidates
    assert A.quietest(profile_from(tx))[0] == 10
    assert A.quietest(profile_from({5: 1})) is None


def test_hourly_profile_stats():
    b = {
        H0: {"ledgers": 2, "tx": 4, "intervals": [1, 9]},
        H0 + 86400: {"ledgers": 4, "tx": 8, "intervals": [3, 3, 3, 3]},
    }
    r = A.hourly_profile(b)[0]
    assert r["hours"] == 2 and r["tx_mean"] == 6 and r["tx_min"] == 4 and r["tx_max"] == 8
    assert r["ledgers_mean"] == 3 and r["tx_per_ledger"] == 2
    assert r["interval_p50"] == 3 and r["interval_max"] == 9 and r["interval_mean"] == pytest.approx(22 / 6)
    assert A.hourly_profile(b)[1] == {"hour_utc": 1, "hours": 0}


# --- end to end ------------------------------------------------------------------------------------------


def test_analyze_end_to_end_is_deterministic(two_windows, tmp_path_factory):
    m = make_manifest(str(two_windows), ["a/ledgers.csv=A", "b/ledgers.csv=B"])
    o1, o2 = str(tmp_path_factory.mktemp("o1")), str(tmp_path_factory.mktemp("o2"))
    r = A.analyze(m, str(two_windows), o1)
    A.analyze(m, str(two_windows), o2)
    assert r["merged"] == 3900 + 2500 - 100 and r["conflicts"] == 0
    names = sorted(os.listdir(o1))
    assert names == sorted(os.listdir(o2))
    for n in names:
        with open(os.path.join(o1, n), "rb") as f1, open(os.path.join(o2, n), "rb") as f2:
            assert f1.read() == f2.read(), n
    rep = open(os.path.join(o1, "REPORT.md")).read()
    assert "A / B: 100 ledgers" in rep and "0 field conflicts" in rep
    # A alone: H0-300 .. H0+11397 -> complete hours H0, H0+1h, H0+2h; B alone: H0+11100 .. H0+18597 -> H0+4h
    wins = list(csv.DictReader(open(os.path.join(o1, "windows.csv"))))
    assert [w["complete_hours"] for w in wins] == ["3", "1"]
    # A and B overlap, so no Spearman pair
    assert list(csv.DictReader(open(os.path.join(o1, "spearman.csv")))) == []


def test_cli_exit_codes(two_windows, tmp_path):
    script = os.path.join(LP, "analyze_loadprofile.py")
    m = make_manifest(str(two_windows), ["a/ledgers.csv=A"])
    ok = subprocess.run(
        [
            sys.executable,
            "-I",
            script,
            "analyze",
            "--manifest",
            m,
            "--root",
            str(two_windows),
            "--out",
            str(tmp_path / "out"),
        ],
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0 and "inputs=1 verified" in ok.stdout
    with open(two_windows / "a" / "ledgers.csv", "a") as f:
        f.write("9999,%s,%d,x,1\n" % (lhash(9999), H0 + 99999))
    bad = subprocess.run(
        [
            sys.executable,
            "-I",
            script,
            "analyze",
            "--manifest",
            m,
            "--root",
            str(two_windows),
            "--out",
            str(tmp_path / "out2"),
        ],
        capture_output=True,
        text=True,
    )
    assert bad.returncode == 1 and "ERROR" in bad.stderr and "sha256 is" in bad.stderr
    assert not (tmp_path / "out2" / "REPORT.md").exists()
    usage = subprocess.run([sys.executable, "-I", script], capture_output=True, text=True)
    assert usage.returncode == 2
