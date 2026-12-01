"""Tests for memattr/analyze_memattr.py on real samples.

tests/fixtures/memattr/history/ is the committed history export (memattr/data/history/) cut to
2026-11-24T08:00Z..2026-11-26T08:00Z (both containers; validator restarts 09:59/11:22/14:48/16:08Z,
sentry several drills). tests/fixtures/memattr/live/ is a real 3-sample, 60 s dry-run capture of
sample_live.sh on both hosts (2026-12-01T06:13Z). Branch cases that the real data do not contain
(TRACKED, FILE/KERNEL, NO-GROWTH) are derived from the real series by one stated transformation.
"""

import filecmp
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "memattr"))
import analyze_memattr as am  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "memattr")
HIST = os.path.join(FIX, "history")
LIVE = os.path.join(FIX, "live")
V, S = "postfiatd", "postfiatd-sentry"


@pytest.fixture(scope="module")
def hist():
    return am.load_history(HIST)


def epoch_fit(h, c, start_iso):
    cur, up = h[c]["memory_current"], h[c]["uptime"]
    for start, tss in am.split_epochs(cur, up):
        if am.ts_iso(start) == start_iso:
            return [t for t in tss if t >= start + am.WARMUP_S]
    raise AssertionError(f"no epoch {start_iso}")


def fk_of(h, c):
    return {
        ts: sum(h[c]["stat:" + i][ts] for i in am.HIST_FK_ITEMS)
        for ts in h[c]["memory_current"]
        if all(ts in h[c]["stat:" + i] for i in am.HIST_FK_ITEMS)
    }


# --- statistics ---
def test_theil_sen_exact_line():
    pts = [(t, 5.0 + 2.5 * t) for t in range(0, 100)]
    assert am.theil_sen(pts) == pytest.approx(2.5)


def test_theil_sen_ignores_outliers():
    pts = [(t, 10.0 * t) for t in range(50)]
    pts[10] = (10, 1e9)
    pts[40] = (40, -1e9)
    assert am.theil_sen(pts) == pytest.approx(10.0)


def test_theil_sen_even_pair_count_takes_middle_mean():
    # 4 points -> 6 pairwise slopes 1, 1, 2, 1, 2.5, 4 -> sorted middle two (1 + 2) / 2
    assert am.theil_sen([(0, 0), (1, 1), (2, 2), (3, 6)]) == pytest.approx(1.5)
    # 3 points -> 3 slopes 1, 2, 3 (odd): the middle one
    assert am.theil_sen([(0, 0), (1, 1), (2, 4)]) == pytest.approx(2.0)


def test_theil_sen_degenerate():
    assert am.theil_sen([(5, 1.0)]) is None
    assert am.theil_sen([(5, 1.0), (5, 2.0)]) is None


def test_thin_bounds_points_and_keeps_first():
    pts = list(range(1000))
    t = am.thin(pts)
    assert len(t) <= am.THIN_MAX and t[0] == 0 and t[1] - t[0] == 3
    assert am.thin(list(range(400))) == list(range(400))


def test_mib_day():
    assert am.mib_day(am.MIB / am.DAY) == pytest.approx(1.0)
    assert am.mib_day(None) is None


def test_spearman_monotone_and_ties():
    assert am.spearman([1, 2, 3, 4], [10, 20, 30, 1000]) == pytest.approx(1.0)
    assert am.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert am.ranks([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]
    # x has a tie: rho from average ranks = 0.9486832980505138
    assert am.spearman([1, 2, 2, 3], [1, 2, 3, 4]) == pytest.approx(0.9486832980505138)


def test_spearman_degenerate():
    assert am.spearman([1, 1, 1], [1, 2, 3]) is None
    assert am.spearman([1, 2], [1, 2]) is None


# --- epochs on the real 11-24 restarts ---
def test_restart_instants_real_validator(hist):
    got = [am.ts_iso(r) for r in am.restart_instants(hist[0][V]["uptime"])]
    assert got == [
        "2026-11-21T08:53Z",
        "2026-11-24T09:59Z",
        "2026-11-24T11:22Z",
        "2026-11-24T14:48Z",
        "2026-11-24T16:08Z",
    ]


def test_restart_jitter_is_not_a_restart(hist):
    up = dict(hist[0][V]["uptime"])
    t = sorted(up)[300]
    up[t] -= 500  # stale/jittered sample: restart instant moves 500 s < 600 s
    assert len(am.restart_instants(up)) == len(am.restart_instants(hist[0][V]["uptime"]))


def test_split_epochs_real_validator(hist):
    ep = am.split_epochs(hist[0][V]["memory_current"], hist[0][V]["uptime"])
    starts = [am.ts_iso(s) for s, _ in ep]
    assert starts == [
        "2026-11-21T08:53Z",
        "2026-11-24T09:59Z",
        "2026-11-24T11:22Z",
        "2026-11-24T14:48Z",
        "2026-11-24T16:08Z",
    ]
    assert sum(len(t) for _, t in ep) == len(hist[0][V]["memory_current"])
    for start, tss in ep:
        assert all(t >= start for t in tss)


def test_split_epochs_memory_drop_without_uptime(hist):
    cur = hist[0][V]["memory_current"]
    # without uptime, only drops > 30 % split: the real 10:00->10:05 fall 1132 -> 868 MiB (23 %) does not
    assert len(am.split_epochs(cur, {})) == 1 + sum(
        1 for a, b in zip(sorted(cur), sorted(cur)[1:], strict=False) if cur[b] < 0.7 * cur[a]
    )
    t = sorted(cur)
    cut = dict(cur)
    for ts in t[100:]:
        cut[ts] = cur[ts] * 0.5  # a 50 % fall at t[100]
    ep = am.split_epochs(cut, {})
    assert any(s == t[100] - 1 for s, _ in ep)


def test_drop_ignored_where_uptime_exists(hist):
    cur, up = dict(hist[0][V]["memory_current"]), hist[0][V]["uptime"]
    t = [ts for ts in sorted(cur) if ts in up]
    cur[t[200]] = cur[t[199]] * 0.1
    assert len(am.split_epochs(cur, up)) == len(am.split_epochs(hist[0][V]["memory_current"], up))


# --- classification branches ---
def test_real_validator_epoch_untracked_heap(hist):
    h, obj = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    r = am.classify(fit, h[V]["memory_current"], h[V]["stat:anon"], fk_of(h, V), obj[V], am.MIN_N_HISTORY)
    assert r["class"] == "UNTRACKED-HEAP"
    assert r["n"] >= am.MIN_N_HISTORY and r["G"] >= am.NO_GROWTH_MIB_DAY
    assert r["S_hi"] < am.TRACKED_SHARE * r["A"]


def test_real_sentry_epoch_untracked_heap(hist):
    h, obj = hist
    fit = epoch_fit(h, S, "2026-11-24T16:06Z")
    r = am.classify(fit, h[S]["memory_current"], h[S]["stat:anon"], fk_of(h, S), obj[S], am.MIN_N_HISTORY)
    assert r["class"] == "UNTRACKED-HEAP"


def test_tracked_when_objects_follow_anon(hist):
    # transformation: SHAMapInnerNode count := anon / 1100 (upper bound) -> S_hi == A, rho == 1
    h, _ = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    anon = h[V]["stat:anon"]
    obj = {t: {"SHAMapInnerNode": anon[t] / 1100} for t in fit}
    r = am.classify(fit, h[V]["memory_current"], anon, fk_of(h, V), obj, am.MIN_N_HISTORY)
    assert r["class"] == "TRACKED"
    assert r["rho"] == pytest.approx(1.0) and r["S_hi"] == pytest.approx(r["A"], rel=1e-6)
    assert r["top_types"][0][0] == "SHAMapInnerNode"


def test_tracked_needs_rho_too(hist):
    # transformation: SHAMapInnerNode count := anon / 1100 plus a period-3 offset (0, +X, -X) far larger
    # than the epoch's anon range: the slope still matches A, but the ranks follow the offset (rho < 0.6)
    h, _ = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    anon = h[V]["stat:anon"]
    x = 20 * (anon[fit[-1]] - anon[fit[0]]) / 1100
    obj = {t: {"SHAMapInnerNode": anon[t] / 1100 + (0, x, -x)[i % 3]} for i, t in enumerate(fit)}
    r = am.classify(fit, h[V]["memory_current"], anon, fk_of(h, V), obj, am.MIN_N_HISTORY)
    assert r["S_hi"] >= am.TRACKED_SHARE * r["A"] and r["rho"] < am.TRACKED_RHO
    assert r["class"] == "UNTRACKED-HEAP"


def test_tracked_rotated_series_is_not_tracked(hist):
    # rotated halves (a drop in the middle): neither slope nor rank order follow anon
    h, _ = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    anon = h[V]["stat:anon"]
    vals = [anon[t] / 1100 for t in fit]
    half = len(vals) // 2
    perm = vals[half:] + vals[:half]
    obj = {t: {"SHAMapInnerNode": v} for t, v in zip(fit, perm, strict=True)}
    r = am.classify(fit, h[V]["memory_current"], anon, fk_of(h, V), obj, am.MIN_N_HISTORY)
    assert r["class"] == "UNTRACKED-HEAP"


def test_file_kernel_when_file_grows(hist):
    # transformation: fk := memory.current (all growth outside anon)
    h, obj = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    cur = h[V]["memory_current"]
    r = am.classify(fit, cur, h[V]["stat:anon"], dict(cur), obj[V], am.MIN_N_HISTORY)
    assert r["class"] == "FILE/KERNEL"


def test_file_kernel_boundary_is_inclusive(hist):
    h, obj = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    cur = h[V]["memory_current"]
    fk = {t: 0.5 * cur[t] for t in fit}  # FK == 0.5 * G exactly
    r = am.classify(fit, cur, h[V]["stat:anon"], fk, obj[V], am.MIN_N_HISTORY)
    assert r["FK"] == pytest.approx(0.5 * r["G"]) and r["class"] == "FILE/KERNEL"


def test_no_growth_on_flat_series(hist):
    # transformation: memory.current := its first post-warm-up value + real minus-trend noise (flat)
    h, obj = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    cur = h[V]["memory_current"]
    flat = {t: cur[fit[0]] + (cur[t] - cur[fit[0]]) * 0.01 for t in fit}
    r = am.classify(fit, flat, h[V]["stat:anon"], fk_of(h, V), obj[V], am.MIN_N_HISTORY)
    assert r["class"] == "NO-GROWTH" and r["G"] < am.NO_GROWTH_MIB_DAY


def test_insufficient_data_short_epoch(hist):
    h, obj = hist
    # README: history needs n >= 144 (12 h of 5-min samples); literal on purpose
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")[:143]
    r = am.classify(fit, h[V]["memory_current"], h[V]["stat:anon"], fk_of(h, V), obj[V], am.MIN_N_HISTORY)
    assert r["class"] == "INSUFFICIENT-DATA" and r["G"] is None
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")[:144]
    r = am.classify(fit, h[V]["memory_current"], h[V]["stat:anon"], fk_of(h, V), obj[V], am.MIN_N_HISTORY)
    assert r["class"] != "INSUFFICIENT-DATA"


def test_insufficient_data_warmup_only_epochs(hist):
    h, obj = hist
    for start in ("2026-11-24T09:59Z", "2026-11-24T11:22Z", "2026-11-24T14:48Z"):
        assert epoch_fit(h, V, start) == []


def test_insufficient_data_without_object_counts(hist):
    h, _ = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    r = am.classify(fit, h[V]["memory_current"], h[V]["stat:anon"], fk_of(h, V), {}, am.MIN_N_HISTORY)
    assert r["class"] == "INSUFFICIENT-DATA" and "object counts" in r["why"]


def test_live_minimum_is_60(hist):
    h, obj = hist
    fit = epoch_fit(h, V, "2026-11-24T16:08Z")
    args = (h[V]["memory_current"], h[V]["stat:anon"], fk_of(h, V), obj[V], am.MIN_N_LIVE)
    assert am.classify(fit[:59], *args)["class"] == "INSUFFICIENT-DATA"
    assert am.classify(fit[:60], *args)["class"] != "INSUFFICIENT-DATA"


def test_bounds_table():
    assert am.bounds("SHAMapInnerNode") == (200, 1100)
    assert am.bounds("STInteger<unsigned int>") == (16, 128)
    assert am.bounds("STBitString<256>") == (16, 128)
    assert am.bounds("SomethingNew") == (16, 4096)


# --- live samples (real dry-run capture) ---
def test_parse_samples_real():
    for host in ("validator", "sentry"):
        ss = am.parse_samples(os.path.join(LIVE, f"{host}.samples.txt"))
        assert len(ss) == 3
        s = ss[0]
        assert s["current"] > s["stat"]["anon"] > 0
        assert s["smaps"]["Anonymous"] > 0 and s["status"]["Threads"] > 0
        assert s["smaps"]["Rss"] % 1024 == 0
        assert len(s["cid"]) == 64 and s["pid"].isdigit()
        assert all(
            set(x) >= {"slab", "file", "kernel_stack", "pagetables", "percpu", "sock"} for x in [s["stat"]]
        )
        assert [x["ts"] for x in ss] == sorted(x["ts"] for x in ss)


def test_started_epoch():
    assert am.ts_iso(am.started_epoch("2026-11-24T16:08:15.907959686Z")) == "2026-11-24T16:08Z"


def test_live_short_window_is_insufficient(tmp_path):
    for host in ("validator", "sentry"):
        (tmp_path / f"{host}.samples.txt").write_text(open(os.path.join(LIVE, f"{host}.samples.txt")).read())
    os.symlink(HIST, tmp_path / "prom")
    _lh, lobj = am.load_history(str(tmp_path / "prom"))
    res = am.analyze_live(str(tmp_path), lobj)
    for host in ("validator", "sentry"):
        assert [r["class"] for r in res[host]] == ["INSUFFICIENT-DATA"]
        mn, md, mx = res[host][0]["process_anon_share"]
        assert 0.5 < mn <= md <= mx <= 1.0


# --- report: end to end, deterministic ---
def test_report_byte_identical(tmp_path):
    outs = []
    for i in (1, 2):
        rep, js = tmp_path / f"R{i}.md", tmp_path / f"r{i}.json"
        assert am.main(["--history", HIST, "--report", str(rep), "--json", str(js)]) == 0
        outs.append((rep, js))
    assert filecmp.cmp(outs[0][0], outs[1][0], shallow=False)
    assert filecmp.cmp(outs[0][1], outs[1][1], shallow=False)
    text = outs[0][0].read_text()
    assert "**UNTRACKED-HEAP**" in text and "not validator-specific" in text
    assert "recommendation only" in text
