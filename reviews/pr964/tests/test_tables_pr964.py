"""Unit tests for tables_pr964.py on small synthetic inputs (shapes copied from the real stage outputs)."""

import importlib.util
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "tables_pr964.py")
_spec = importlib.util.spec_from_file_location("pr964_tables", SCRIPT)
t = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t)

MAP_HEAD = "item\tsource\tkind\trole\twhat\thead_file:line\tfn_end\tdiff_lines_in_fn\ttarget\tat_base\tnote\n"


def map_tsv():
    rows = []
    for i in range(1, 8):
        kind = "test-only" if i == 2 else "production"
        rows.append(f"{i}\t#95x #{i}\t{kind}\tproduction\tfn_{i}\tsrc/a.rs:{i}\t{i + 1}\t1\t-\tyes\t-")
        rows.append(
            f"{i}\t#95x #{i}\t{kind}\ttest (body)\ttest_{i}\tsrc/t.rs:{i}\t-\t-\tcrate --lib\tno (new)\t-"
        )
    return MAP_HEAD + "\n".join(rows) + "\n"


def redgreen_tsv(override=None):
    lines = ["result         base       head       test"]
    for i in range(1, 8):
        v = "GREEN-AT-BASE" if i == 2 else "ASSERT-RED"
        b = "PASS" if i == 2 else "FAIL"
        lines.append(f"{v:<14} {b:<10} {'PASS':<10} mod::tests::test_{i}")
    lines.append(f"{'COMPILE-RED':<14} {'COMPILE-RED':<10} {'PASS':<10} mod::tests::extra_one")
    if override:
        lines[override[0]] = override[1]
    return "\n".join(lines) + "\n"


COUNTS = (
    "suite\tbinary\tfilter\tlisted\tpassed\tfailed\ttiming_only\tpr_claim\tadded_after_claim\tremoved_after_claim\twall_s\n"
    "net\thead-network-lib\tcobalt_v2::\t57\t57\t0\t0\t54\t4\t1\t11\n"
    "cobalt-all\thead-cobalt-lib\t-\t413\t412\t1\t1\t-\t0\t0\t241\n"
)

MUTLOG = """pr964 edge and mutant stage - 2026-01-01T00:00:00Z
CHECK ok   edge review_edge_e1_exact_budget_boundary passes at head
CHECK ok   edge review_edge_e2_k_removal_to_one passes at head

### M1: drop the members-only guard
  M1: killed by 2 PR test(s) and 1 review-only edge test(s)

### M2: off-by-one at the budget boundary
  M2: killed by 0 PR test(s) and 1 review-only edge test(s)
  SURVIVES-PR-SUITE M2 at src/a.rs:5

## C. controls
CHECK ok   edge review_edge_e1_exact_budget_boundary fails under mutant(s): M1\x20
CHECK ok   edge review_edge_e2_k_removal_to_one fails under mutant(s): M2\x20
"""


def folder(tmp_path, rg=None, counts=COUNTS, mutlog=MUTLOG):
    (tmp_path / "logs").mkdir()
    (tmp_path / "map.tsv").write_text(map_tsv(), encoding="utf-8")
    (tmp_path / "logs" / "redgreen.tsv").write_text(rg or redgreen_tsv(), encoding="utf-8")
    (tmp_path / "logs" / "counts.tsv").write_text(counts, encoding="utf-8")
    (tmp_path / "logs" / "06-mutants.log").write_text(mutlog, encoding="utf-8")
    return tmp_path


def run(d, out):
    return subprocess.run([sys.executable, "-I", SCRIPT, str(d), str(out)], capture_output=True, text=True)


def test_clean_inputs_pass_and_are_deterministic(tmp_path):
    d = folder(tmp_path)
    a = run(d, d / "a.md")
    run(d, d / "b.md")
    assert a.returncode == 0, a.stdout
    assert "RESULT fails=0" in a.stdout
    assert (d / "a.md").read_bytes() == (d / "b.md").read_bytes()
    md = (d / "a.md").read_text(encoding="utf-8")
    assert "| 2 | test-only | GREEN-AT-BASE (test-only item) | PASS | PASS | `mod::tests::test_2` |" in md
    assert "| - | other PR test | COMPILE-RED | COMPILE-RED | PASS | `mod::tests::extra_one` |" in md
    assert "| M2 | off-by-one at the budget boundary | 0 | 1 | PR suite |" in md
    assert "Summary: ASSERT-RED 6, COMPILE-RED 1, GREEN-AT-BASE 1." in md


def test_input_change_changes_hash(tmp_path):
    d = folder(tmp_path)
    run(d, d / "a.md")
    (d / "logs" / "counts.tsv").write_text(COUNTS.replace("\t11\n", "\t12\n"), encoding="utf-8")
    run(d, d / "b.md")
    assert (d / "a.md").read_bytes() != (d / "b.md").read_bytes()


def test_control_head_red_row_fails(tmp_path):
    bad = f"{'ASSERT-RED':<14} {'FAIL':<10} {'FAIL':<10} mod::tests::test_3"
    r = run(folder(tmp_path, rg=redgreen_tsv((3, bad))), tmp_path / "o.md")
    assert r.returncode == 1
    assert "CHECK FAIL redgreen.tsv" in r.stdout and "head not PASS: mod::tests::test_3" in r.stdout


def test_control_missing_mapped_test_fails(tmp_path):
    rg = "\n".join(ln for ln in redgreen_tsv().splitlines() if not ln.endswith("test_5")) + "\n"
    r = run(folder(tmp_path, rg=rg), tmp_path / "o.md")
    assert r.returncode == 1
    assert "CHECK FAIL every mapped regression test has a red-green row: missing test_5" in r.stdout


def test_control_count_arithmetic_fails(tmp_path):
    r = run(folder(tmp_path, counts=COUNTS.replace("\t57\t57\t0\t", "\t58\t57\t0\t")), tmp_path / "o.md")
    assert r.returncode == 1
    assert "CHECK FAIL counts net: listed = passed + failed (58 57 0)" in r.stdout


def test_control_edge_without_control_line_fails(tmp_path):
    r = run(
        folder(
            tmp_path,
            mutlog=MUTLOG.replace(
                "CHECK ok   edge review_edge_e2_k_removal_to_one fails under mutant(s): M2 \n", ""
            ),
        ),
        tmp_path / "o.md",
    )
    assert r.returncode == 1
    assert "CHECK FAIL mutants log: 2 edge tests, each with a control line" in r.stdout


def test_mutant_parser_reads_survivors():
    md = "\n".join(t.mutants(MUTLOG))
    assert "| M1 | drop the members-only guard | 2 | 1 | no |" in md
    assert "| E2 `review_edge_e2_k_removal_to_one` | PASS | M2 |" in md


def test_control_short_edge_name_is_not_counted():
    # the 06-mutants.log shape is the full test name; a bare 'E1' must not be mistaken for an edge line
    log = MUTLOG.replace("edge review_edge_e1_exact_budget_boundary passes", "edge E1 passes")
    md = "\n".join(t.mutants(log))
    assert "`review_edge_e1_exact_budget_boundary` | PASS" not in md
    assert "`review_edge_e2_k_removal_to_one` | PASS" in md


def test_committed_folder_builds_clean():
    # guards against fixture drift: the real committed stage outputs must pass every check
    folder_dir = os.path.dirname(HERE)
    assert os.path.exists(os.path.join(folder_dir, "logs", "06-mutants.log"))
    r = subprocess.run([sys.executable, "-I", SCRIPT, folder_dir, os.devnull], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    assert "RESULT fails=0" in r.stdout


def test_timing_rows_are_green_and_footnoted(tmp_path):
    row = f"{'TIMING-AT-BASE':<14} {'DEADLINE':<10} {'PASS-60S':<10} mod::tests::test_2"
    r = run(folder(tmp_path, rg=redgreen_tsv((2, row))), tmp_path / "o.md")
    assert r.returncode == 0, r.stdout
    md = (tmp_path / "o.md").read_text(encoding="utf-8")
    assert "TIMING-AT-BASE (test-only item)" in md and "PASS-60S" in md and "5 s -> 60 s" in md


def test_control_head_deadline_without_60s_pass_fails(tmp_path):
    bad = f"{'TIMING-AT-BASE':<14} {'DEADLINE':<10} {'DEADLINE':<10} mod::tests::test_2"
    r = run(folder(tmp_path, rg=redgreen_tsv((2, bad))), tmp_path / "o.md")
    assert r.returncode == 1
    assert "head not PASS: mod::tests::test_2" in r.stdout
