"""Unit tests for claims.py on a synthetic report/baseline pair (standard library unittest)."""

import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import claims  # noqa: E402

# family -> (payload, state delta, floor, p50 ns at sample 20, p95 ns at sample 38)
DATA = {
    "transparent": (11022, -1, 22, 217026, 239631),
    "everyday": (14986, 48, 30, 293531, 324127),
    "root_payment": (69684, 17, 266, 1734128, 1770995),
    "fastpay_certificate": (48577, 49436, 35, 1486366, 1577704),
    "fastpay_unwrap": (44696, 41600, 28, 1333147, 1358202),
    "fastswap": (183049, 9405, 2, 19541347, 23173134),
    "nav_reserve": (14801, 4965, 37, 325362810, 328149691),
    "nav_mint": (11465, 3901, 23, 654024, 710139),
    "orchard": (18929, 4010, 0, 19866307, 33455263),
    "asset_orchard_swap": (20999, 4063, 0, 77689671, 95088822),
    "asset_orchard_egress": (16488, 67, 0, 77477582, 82942789),
    "nft_mint": (11264, 892, 32, 243145, 286801),
    "nft_offer": (11205, -207, 22, 264298, 420612),
    "governance": (22538, 23160, 0, 1478205, 3118384),
}


def baseline_rows():
    for fam, (pay, delta, floor, p50, p95) in DATA.items():
        ns = sorted(
            [p50 - 1000 + i for i in range(19)]
            + [p50]
            + [p50 + i for i in range(1, 18)]
            + [p95, p95 + 1, p95 + 2]
        )
        assert ns[19] == p50 and ns[37] == p95
        yield {
            "current_min_fee_atoms": floor,
            "family": fam,
            "p50_ms": p50 / 1e6,
            "p95_ms": p95 / 1e6,
            "payload_bytes": pay,
            "samples": 40,
            "sorted_ns": ns,
            "state_delta_bytes": delta,
            "warmup": 3,
        }


def report_text():
    ref = DATA["transparent"][3]
    lines = [
        "# r",
        "",
        "x",
        "",
        "**Price reserve verification separately from minting.** The NAVCoin reserve "
        "submission took 325.36 ms at the median, 1,499× a transparent transfer, yet its floor was only 37 "
        "atoms versus 22. The FastPay certificate added the most serialized state at 49,436 bytes. Each "
        "measured Orchard path accepted zero fees.",
        "",
    ]
    for label, fam in claims.ROWS.items():
        pay, delta, floor, p50, p95 = DATA[fam]
        lines.append(
            f"| {label} | {pay:,} | {claims.signed(delta)} | {p50 / 1e6:.3f} | {p95 / 1e6:.3f} | {floor} | "
            f"{p50 / ref:,.2f}× | tier |"
        )
    lines += [
        "",
        "The shared host ran one benchmark test at a time with eight Rayon workers configured.",
        "",
        "Each of 14 cases resets to its own small parent for three warm-ups and 40 timed successes "
        "(560 observations). The nearest-rank p50 and p95 are samples 20 and 38.",
    ]
    return "\n".join(lines) + "\n"


class Claims(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.base = os.path.join(d.name, "b.jsonl")
        with open(self.base, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r, sort_keys=True) + "\n" for r in baseline_rows())
        self.script = os.path.join(d.name, "run")
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write("#!/usr/bin/env bash\nset -euo pipefail\nexport RAYON_NUM_THREADS=8\n")

    def run_claims(self, text):
        rep = os.path.join(self.dir, "r.md")
        with open(rep, "w", encoding="utf-8") as fh:
            fh.write(text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = claims.main([rep, self.base, self.script])
        return rc, out.getvalue()

    def test_consistent_report_has_no_discrepancy(self):
        rc, out = self.run_claims(report_text())
        self.assertEqual(rc, 0)
        self.assertIn("CLAIMS total=99 discrepancies=0", out)

    def test_changed_table_cell_is_a_discrepancy(self):
        rc, out = self.run_claims(report_text().replace("| 325.363 |", "| 325.364 |"))
        self.assertEqual(rc, 0)
        self.assertIn('CLAIM table.nav_reserve.p50 report L13 "325.364" recomputed=325.363', out)
        self.assertIn("discrepancies=1", out)

    def test_changed_headline_is_a_discrepancy(self):
        rc, out = self.run_claims(report_text().replace("1,499×", "1,500×"))
        self.assertEqual(rc, 0)
        line = next(x for x in out.splitlines() if x.startswith("CLAIM headline.nav_reserve_ratio "))
        self.assertTrue(line.endswith("-> DISCREPANCY"), line)
        self.assertIn("discrepancies=1", out)

    def test_rayon_value_checked(self):
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write("export RAYON_NUM_THREADS=4\n")
        rc, out = self.run_claims(report_text())
        self.assertIn("CLAIM method.rayon report L", out)
        self.assertIn("recomputed=RAYON_NUM_THREADS=4 from run L1 -> DISCREPANCY", out)

    def test_missing_row_is_structure_error(self):
        rc, out = self.run_claims(report_text().replace("| NFT · mint |", "| NFT mint |"))
        self.assertEqual(rc, 1)
        self.assertIn("STRUCTURE_ERROR report: '| NFT · mint |' found on 0 lines", out)


if __name__ == "__main__":
    unittest.main()
