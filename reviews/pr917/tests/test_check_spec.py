"""Fixture tests for check_spec.py.

CHECK_SPEC may point at another copy of check_spec.py (mutants.py uses it).
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
TARGET = os.environ.get("CHECK_SPEC", os.path.join(HERE, "..", "check_spec.py"))

spec = importlib.util.spec_from_file_location("check_spec", TARGET)
cs = importlib.util.module_from_spec(spec)
sys.modules["check_spec"] = cs
spec.loader.exec_module(cs)


def fixture_repo():
    tmp = tempfile.mkdtemp(prefix="pr917-fixture-")
    repo = os.path.join(tmp, "repo")
    shutil.copytree(os.path.join(FIX, "repo"), repo)
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="fixture",
        GIT_AUTHOR_EMAIL="fixture@example.invalid",
        GIT_COMMITTER_NAME="fixture",
        GIT_COMMITTER_EMAIL="fixture@example.invalid",
        GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",
        GIT_COMMITTER_DATE="2026-01-01T00:00:00Z",
    )
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", "-C", repo, *args], check=True, env=env, capture_output=True)
    return tmp, repo


class CheckSpecFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.repo = fixture_repo()
        fetcher = cs.Fetcher(offline=os.path.join(FIX, "fetch.json"))
        cls.rows = cs.check(cls.repo, "HEAD", "docs/specs/spec.md", fetcher)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def find(self, kind, token, line=None):
        rows = [r for r in self.rows if r["kind"] == kind and r["token"] == token]
        if line is not None:
            rows = [r for r in rows if r["spec_line"] == line]
        self.assertTrue(rows, f"no {kind} row for {token!r} (line {line})")
        return rows[0]

    # IDs: valid, range, undefined
    def test_range_is_inclusive(self):
        ids = [r["token"] for r in self.rows if r["kind"] == "ID" and r["spec_line"] == 3]
        self.assertEqual(ids, ["COB-1", "COB-2", "FPAY-1"])

    def test_valid_id_defined_with_line_and_title(self):
        r = self.find("ID", "COB-2", 3)
        self.assertEqual(r["result"], "DEFINED")
        self.assertEqual(r["where"], "docs/specs/cobalt-v2.md:5")
        self.assertEqual(r["title"], "Sound numbers")
        self.assertEqual(r["topic"], "RANGE")

    def test_single_id_topic_match(self):
        r = self.find("ID", "COB-1", 5)
        self.assertEqual(r["topic"], "MATCH", r)
        self.assertIn("subsets", r["shared"])

    def test_undefined_id_mention_is_not_a_definition(self):
        self.assertEqual(self.find("ID", "COB-99", 6)["result"], "UNDEFINED")

    # Paths and identifiers
    def test_paths(self):
        self.assertEqual(self.find("PATH", "crates/node/src/lib.rs")["result"], "FOUND")
        self.assertEqual(self.find("PATH", "crates/node/src/gone.rs")["result"], "NOT FOUND")

    def test_identifiers(self):
        r = self.find("IDENT", "real_fn")
        self.assertEqual((r["result"], r["first"]), ("FOUND", "crates/node/src/lib.rs:1"))
        self.assertEqual(self.find("IDENT", "ghost_fn")["result"], "NOT FOUND")
        r = self.find("IDENT", "only_script_fn")
        self.assertEqual(r["result"], "NOT FOUND IN crates/")
        self.assertEqual(r["first"], "scripts/tool.sh:2")

    def test_external_and_table_tokens_not_searched(self):
        for tok in ("ext_only_fn", "A::moved_fn", "B::here_fn"):
            self.assertEqual(self.find("EXT", tok)["result"], "NOT SEARCHED")
        self.assertEqual(self.find("TERM", "table_op")["result"], "NOT SEARCHED")

    # Relative links and anchors
    def test_links(self):
        self.assertEqual(self.find("LINK", "cobalt-v2.md#cobalt-rules")["result"], "OK")
        self.assertEqual(self.find("LINK", "cobalt-v2.md#cobalt-rules_1")["result"], "OK")
        self.assertEqual(self.find("LINK", "cobalt-v2.md#no-such-heading")["result"], "NOT FOUND (#no-such-heading)")
        self.assertEqual(self.find("LINK", "missing.md")["result"], "NOT FOUND (path)")

    def test_slugify_matches_mkdocs_default(self):
        self.assertEqual(cs.slugify("Open Decision for Maintainer Agreement: Peer Endpoint Supply"),
                         "open-decision-for-maintainer-agreement-peer-endpoint-supply")
        self.assertEqual(cs.slugify("8. Start and questions to validators"), "8-start-and-questions-to-validators")

    # External anchors
    def test_moved_anchor(self):
        r = self.find("URL", "https://github.com/o/r/blob/v1/src/a.cc#L2-L3")
        self.assertEqual(r["result"], "ANCHOR MOVED (moved_fn not in L2-L3)")

    def test_good_anchor(self):
        self.assertEqual(self.find("URL", "https://github.com/o/r/blob/v1/src/b.cc#L1-L2")["result"], "OK")

    def test_anchor_past_eof(self):
        r = self.find("URL", "https://github.com/o/r/blob/v1/src/c.cc#L9-L12")
        self.assertEqual(r["result"], "ANCHOR PAST EOF (5 lines)")

    def test_http_failure(self):
        r = self.find("URL", "https://example.org/gone")
        self.assertEqual((r["status"], r["result"]), (404, "FAIL"))

    def test_findings_count(self):
        # FPAY-1 topic, COB-99, gone.rs, ghost_fn, only_script_fn, 2 links, 3 URLs
        self.assertEqual(self.find("ID", "FPAY-1", 3)["topic"], "NONE")
        self.assertEqual(len(cs.findings(self.rows)), 10, [r["token"] for r in cs.findings(self.rows)])


if __name__ == "__main__":
    unittest.main()
