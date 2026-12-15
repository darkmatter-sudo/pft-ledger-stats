"""Self-test of the review harness: every mutant's old text occurs exactly once in the head run file,
the mutated file still compiles, and every mutant changes the file.

Usage: python3 -I tests/test_mutants.py <head tree>
"""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import mutants  # noqa: E402

TREE = Path(sys.argv.pop(1))
RUN = (TREE / "benchmarks/live-network/run").read_text(encoding="utf-8")


class MutantTests(unittest.TestCase):
    def test_old_text_once_and_mutant_compiles(self):
        ids = [m[0] for m in mutants.MUTANTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 5)
        for mid, old, new, _ in mutants.MUTANTS:
            with self.subTest(mutant=mid):
                self.assertEqual(RUN.count(old), 1)
                self.assertNotEqual(old, new)
                compile(RUN.replace(old, new), "run", "exec")


if __name__ == "__main__":
    unittest.main()
