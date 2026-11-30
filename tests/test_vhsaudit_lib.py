"""Synthetic tests for vhsaudit/lib_vhsaudit.py and analyze_vhsaudit.py: bucket window math (first-seen
age, hour boundary, late validations), VHS-style chain picks, calculation-time ranges and phase,
feasible-time alignment, classification, coverage and blind intervals."""

import base64
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "vhsaudit"))
import analyze_vhsaudit as an  # noqa: E402
import lib_vhsaudit as L  # noqa: E402

T0 = 1_000_000.0
STEP = 3.0  # one ledger every 3 s


def h16(li, fork=False):
    return (("F" if fork else "A") + f"{li:015X}")[:16]


def make_record(tmp_path, n_ledgers=3000, keys=("A", "B", "C"), skip=None, late=None, extra=None, name="r"):
    """Ledger li arrives at T0 + li*STEP; validator k's validation of li arrives 1 s earlier unless
    skip(k, li); late(k, li) -> extra delay in seconds. Returns the record path."""
    skip = skip or (lambda k, li: False)
    late = late or (lambda k, li: 0.0)
    lines = [
        {
            "ev": "session",
            "s": 1,
            "start": T0 - 5,
            "poll0": T0,
            "poll_s": 600,
            "polls": 3,
            "end": T0 + 1e6,
            "resumed": False,
            "last_ledger": None,
            "torn_bytes": 0,
            "ver": 1,
        },
        {"ev": "conn", "s": 1, "c": 1, "t": T0 - 4, "sub_li": 0, "sub_lh": None},
    ]
    for i, k in enumerate(keys, 1):
        lines.append({"ev": "key", "s": 1, "id": i, "sk": "n9" + k, "mk": "nH" + k})
    evs = []
    for li in range(1, n_ledgers + 1):
        t = T0 + li * STEP
        for i, k in enumerate(keys, 1):
            if not skip(k, li):
                evs.append((t - 1 + late(k, li), {"ev": "v", "c": 1, "k": i, "li": li, "h": h16(li), "f": 1}))
        evs.append(
            (
                t,
                {
                    "ev": "ledger",
                    "c": 1,
                    "li": li,
                    "lh": h16(li) + "0" * 48,
                    "ct": li,
                    "txn": 0,
                    "vl": "",
                    "t": t,
                },
            )
        )
    for e in extra or []:
        evs.append(e)
    for t, o in sorted(evs, key=lambda x: x[0]):
        o = dict(o)
        o["t"] = round(t, 3)
        lines.append(o)
    p = tmp_path / f"{name}.ndjson"
    p.write_text("".join(json.dumps(o) + "\n" for o in lines))
    return str(p)


def expected(c, k, skip=lambda k, li: False, late=lambda k, li: 0.0, n_ledgers=3000):
    """Independent brute force: first seen of li = T0 + li*STEP - 1 (all keys at the same time unless
    late), bucket = first seen in (c - 3610, c - 10]; validated when that key's arrival <= c."""
    total = missed = 0
    for li in range(1, n_ledgers + 1):
        arrivals = [T0 + li * STEP - 1 + late(x, li) for x in "ABC" if not skip(x, li)]
        if len(arrivals) < 2:
            continue
        first = min(arrivals)
        if c - 3610 < first <= c - 10:
            total += 1
            mine = None if skip(k, li) else T0 + li * STEP - 1 + late(k, li)
            if mine is None or mine > c:
                missed += 1
    return total, missed


def test_bucket_matches_brute_force(tmp_path):
    skip = lambda k, li: (k == "B" and li % 10 == 0) or k == "C"  # noqa: E731
    rec = L.load(make_record(tmp_path, skip=skip))
    chain = L.build_chain(rec)
    for c in (T0 + 3700.0, T0 + 4000.5, T0 + 5000.0, T0 + 7300.25):
        for k in "ABC":
            t, m, miss = L.missed_for(chain, c, "n9" + k)
            assert (t, m) == expected(c, k, skip=skip), (c, k)
            assert len(miss) == m
    # C never validates: missed == total; ledgers only A validated (B skipped) are not in the bucket
    t, m, _ = L.missed_for(chain, T0 + 5000.0, "n9C")
    assert m == t == 1080


def test_first_seen_age_and_hour_edges(tmp_path):
    rec = L.load(make_record(tmp_path, n_ledgers=2000))
    chain = L.build_chain(rec)
    # ledger li first seen at T0 + 3li - 1; at c = T0 + 3*1500 - 1 + 10 ledger 1500 is exactly
    # 10 s old (included)
    c = T0 + 3 * 1500 - 1 + 10
    i, j = L.bucket(chain, c)
    assert chain[1][j - 1][1] == 1500
    i2, j2 = L.bucket(chain, c - 0.001)
    assert chain[1][j2 - 1][1] == 1499
    # lower edge is open: first seen == c - 3610 is excluded
    assert chain[1][i][1] == 301 and j - i == 1200


def test_late_validation_counts_only_if_received_by_c(tmp_path):
    late = lambda k, li: 30.0 if (k == "A" and li == 1400) else 0.0  # noqa: E731
    rec = L.load(make_record(tmp_path, n_ledgers=2000, late=late))
    chain = L.build_chain(rec)
    c_before = T0 + 1400 * STEP - 1 + 20  # in bucket (20 s old), A's validation arrives at +30
    t, m, miss = L.missed_for(chain, c_before, "n9A")
    assert miss == [1400] and (t, m) == expected(c_before, "A", late=late, n_ledgers=2000)
    c_after = T0 + 1400 * STEP - 1 + 31
    assert L.missed_for(chain, c_after, "n9A")[1] == 0


def test_chain_needs_two_keys_and_picks_first_seen_per_index(tmp_path):
    only_a = lambda k, li: k != "A" and li == 1200  # noqa: E731
    fork = [
        (T0 + 1300 * STEP - 1.5, {"ev": "v", "c": 1, "k": 2, "li": 1300, "h": h16(1300, True), "f": 1}),
        (T0 + 1300 * STEP - 1.4, {"ev": "v", "c": 1, "k": 3, "li": 1300, "h": h16(1300, True), "f": 1}),
    ]
    rec = L.load(make_record(tmp_path, n_ledgers=1500, skip=only_a, extra=fork))
    times, rows, who, forks = L.build_chain(rec)
    lis = [r[1] for r in rows]
    assert 1200 not in lis  # one validation only
    pick = [r for r in rows if r[1] == 1300][0]
    assert pick[2] == h16(1300, True) and forks == 1  # fork hash seen first by two keys wins, as in VHS
    assert times == sorted(times) and len(lis) == len(set(lis))


def test_feasible_times_select_by_total_only(tmp_path):
    rec = L.load(make_record(tmp_path))
    chain = L.build_chain(rec)
    f = L.feasible_times(chain, T0 + 4000, T0 + 4600, 1200)
    assert f and all(L.bucket(chain, c)[1] - L.bucket(chain, c)[0] == 1200 for c in f)
    assert L.feasible_times(chain, T0 + 4000, T0 + 4600, 1300) == []


def poll(n, t, vals):
    return (n, t, t + 0.5, vals)


def val(k, missed, total):
    return {
        "master_key": "nH" + k,
        "signing_key": "n9" + k,
        "agreement_1h": {"missed": missed, "total": total, "score": "1", "incomplete": False},
    }


def test_calc_ranges_phase():
    a = [val("A", 0, 1190)]
    b = [val("A", 1, 1195)]
    c = [val("A", 0, 1192)]
    polls = [
        poll(0, 100.0, a),
        poll(1, 700.0, a),
        poll(2, 1300.0, b),
        poll(3, 1900.0, b),
        poll(4, 2500.0, b),
        poll(5, 3100.0, b),
        poll(6, 3700.0, b),
        poll(7, 4300.0, b),
        poll(8, 4900.0, c),
    ]
    r, ok = L.calc_ranges(polls)
    assert ok
    assert r[2] == (700.0, 1300.5)  # change seen between polls 1 and 2
    assert r[8] == (4300.0, 4900.5)  # second change, same phase
    assert r[0] == r[1] == (700.0 - 3600, 1300.5 - 3600)  # bucket before the first change
    assert r[7] == (700.0, 1300.5)  # poll 7 (4300 s) is not after 1300.5 + 3600: same bucket


def test_calc_ranges_unchanged_answer_moves_on_whole_periods():
    a = [val("A", 0, 1190)]
    b = [val("A", 0, 1192)]
    polls = [poll(0, 0.0, a), poll(1, 600.0, b)] + [poll(n, 600.0 * n, b) for n in range(2, 15)]
    r, ok = L.calc_ranges(polls)
    assert ok and r[1] == (0.0, 600.5) and r[6] == (0.0, 600.5)
    assert r[7] == (0.0, 600.5)  # 4200 s: the next calculation may still be pending (up to 4200.5)
    assert r[8] == (3600.0, 4200.5)  # 4800 s > 4200.5: the next calculation happened, same values
    assert r[14] == (7200.0, 7800.5)


def test_calc_ranges_inconsistent_phase_falls_back():
    a, b, c = [val("A", 0, 1)], [val("A", 0, 2)], [val("A", 0, 3)]
    # changes in (0, 600.5] and (1200, 1800.5]: 1200 s apart, no common phase modulo 3600
    polls = [poll(0, 0.0, a), poll(1, 600.0, b), poll(2, 1200.0, b), poll(3, 1800.0, c)]
    r, ok = L.calc_ranges(polls)
    assert not ok and r[1] == r[2] == (0.0, 600.5) and r[3] == (1200.0, 1800.5)


def test_classify():
    assert L.classify(3, 1200, (1200, 3), 2, 4) == "match"
    assert L.classify(4, 1200, (1200, 3), 2, 4) == "within-tolerance"
    assert L.classify(3, 1201, (1200, 3), 3, 3) == "within-tolerance"
    assert L.classify(9, 1200, (1200, 3), 2, 4) == "mismatch"


def test_coverage_and_blinds(tmp_path):
    p = make_record(tmp_path, n_ledgers=50)
    lines = [json.loads(x) for x in open(p)]
    keep = [o for o in lines if not (o["ev"] == "ledger" and o["li"] in (20, 21, 30))]
    keep.append(
        {"ev": "gap", "s": 1, "from": 20, "to": 21, "count": 2, "reason": "stream_skip", "t": T0 + 66}
    )
    open(p, "w").write("".join(json.dumps(o) + "\n" for o in keep))
    rec = L.load(p)
    cov = L.coverage(rec)
    assert cov["unlogged"] == [30] and cov["logged"] == 2 and cov["gaps"] == 1
    bl = L.blind_intervals(rec)
    assert bl == [(T0 + 19 * STEP, T0 + 66, "stream_skip")]
    assert L.overlaps_blind(T0 + 60, T0 + 61, bl) and not L.overlaps_blind(T0, T0 + 50, bl)


def test_keys_are_per_session(tmp_path):
    p = tmp_path / "s.ndjson"
    lines = [
        {"ev": "session", "s": 1, "start": 1.0, "poll0": 2, "poll_s": 600, "polls": 1, "end": 9},
        {"ev": "key", "s": 1, "id": 1, "sk": "n9X", "mk": "nHX"},
        {"ev": "v", "c": 1, "k": 1, "li": 5, "h": "AA", "f": 1, "t": 2.0},
        {"ev": "session", "s": 2, "start": 3.0, "poll0": 2, "poll_s": 600, "polls": 1, "end": 9},
        {"ev": "key", "s": 2, "id": 1, "sk": "n9Y", "mk": "nHY"},
        {"ev": "v", "c": 2, "k": 1, "li": 6, "h": "BB", "f": 1, "t": 4.0},
    ]
    p.write_text("".join(json.dumps(o) + "\n" for o in lines))
    rec = L.load(str(p))
    assert rec["vals"] == {"n9X": {"AA": (5, 2.0)}, "n9Y": {"BB": (6, 4.0)}}
    assert rec["sessions"][1]["prev_last_t"] == 2.0


def test_vl_master_keys():
    k = "ED" + "11" * 32
    body = {"sequence": 7, "expiration": 99, "validators": [{"validation_public_key": k, "manifest": ""}]}
    doc = {"version": 2, "blobs_v2": [{"blob": base64.b64encode(json.dumps(body).encode()).decode()}]}
    keys, seq, exp = L.vl_master_keys(doc)
    assert seq == 7 and exp == 99 and len(keys) == 1 and next(iter(keys)).startswith("nH")


def test_seeded_sample_deterministic():
    items = [(i, "k") for i in range(100)]
    a = L.seeded_sample(items, 5, "seed")
    assert a == L.seeded_sample(items, 5, "seed") and len(a) == 5 and a != L.seeded_sample(items, 5, "other")


def test_nearest_rank():
    assert L.nearest_rank([5, 1, 3], 50) == 3 and L.nearest_rank([], 50) is None


def test_analyse_end_to_end(tmp_path):
    """VHS answers built from the brute force at a known calculation time are classified `match`;
    a shifted value beyond the tolerance is `mismatch`; a validator the node never heard is
    `match` with missed == total; a failed poll gives `not-observed` rows."""
    skip = lambda k, li: (k == "B" and li % 7 == 0) or k == "C"  # noqa: E731
    n = 3500
    rec = L.load(make_record(tmp_path, n_ledgers=n, skip=skip))
    c1, c2 = T0 + 6000.0, T0 + 9600.0  # VHS calculations, one hour apart

    def vals_at(c, bump=0):
        tot, mb = expected(c, "B", skip=skip, n_ledgers=n)
        _, ma = expected(c, "A", skip=skip, n_ledgers=n)
        return [val("A", ma, tot), val("B", mb + bump, tot), val("C", tot, tot)]

    first = vals_at(c1, bump=40)  # B off by 40 ledgers at the first calculation
    polls = [
        (0, T0 + 6100.0, T0 + 6100.5, first, 200, None),
        (1, None, None, None, None, "collector_down"),
        (2, T0 + 9100.0, T0 + 9100.5, first, 200, None),
        (3, T0 + 9700.0, T0 + 9700.5, vals_at(c2), 200, None),
    ]
    res = an.analyse(rec, polls, {})
    assert res["ranges"][0] == (T0 + 9100.0 - 3600, T0 + 9700.5 - 3600)
    cls = {(r["poll"], r["key"]): r["cls"] for r in res["rows"]}
    assert cls[(0, "nHA")] == cls[(0, "nHC")] == cls[(2, "nHA")] == "match"
    assert cls[(0, "nHB")] == cls[(2, "nHB")] == "mismatch"
    assert cls[(1, "nHA")] == cls[(1, "nHB")] == cls[(1, "nHC")] == "not-observed"
    assert cls[(3, "nHA")] == cls[(3, "nHB")] == cls[(3, "nHC")] == "match"
    assert len(res["rows"]) == 12 and sum(an.counts(res["rows"]).values()) == 12


def test_analyse_marks_blind_buckets_not_observed(tmp_path):
    n = 3500
    skip = lambda k, li: k == "A" and li == 3000  # noqa: E731  (second hour differs from the first)
    p = make_record(tmp_path, n_ledgers=n, skip=skip)
    lines = [json.loads(x) for x in open(p)]
    t_cut = T0 + 4000.0  # a disconnect inside the first bucket's window
    lines.append({"ev": "disc", "s": 1, "c": 1, "t": t_cut, "reason": "test"})
    lines.append({"ev": "conn", "s": 1, "c": 2, "t": t_cut + 5, "sub_li": 0, "sub_lh": None})
    lines.sort(key=lambda o: (o["ev"] != "session", o.get("t", 0)))
    open(p, "w").write("".join(json.dumps(o) + "\n" for o in lines))
    rec = L.load(p)
    c1, c2 = T0 + 6000.0, T0 + 9600.0
    e1, e2 = expected(c1, "A", skip=skip, n_ledgers=n), expected(c2, "A", skip=skip, n_ledgers=n)
    assert e1 == (1200, 0) and e2 == (1200, 1)
    v1, v2 = [val("A", e1[1], e1[0])], [val("A", e2[1], e2[0])]
    polls = [
        (0, T0 + 6100.0, T0 + 6100.5, v1, 200, None),
        (1, T0 + 9100.0, T0 + 9100.5, v1, 200, None),
        (2, T0 + 9700.0, T0 + 9700.5, v2, 200, None),
    ]
    res = an.analyse(rec, polls, {})
    cls = {r["poll"]: (r["cls"], r["why"]) for r in res["rows"]}
    assert cls[0] == ("not-observed", "bucket window not fully recorded") and cls[2][0] == "match"


@pytest.mark.parametrize("allow", [0.0, 2.0, 5.0])
def test_tolerance_family_contains_best(tmp_path, allow):
    rec = L.load(make_record(tmp_path))
    chain = L.build_chain(rec)
    r = an.recompute(chain, (T0 + 5000.0, T0 + 5600.0), 1200, "n9A", allow, {})
    (t, m, _, c), lo, hi, nf, _ = r
    assert t == 1200 and lo <= m <= hi and nf >= 1


def test_cli_report_rederive_and_byte_identical(tmp_path):
    """analyze_vhsaudit main on a synthetic data dir: PASS, five derivations, the independent recount
    agrees, and a second run gives byte-identical outputs."""
    import hashlib
    import subprocess

    skip = lambda k, li: (k == "B" and li % 7 == 0) or k == "C"  # noqa: E731
    n = 3500
    d = tmp_path / "data"
    (d / "vhs").mkdir(parents=True)
    rec_path = make_record(d, n_ledgers=n, skip=skip, name="record")

    def vals_at(c):
        tot, mb = expected(c, "B", skip=skip, n_ledgers=n)
        _, ma = expected(c, "A", skip=skip, n_ledgers=n)
        return [val("A", ma, tot), val("B", mb, tot), val("C", tot, tot)]

    lines = []
    for i, (t, c) in enumerate(
        [(T0 + 6100.0, T0 + 6000.0), (T0 + 9100.0, T0 + 6000.0), (T0 + 9700.0, T0 + 9600.0)]
    ):
        body = json.dumps({"result": "success", "count": 3, "validators": vals_at(c)}).encode()
        (d / "vhs" / f"poll-{i:03d}.json").write_bytes(body)
        lines.append(
            {
                "ev": "vhs",
                "n": i,
                "due": t,
                "t0": t,
                "t1": t + 0.5,
                "status": 200,
                "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
                "file": f"vhs/poll-{i:03d}.json",
                "date": None,
                "etag": None,
                "err": None,
            }
        )
    with open(rec_path, "a") as fh:
        fh.write("".join(json.dumps(o) + "\n" for o in lines))
    script = os.path.join(ROOT, "vhsaudit", "analyze_vhsaudit.py")
    outs = []
    for k in (1, 2):
        o = tmp_path / f"out{k}"
        r = subprocess.run(
            [
                sys.executable,
                "-I",
                script,
                "--data",
                str(d),
                "--report",
                str(o / "REPORT.md"),
                "--out",
                str(o),
            ],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "RESULT: PASS rows=9" in r.stdout and "'match': 9" in r.stdout
        outs.append(o)
    for name in ("REPORT.md", "rows.csv", "validators.csv", "results.json"):
        assert (outs[0] / name).read_bytes() == (outs[1] / name).read_bytes(), name
    res = json.loads((outs[0] / "results.json").read_text())
    assert len(res["derivations"]) == 5 and res["rows"] == res["rows_expected"] == 9
    rd = subprocess.run(
        [
            sys.executable,
            "-I",
            os.path.join(ROOT, "vhsaudit", "rederive_vhsaudit.py"),
            "--data",
            str(d),
            "--results",
            str(outs[0] / "results.json"),
        ],
        capture_output=True,
        text=True,
    )
    assert rd.returncode == 0 and "5 same as analyzer, 0 different" in rd.stdout, rd.stdout + rd.stderr


def test_unl_signing_current_checks(tmp_path):
    rec = L.load(make_record(tmp_path, n_ledgers=100))
    rec["mfs"] = [{"n": 0, "mk": "nHA", "sk": "n9A"}, {"n": 0, "mk": "nHB", "sk": "n9OLD"}]
    va = dict(val("A", 0, 1), current_index=50, ledger_hash=h16(50) + "0" * 48, unl="rpc")
    vb = dict(val("B", 0, 1), current_index=50, ledger_hash=h16(50, True) + "0" * 48, unl=False)
    vz = dict(
        val("Z", 1, 1), master_key="nHZ", signing_key="n9Z", current_index=5, ledger_hash="00" * 32, unl=False
    )
    polls = [(0, T0 + 400.0, T0 + 400.5, [va, vb, vz], 200, None)]
    vls = {0: ({"nHA", "nHB"}, 3, 9, "x")}
    u = an.unl_check(polls, vls)
    assert u[0]["both"] == 1 and u[0]["vl_only"] == ["nHB"] and u[0]["vhs_only"] == []
    s = an.signing_check(rec, polls)[0]
    assert s["agree_mf"] == 1 and s["differ_mf"] == ["nHB"] and s["unknown_mf"] == 1
    assert s["agree_stream"] == 2 and s["not_in_stream"] == 1
    tally, lags = an.current_check(rec, polls)
    assert tally["consistent"] == 1 and tally["hash_differs"] == 1 and tally["not_seen"] == 1
    assert lags == [round(T0 + 400.0 - (T0 + 50 * STEP - 1), 3)]
