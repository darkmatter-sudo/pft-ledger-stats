"""Unit tests for compare.py (standard library unittest). Run: python3 -I -m unittest discover -s tests"""

import contextlib
import csv
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import compare  # noqa: E402

FAMILIES = [
    "transparent",
    "everyday",
    "root_payment",
    "fastpay_certificate",
    "fastpay_unwrap",
    "fastswap",
    "nav_reserve",
    "nav_mint",
    "orchard",
    "asset_orchard_swap",
    "asset_orchard_egress",
    "nft_mint",
    "nft_offer",
    "governance",
]


def row(fam, scale=1.0, **over):
    base = (FAMILIES.index(fam) + 1) * 100_000
    ns = [int((base + 1000 * i) * scale) for i in range(40)]
    r = {
        "current_min_fee_atoms": 22,
        "family": fam,
        "payload_bytes": 11022,
        "samples": 40,
        "sorted_ns": ns,
        "state_delta_bytes": -1,
        "warmup": 3,
        "p50_ms": ns[19] / 1e6,
        "p95_ms": ns[37] / 1e6,
    }
    r.update(over)
    return r


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, rows):
        path = os.path.join(self.dir.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write((r if isinstance(r, str) else json.dumps(r, sort_keys=True)) + "\n")
        return path

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = compare.main(list(argv))
        return rc, out.getvalue()


class Percentile(unittest.TestCase):
    def test_nearest_rank_indices_for_40_samples(self):
        # measure.rs: samples[(percent * SAMPLES).div_ceil(100) - 1] -> samples 20 and 38 (1-based)
        self.assertEqual(compare.rank_index(50, 40), 19)
        self.assertEqual(compare.rank_index(95, 40), 37)

    def test_nearest_rank_boundaries(self):
        self.assertEqual(compare.rank_index(100, 40), 39)
        self.assertEqual(compare.rank_index(1, 40), 0)
        self.assertEqual(compare.rank_index(50, 41), 20)


class Load(Tmp):
    def test_good_file(self):
        rows = compare.load(self.write("b.jsonl", [row(f) for f in FAMILIES]))
        self.assertEqual(sorted(rows), sorted(FAMILIES))
        self.assertEqual(rows["transparent"]["line"], 1)

    def bad(self, rows, needle):
        with self.assertRaises(compare.InputError) as cm:
            compare.load(self.write("x.jsonl", rows))
        self.assertIn(needle, str(cm.exception))

    def test_13_rows_rejected(self):
        self.bad([row(f) for f in FAMILIES[:13]], "13 rows, expected 14")

    def test_15_rows_rejected(self):
        self.bad([row(f) for f in FAMILIES] + [row("transparent", family="extra")], "15 rows")

    def test_duplicate_family(self):
        self.bad([row(f) for f in FAMILIES[:13]] + [row("transparent")], "duplicate family transparent")

    def test_not_json(self):
        self.bad(["not json"] + [row(f) for f in FAMILIES[1:]], "not JSON")

    def test_missing_key(self):
        r = row("transparent")
        del r["warmup"]
        self.bad([r] + [row(f) for f in FAMILIES[1:]], "keys")

    def test_extra_key(self):
        self.bad([row("transparent", extra=1)] + [row(f) for f in FAMILIES[1:]], "keys")

    def test_wrong_p50(self):
        r = row("transparent")
        r["p50_ms"] = r["sorted_ns"][20] / 1e6  # sample 21, an off-by-one percentile
        self.bad([r] + [row(f) for f in FAMILIES[1:]], "p50_ms=")

    def test_wrong_p95(self):
        r = row("transparent")
        r["p95_ms"] = r["sorted_ns"][38] / 1e6
        self.bad([r] + [row(f) for f in FAMILIES[1:]], "p95_ms=")

    def test_unsorted(self):
        r = row("transparent")
        r["sorted_ns"][0], r["sorted_ns"][1] = r["sorted_ns"][1], r["sorted_ns"][0]
        self.bad([r] + [row(f) for f in FAMILIES[1:]], "not ascending")

    def test_sample_count_mismatch(self):
        r = row("transparent")
        r["sorted_ns"] = r["sorted_ns"][:39]
        self.bad([r] + [row(f) for f in FAMILIES[1:]], "samples=40 but 39")

    def test_no_reference_row(self):
        self.bad([row("nft_mint", family="other")] + [row(f) for f in FAMILIES[1:]], "no transparent row")


class Ranks(unittest.TestCase):
    def test_ties_share_mean_rank(self):
        self.assertEqual(compare.ranks([10, 20, 20, 30]), [1.0, 2.5, 2.5, 4.0])

    def test_spearman_identical_and_reversed(self):
        self.assertAlmostEqual(compare.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(compare.spearman([1, 2, 3, 4], [40, 30, 20, 10]), -1.0)

    def test_spearman_one_swap(self):
        # d = (0, 0, 1, -1): 1 - 6*2/(4*15) = 0.8
        self.assertAlmostEqual(compare.spearman([1, 2, 3, 4], [1, 2, 4, 3]), 0.8)


class Compare(Tmp):
    def files(self, run_rows):
        b = self.write("base.jsonl", [row(f) for f in FAMILIES])
        r = self.write("run.jsonl", run_rows)
        return b, r

    def test_identical_run(self):
        b, r = self.files([row(f) for f in FAMILIES])
        rc, out = self.run_main(b, r)
        self.assertEqual(rc, 0)
        self.assertIn("deterministic_discrepancies=0 p50_outside_tolerance=0", out)
        self.assertIn("RANK run1 spearman_p50=1.0000 identical_order=yes", out)

    def test_deterministic_mismatch_is_a_finding_not_an_error(self):
        rows = [row(f) for f in FAMILIES]
        rows[5]["state_delta_bytes"] = 9404
        b, r = self.files(rows)
        rc, out = self.run_main(b, r)
        self.assertEqual(rc, 0)
        self.assertIn("DISCREPANCY run1 fastswap state_delta_bytes -1->9404 (baseline L6, run L6)", out)
        self.assertIn("deterministic_discrepancies=1", out)

    def test_slower_hardware_is_outside_not_failure(self):
        b, r = self.files([row(f, scale=3.0) for f in FAMILIES])
        rc, out = self.run_main(b, r)
        self.assertEqual(rc, 0)
        self.assertIn("p50_outside_tolerance=14 tolerance=x2", out)
        self.assertIn("x3.000 OUTSIDE", out)
        # a uniform slowdown keeps the relative costs and the order
        self.assertIn("identical_order=yes", out)

    def test_tolerance_flag(self):
        b, r = self.files([row(f, scale=3.0) for f in FAMILIES])
        rc, out = self.run_main(b, r, "--tolerance", "3.5")
        self.assertEqual(rc, 0)
        self.assertIn("p50_outside_tolerance=0 tolerance=x3.5", out)

    def test_order_change_reported(self):
        rows = [row(f) for f in FAMILIES]
        rows[0], rows[1] = row("transparent", scale=2.5), row("everyday", scale=0.5)
        b, r = self.files(rows)
        rc, out = self.run_main(b, r)
        self.assertEqual(rc, 0)
        self.assertIn("identical_order=no positions_differing=2 transparent,everyday", out)

    def test_family_set_mismatch_is_input_error(self):
        rows = [row(f) for f in FAMILIES]
        rows[3] = row("fastpay_certificate", family="renamed")
        b, r = self.files(rows)
        rc, out = self.run_main(b, r)
        self.assertEqual(rc, 1)
        self.assertIn("INPUT_ERROR", out)
        self.assertIn("missing ['fastpay_certificate'] extra ['renamed']", out)

    def test_spread_over_three_runs(self):
        b = self.write("base.jsonl", [row(f) for f in FAMILIES])
        runs = [self.write(f"r{s}.jsonl", [row(f, scale=s) for f in FAMILIES]) for s in (1.0, 1.1, 0.9)]
        rc, out = self.run_main(b, *runs)
        self.assertEqual(rc, 0)
        self.assertIn("SPREAD transparent p50 min=0.107100 median=0.119000 max=0.130900 spread=20.00%", out)

    def test_csv(self):
        b, r = self.files([row(f) for f in FAMILIES])
        out_csv = os.path.join(self.dir.name, "out.csv")
        rc, _ = self.run_main(b, r, "--csv", out_csv)
        self.assertEqual(rc, 0)
        with open(out_csv, encoding="utf-8") as fh:
            table = list(csv.DictReader(fh))
        self.assertEqual(len(table), 14)
        self.assertEqual({t["run1_deterministic"] for t in table}, {"match"})
        self.assertIn("runs_p50_spread_pct", table[0])

    def test_missing_file(self):
        rc, out = self.run_main(os.path.join(self.dir.name, "nope.jsonl"), os.path.join(self.dir.name, "x"))
        self.assertEqual(rc, 1)
        self.assertIn("INPUT_ERROR", out)

    def test_bad_tolerance_is_usage_error(self):
        b, r = self.files([row(f) for f in FAMILIES])
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()):
            compare.main([b, r, "--tolerance", "1"])
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
