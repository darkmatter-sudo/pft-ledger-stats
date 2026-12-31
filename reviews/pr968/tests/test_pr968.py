"""Unit tests for rederive.py on the exported PR #968 inputs (review-run.sh sets PR968_SCR and PR968_BODY)."""

import copy
import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
# loaded under its own name: other review folders also ship a rederive.py
_spec = importlib.util.spec_from_file_location(
    "pr968_rederive", os.path.join(os.path.dirname(HERE), "rederive.py")
)
r = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(r)

SCR = os.environ.get("PR968_SCR", "")
BODY = os.environ.get("PR968_BODY", os.path.join(os.path.dirname(HERE), "data", "pr968-body.md"))
needs_inputs = pytest.mark.skipif(not os.path.isdir(os.path.join(SCR, "after")), reason="PR968_SCR not set")


@pytest.fixture(scope="module")
def inputs():
    D, W = r.load_all(os.path.join(SCR, "after"), os.path.join(SCR, "before"), os.path.join(SCR, "wire.rs"))
    return D, W, r.read_lines(os.path.join(SCR, "doc.md")), r.read_lines(BODY)


@pytest.mark.parametrize(
    "args,want",
    [
        (("3.8", 3.84), "MATCH"),
        (("3.8", 3.86), "MISMATCH"),
        (("39", 39.52), "MISMATCH"),
        (("4.3", 4.21, True), "MATCH"),
        (("4.3", 4.15, True), "MISMATCH"),
        (("-0.4", -0.36), "MATCH"),
        (("2,500", 2500), "MATCH"),
        (("16", None), "UNVERIFIABLE"),
    ],
)
def test_classify(args, want):
    assert r.classify(*args)[0] == want


def test_template_keeps_labels_and_identifiers_literal():
    rx = r.template("+7.8% p50 / -0.4% p95 ({50} slots)", "D")
    assert rx.groups == 2
    assert rx.search("+9.9% p50 / -1.0% p95 (50 slots)")
    assert not rx.search("+9.9% p50 / -1.0% p95 (100 slots)")


def test_wire_constant():
    assert r.wire_const("pub const MAX_CHECK_BYTES: usize = 4_795 + 56 * (u16::MAX as usize);") == 3674755


@needs_inputs
def test_claims_clean_and_classified(inputs):
    D, W, doc, body = inputs
    rows, fails, _ = r.run_all(D, W, doc, body)
    assert fails == []
    assert {x["cls"] for x in rows} <= {"MATCH", "MISMATCH", "UNVERIFIABLE"}
    assert all(x["path"] != "-" for x in rows if x["cls"] != "UNVERIFIABLE")


@needs_inputs
def test_unclaimed_number_is_a_harness_failure(inputs):
    D, W, doc, body = inputs
    doc2 = list(doc)
    doc2.append("An extra sentence with 42 unexplained units.")
    fails = r.run_all(D, W, doc2, body)[1]
    assert any("unclaimed numbers ['42']" in f for f in fails)


@needs_inputs
def test_altered_after_json_flips_the_cpu_range(inputs):
    D, W, doc, body = inputs
    rows = r.run_all(D, W, doc, body)[0]
    D2 = copy.deepcopy(D)
    D2["A"][r.P50]["validators"][1]["cobalt_cpu_ms"] = 3000.0  # honest min 3.8 s -> 3.0 s
    rows2 = {x["id"]: x for x in r.run_all(D2, W, doc, body)[0]}
    hit = [x for x in rows if x["item"] == "cobalt_cpu_s min" and x["path"].startswith(f"A:{r.P50}")]
    assert hit and all(rows2[x["id"]]["cls"] == "MISMATCH" for x in hit)


@needs_inputs
def test_wrong_figure_in_body_table_is_read_and_flagged(inputs):
    D, W, doc, body = inputs
    i = next(n for n, line in enumerate(body) if "| `full_pruned_50_amend_20tps` | **`e066ca43`" in line)
    body2 = list(body)
    body2[i] = body2[i].replace("3.8–4.3 s", "3.8–4.9 s")
    rows = r.run_all(D, W, doc, body2)[0]
    bad = [x for x in rows if x["src"] == "body" and x["line"] == i + 1 and x["cls"] == "MISMATCH"]
    assert [(x["item"], x["doc"]) for x in bad] == [("cobalt_cpu_s max", "4.9")]
