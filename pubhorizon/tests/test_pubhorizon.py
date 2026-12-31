"""Offline tests for pubhorizon/ (stdlib unittest; no network: every RPC answer is a stub).

Run: python3 -I -m unittest discover -s pubhorizon/tests -v   (pytest collects the same TestCase classes)
"""

import contextlib
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect_horizon as C  # noqa: E402
import lib_horizon as L  # noqa: E402
import map_reports as M  # noqa: E402
import probe_edges as P  # noqa: E402
import summarize_horizon as S  # noqa: E402

H1 = "A" * 64
H2 = "B" * 64


# --- complete_ledgers parsing and the held() boundary -------------------------------------------------


class TmpCase(unittest.TestCase):
    """unittest stand-in for pytest's tmp_path: a fresh directory per test."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp_path = Path(d.name)


class TestSegments(unittest.TestCase):
    def test_parse_segments(self):
        cases = [
            ("9250054-9341352", [(9250054, 9341352)]),
            ("20-30,5-9,12", [(5, 9), (12, 12), (20, 30)]),
            (" 7 ", [(7, 7)]),
            ("", []),
            (None, []),
            ("empty", []),
        ]
        for text, segs in cases:
            with self.subTest(text=text):
                self.assertEqual(L.parse_segments(text), segs)

    def test_parse_segments_rejects_malformed(self):
        for bad in ["5-", "9-5", "1,,2", "a-b", "-3"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                L.parse_segments(bad)


class TestBounds(unittest.TestCase):
    def test_floor_tip_uses_lowest_and_highest_segment(self):
        assert L.floor_tip(L.parse_segments("20-30,5-9")) == (5, 30)
        assert L.floor_tip([]) == (None, None)

    def test_held_bounds_are_inclusive_and_gaps_are_not_held(self):
        segs = L.parse_segments("100-200,300-400")
        assert L.held(100, segs) and L.held(200, segs) and L.held(300, segs) and L.held(400, segs)
        assert not L.held(99, segs)  # floor - 1
        assert not L.held(250, segs)  # inside the gap between segments
        assert not L.held(401, segs)  # tip + 1

    def test_inside_needs_the_whole_range_in_one_segment(self):
        segs = L.parse_segments("100-200,300-400")
        assert M.inside(100, 200, segs)
        assert not M.inside(99, 150, segs)
        assert not M.inside(150, 350, segs)  # spans the gap
        assert not M.inside(350, 401, segs)


# --- rpc retry/backoff ---------------------------------------------------------------------------------


class FakeResp:
    def __init__(self, doc):
        self.body = json.dumps(doc).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def patch(case, obj, name, value):
    """monkeypatch.setattr for unittest (Python 3.10 has no TestCase.enterContext)."""
    p = mock.patch.object(obj, name, value)
    p.start()
    case.addCleanup(p.stop)


class TestRpc(unittest.TestCase):
    def test_rpc_retries_transient_and_returns_definite_errors(self):
        answers = [
            {"result": {"status": "error", "error": "tooBusy"}},
            {"result": {"status": "error", "error": "lgrNotFound"}},
        ]
        patch(self, L.urllib.request, "urlopen", lambda req, timeout: FakeResp(answers.pop(0)))
        slept = []
        result, attempts, errors = L.rpc("http://stub", "ledger", {}, sleep=slept.append)
        assert result == {"status": "error", "error": "lgrNotFound"}
        assert attempts == 2 and errors == ["rpc tooBusy"] and slept == [2.0]

    def test_rpc_gives_up_after_retries(self):
        def boom(req, timeout):
            raise TimeoutError("slow")

        patch(self, L.urllib.request, "urlopen", boom)
        slept = []
        result, attempts, errors = L.rpc("http://stub", "ledger", {}, retries=3, sleep=slept.append)
        assert result is None and attempts == 3 and len(errors) == 3 and slept == [2.0, 4.0]


# --- collector: summary and torn-tail resume ----------------------------------------------------------


class TestCollector(TmpCase):
    def test_summarize_whitelists_and_parses(self):
        res = {
            "info": {
                "complete_ledgers": "10-20,30-40",
                "build_version": "1.0.9",
                "server_state": "full",
                "peers": 9,
                "pubkey_node": "n9secret",
                "validated_ledger": {"seq": 40, "hash": H1},
            }
        }
        s = C.summarize(res)
        assert "pubkey_node" not in s
        assert s["segments"] == [[10, 20], [30, 40]] and (s["floor"], s["tip"]) == (10, 40)
        assert C.summarize({"status": "error", "error": "noNetwork"}) == {"rpc_error": "noNetwork"}
        assert "parse_error" in C.summarize({"info": {"complete_ledgers": "9-5"}})
        assert C.summarize(None) is None

    def test_load_done_cuts_a_torn_tail(self):
        p = self.tmp_path / "h.jsonl"
        p.write_bytes(b'{"slot": 0}\n{"slot": 1}\n{"slo')
        done, torn = C.load_done(str(p))
        assert done == {0, 1} and torn == 5
        assert p.read_bytes() == b'{"slot": 0}\n{"slot": 1}\n'
        assert C.load_done(str(self.tmp_path / "missing.jsonl")) == (set(), 0)


# --- edge probes ---------------------------------------------------------------------------------------


def stub_ledger_rpc(segs, txhash=lambda n: H2 if n % 3 == 0 else "0" * 64):
    """`ledger` answers for a server holding `segs`: header for held ledgers, lgrNotFound otherwise."""

    def rpc(url, method, params):
        n = params["ledger_index"]
        if not L.held(n, segs):
            return {"status": "error", "error": "lgrNotFound"}, 1, []
        led = {"ledger_index": str(n), "ledger_hash": f"{n:064X}", "transaction_hash": txhash(n)}
        if params.get("transactions"):
            led["transactions"] = ["T1", "T2"]
        return {"ledger": led}, 1, []

    return rpc


class TestProbes(TmpCase):
    def test_probe_edges_floor_minus_one_missing_floor_present(self):
        segs = [(100, 200)]
        out = (self.tmp_path / "p.jsonl").open("w")
        pr = P.Prober("http://stub", out, 0, sleep=lambda s: None, rpc=stub_ledger_rpc(segs))
        P.run(pr, [100], (100, 200), gaps=5, seed=1, scan=10)
        out.close()
        rows = [json.loads(x) for x in (self.tmp_path / "p.jsonl").read_text().splitlines()]
        edge = {r["ledger"]: r["status"] for r in rows if r["kind"] == "edge"}
        assert edge == {99: "lgrNotFound", 100: "present", 101: "present"}
        txnear = [r for r in rows if r["kind"] == "txnear"]
        assert len(txnear) == 1 and txnear[0]["ledger"] == 102 and txnear[0]["tx_count"] == 2
        gaps = [r for r in rows if r["kind"] == "gap"]
        assert len(gaps) == 5 and all(r["status"] == "present" and r["index_matches"] for r in gaps)

    def test_probe_gap_sample_reports_a_hole(self):
        out = (self.tmp_path / "p.jsonl").open("w")
        pr = P.Prober(
            "http://stub", out, 0, sleep=lambda s: None, rpc=stub_ledger_rpc([(100, 149), (151, 200)])
        )
        pr.get("gap", 100, 150)
        out.close()
        row = json.loads((self.tmp_path / "p.jsonl").read_text())
        assert row["status"] == "lgrNotFound" and "ledger_hash" not in row

    def test_in_range_lgrnotfound_is_reasked_and_every_answer_kept(self):
        answers = {100: ["lgrNotFound", "present"], 99: ["lgrNotFound"], 150: ["lgrNotFound"] * 5}
        calls = []

        def rpc(url, method, params):
            n = params["ledger_index"]
            calls.append(n)
            seq = answers[n]
            status = seq.pop(0) if len(seq) > 1 else seq[0]
            if status != "present":
                return {"status": "error", "error": status}, 1, []
            return {"ledger": {"ledger_index": str(n), "ledger_hash": f"{n:064X}"}}, 1, []

        pauses = []
        out = (self.tmp_path / "p.jsonl").open("w")
        pr = P.Prober("http://stub", out, 1.0, sleep=pauses.append, rpc=rpc, reask=2, reask_pause=5.0)
        assert pr.get("edge", 100, 99)["status"] == "lgrNotFound"
        assert pr.get("edge", 100, 100)["status"] == "present"
        assert pr.get("gap", 100, 150)["status"] == "lgrNotFound"
        out.close()
        rows = [json.loads(x) for x in (self.tmp_path / "p.jsonl").read_text().splitlines()]
        got = [(r["ledger"], r["reask"], r["status"]) for r in rows]
        assert got == [
            (99, 0, "lgrNotFound"),
            (100, 0, "lgrNotFound"),
            (100, 1, "present"),
            (150, 0, "lgrNotFound"),
            (150, 1, "lgrNotFound"),
            (150, 2, "lgrNotFound"),
        ]
        assert calls == [99, 100, 100, 150, 150, 150] and pr.requests == 6
        assert pauses == [1.0, 5.0, 1.0, 5.0, 5.0]

    def test_gap_sample_is_seeded(self):
        a = sorted(random.Random(7).randint(1, 10**6) for _ in range(5))
        b = sorted(random.Random(7).randint(1, 10**6) for _ in range(5))
        assert a == b

    def test_floors_and_range_skips_failed_samples(self):
        p = self.tmp_path / "h.jsonl"
        rows = [
            {"slot": 0, "public": {"ok": True, "info": {"floor": 10, "tip": 50}}},
            {"slot": 1, "public": {"ok": False, "info": None}},
            {"slot": 2, "public": {"ok": True, "info": {"floor": 12, "tip": 60}}},
        ]
        p.write_text("".join(json.dumps(r) + "\n" for r in rows))
        assert P.floors_and_range(str(p)) == ([10, 12], (12, 60))


# --- report mapping: regexes ---------------------------------------------------------------------------


def refs(text):
    small = []
    got = [(k, lo, hi) for k, lo, hi, _ in M.extract_refs(text, small)]
    return got, small


class TestRegexes(unittest.TestCase):
    def test_regex_counted_range_single_json(self):
        assert refs("ledgers 7137 (8463377..8470513)")[0] == [("COUNTED", 8463377, 8470513)]
        assert refs("Ledgers observed: **28561** (7390454–7419014)")[0] == [("COUNTED", 7390454, 7419014)]
        assert refs("ledgers 8300055-8375832")[0] == [("RANGE", 8300055, 8375832)]
        assert refs("ledgers 8,375,832 to 8,300,055")[0] == [("RANGE", 8300055, 8375832)]
        assert refs("ledger **8733764**")[0] == [("SINGLE", 8733764, 8733764)]
        assert refs("last_ledger=7474933")[0] == [("SINGLE", 7474933, 7474933)]
        assert refs('{"validated_seq": 9341764}')[0] == [("JSON", 9341764, 9341764)]

    def test_regex_dates_and_counts_are_not_ledgers(self):
        got, small = refs("ledger 7570042 (2026-10-21) and ledgers | 23078 and ledgers, 2026-12")
        assert got == [("SINGLE", 7570042, 7570042)]
        assert len(small) == 2

    def test_regex_ledger_word_inside_identifier_is_not_matched(self):
        assert refs("subledger 8000000")[0] == []

    def test_bare_numbers_lists_only_unconsumed_in_range(self):
        text = "ledger 8000001 and 8000002 and 12345678 and 9999999"
        consumed = []
        M.extract_refs(text, [], consumed)
        assert M.bare_numbers(text, consumed, tip=9000000) == [8000002]


# --- report mapping: classes, spots, verdicts, offline -------------------------------------------------


class TestClassify(unittest.TestCase):
    def test_classify_four_classes_at_the_floor(self):
        segs = [(100, 200)]
        assert M.classify([], segs) == ("NO_LEDGER_REFS", 0, 0)
        assert M.classify([(100, 100), (200, 200)], segs) == ("PUBLIC_RECHECKABLE", 2, 0)
        assert M.classify([(99, 99), (150, 150)], segs) == ("PARTIAL", 1, 1)
        assert M.classify([(99, 99), (201, 201)], segs) == ("COMMITTED_DATA_ONLY", 0, 2)

    def test_pick_spots_lowest_middle_highest(self):
        assert M.pick_spots([5, 1, 3], 3) == [1, 3, 5]
        assert M.pick_spots(list(range(10)), 3) == [0, 5, 9]
        assert M.pick_spots(list(range(10)), 2) == [0, 9]
        assert M.pick_spots([], 3) == []

    def test_verdict(self):
        assert M.verdict({H1}, "present", H1.lower()) == "MATCH"
        assert M.verdict({H1}, "present", H2) == "MISMATCH"
        assert M.verdict({H1, H2}, "present", H1) == "AMBIGUOUS_COMMITTED"
        assert M.verdict({H1}, "lgrNotFound", None) == "lgrNotFound"

    def test_hash_pairs_needs_seq_and_hex_hash(self):
        out = {}
        M.hash_pairs(
            [
                {"ledger_index": "101", "ledger_hash": H1},
                {"seq": 102, "hash": "short"},
                {"x": {"seq": 103, "hash": H2}},
            ],
            out,
        )
        assert out == {101: {H1}, 103: {H2}}


def make_repo(tmp_path, committed_hash):
    (tmp_path / "reprocheck").mkdir()
    (tmp_path / "reprocheck" / "manifest.tsv").write_text(
        "report\tfolder\nold/REPORT.md\told\nnew/REPORT.md\tnew\nnone/REPORT.md\tnone\n"
    )
    for f, body in {
        "old": "ledgers 50-60 analysed: ledger 1000050",
        "new": "ledgers 1000150-1000160",
        "none": "endpoint study, no ledger index",
    }.items():
        (tmp_path / f).mkdir()
        (tmp_path / f / "REPORT.md").write_text(body)
    data = tmp_path / "pubhorizon" / "data"
    data.mkdir(parents=True)
    sample = {
        "slot": 0,
        "kind": "sample",
        "due": "2026-12-30T01:20:00Z",
        "public": {
            "ok": True,
            "info": {
                "segments": [[1000100, 1000200]],
                "validated_seq": 1000155,
                "validated_hash": committed_hash,
            },
        },
    }
    (data / "horizon.jsonl").write_text(json.dumps(sample) + "\n")
    ov = {"folders": {"pubhorizon": {"sources": ["pubhorizon/data/horizon.jsonl"]}}}
    (tmp_path / "overrides.json").write_text(json.dumps(ov))
    return tmp_path


def no_network(*a):
    raise AssertionError("the offline path touched the network")


def run_map(root, offline, rpc=no_network):
    argv = [
        "--root", str(root), "--overrides", str(root / "overrides.json"),
        "--horizon", str(root / "pubhorizon/data/horizon.jsonl"),
        "--spot-file", str(root / "spot.jsonl"), "--out", str(root / "out"),
        "--public", "http://stub", "--pause", "0",
    ]  # fmt: skip
    args = M.parser().parse_args(argv + (["--offline"] if offline else []))
    return M.build(args, rpc=rpc, sleep=lambda s: None)


def store(root, spots):
    rows = [json.dumps({k: v for k, v in s.items() if k != "verdict"}) + "\n" for s in spots]
    (root / "spot.jsonl").write_text("".join(rows))


STUB_HASH = f"{1000155:064X}"  # what stub_ledger_rpc returns for the horizon sample's validated_seq


class TestBuildOffline(TmpCase):
    def test_build_online_then_offline_rederives_identically(self):
        root = make_repo(self.tmp_path, STUB_HASH)
        doc, spots = run_map(root, False, rpc=stub_ledger_rpc([(1000100, 1000200)]))
        cls = {f["folder"]: f["class"] for f in doc["folders"]}
        assert cls == {
            "old": "COMMITTED_DATA_ONLY",
            "new": "PUBLIC_RECHECKABLE",
            "none": "NO_LEDGER_REFS",
            "pubhorizon": "PUBLIC_RECHECKABLE",
        }
        assert [(s["folder"], s["ledger"], s["verdict"]) for s in spots] == [("pubhorizon", 1000155, "MATCH")]
        store(root, spots)
        doc2, spots2 = run_map(root, True)
        assert doc2 == doc and [s["verdict"] for s in spots2] == ["MATCH"]

    def test_manifest_row_for_pubhorizon_is_not_mapped_twice(self):
        # reprocheck/manifest.tsv may list pubhorizon/REPORT.md itself; build() appends pubhorizon once anyway
        root = make_repo(self.tmp_path, STUB_HASH)
        doc, spots = run_map(root, False, rpc=stub_ledger_rpc([(1000100, 1000200)]))
        m = root / "reprocheck" / "manifest.tsv"
        m.write_text(m.read_text() + "pubhorizon/REPORT.md\tpubhorizon\n")
        doc2, spots2 = run_map(root, False, rpc=stub_ledger_rpc([(1000100, 1000200)]))
        assert [f["folder"] for f in doc2["folders"]].count("pubhorizon") == 1
        assert doc2 == doc and spots2 == spots

    def test_offline_detects_changed_committed_hash(self):
        root = make_repo(self.tmp_path, STUB_HASH)
        _, spots = run_map(root, False, rpc=stub_ledger_rpc([(1000100, 1000200)]))
        store(root, spots)
        h = root / "pubhorizon/data/horizon.jsonl"
        h.write_text(h.read_text().replace(STUB_HASH, H2))
        with self.assertRaisesRegex(SystemExit, "committed hash changed"):
            run_map(root, True)

    def test_mismatching_public_hash_is_reported(self):
        root = make_repo(self.tmp_path, H1)
        _, spots = run_map(root, False, rpc=stub_ledger_rpc([(1000100, 1000200)]))
        assert [s["verdict"] for s in spots] == ["MISMATCH"]

    def test_spot_outside_horizon_is_never_fetched(self):
        root = make_repo(self.tmp_path, STUB_HASH)
        calls = []
        rpc = stub_ledger_rpc([(1000100, 1000200)])
        doc, _ = run_map(root, False, rpc=lambda u, m, p: calls.append(p["ledger_index"]) or rpc(u, m, p))
        assert calls == [1000155]


# --- window summary ------------------------------------------------------------------------------------


def srow(slot, pub, own, kind="sample"):
    """A collector row; pub/own = (floor, tip, segments, seq, hash) or None for a failed query."""

    def side(v):
        if v is None:
            return {"ok": False, "retries": 4, "errors": ["timeout: slow"] * 5, "info": None}
        f, t, segs, seq, h = v
        info = {"floor": f, "tip": t, "segments": segs, "validated_seq": seq, "validated_hash": h}
        info.update(build_version="1.0.9", server_state="full")
        return {"ok": True, "retries": 0, "errors": [], "info": info}

    due = f"2026-12-30T{1 + slot // 6:02d}:{slot % 6}0:00Z"
    if kind == "missed":
        return {"slot": slot, "due": due, "kind": "missed"}
    return {"slot": slot, "due": due, "kind": "sample", "public": side(pub), "own": side(own)}


class TestSummary(TmpCase):
    def test_floors_changes_failures_and_missed_slots(self):
        rows = [
            srow(0, (100, 200, [[100, 200]], 200, H1), (150, 200, [[150, 200]], 200, H1)),
            srow(1, None, (150, 210, [[150, 210]], 210, H2)),
            srow(2, kind="missed", pub=None, own=None),
            srow(3, (120, 230, [[120, 150], [160, 230]], 230, H1), (170, 231, [[170, 231]], 231, H2)),
            srow(4, (100, 240, [[100, 240]], 240, H1), (180, 240, [[180, 240]], 240, H2)),
        ]
        s = S.summarize(list(reversed(rows)))  # input order does not matter
        pub = s["public"]
        self.assertEqual((s["rows"], s["samples"], s["missed_slots"]), (5, 4, [2]))
        self.assertTrue(s["slots_contiguous_from_0"])
        self.assertEqual((pub["samples_ok"], pub["samples_failed"], pub["retries"]), (3, 1, 4))
        self.assertEqual(pub["failed_attempts_by_error"], {"timeout": 5})
        self.assertEqual([(f["floor"], f["samples"]) for f in pub["floors"]], [(100, 2), (120, 1)])
        self.assertEqual(pub["floor_changes"], 2)  # 100 -> 120 -> 100
        self.assertEqual((pub["max_segments"], pub["multi_segment_slots"]), (2, [3]))
        self.assertEqual((pub["tip_min"], pub["tip_max"], pub["history_depth_min"]), (200, 240, 101))
        self.assertEqual(pub["ledgers_per_minute"], 1.0)  # 40 ledgers over slots 0..4 = 40 minutes
        c = s["compare"]
        self.assertEqual(c["slots_both_ok"], 3)
        self.assertEqual(c["tip_diff_own_minus_public"], {0: 2, 1: 1})
        self.assertEqual((c["same_validated_seq_slots"], c["same_seq_hash_agree"]), (2, 1))
        self.assertEqual(c["same_seq_hash_disagree_slots"], [4])

    def test_output_is_deterministic(self):
        rows = [srow(i, (100, 200 + i, [[100, 200 + i]], 200 + i, H1), None) for i in range(3)]
        h = self.tmp_path / "h.jsonl"
        h.write_text("".join(json.dumps(r) + "\n" for r in rows))
        outs = []
        for n in (1, 2):
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                S.main(["--horizon", str(h), "--out", str(self.tmp_path / f"o{n}")])
            self.assertIn("rows=3 samples=3 missed=0 public_ok=3", printed.getvalue())
            outs.append([(self.tmp_path / f"o{n}" / x).read_bytes() for x in S.OUTPUTS])
        self.assertEqual(outs[0], outs[1])
        self.assertIn(b"| samples failed | 0 | 3 |", outs[0][1])

    def test_torn_or_bad_line_is_an_error(self):
        h = self.tmp_path / "h.jsonl"
        h.write_text('{"slot": 0}\n{"slo')
        with self.assertRaisesRegex(SystemExit, "h.jsonl:2: not JSON"):
            S.load(str(h))


if __name__ == "__main__":
    unittest.main()
