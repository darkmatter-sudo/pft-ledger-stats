"""Tests for the PR #960 re-derivation scripts (consist.py, rederive.py).

Pure-function tests need nothing. Data tests read the 17 benchmark JSON files and the evidence document
exported from postfiatl1v2 at the card head 160571cf; set PR960_JSON (directory) and PR960_DOC (file).
The data tests fail, not skip, when those are missing, so a green run always covers the real data.
Run: PR960_JSON=... PR960_DOC=... python3 -m pytest -q reviews/pr960/tests
"""

import copy
import hashlib
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLE = os.path.dirname(HERE)
DOC_SHA256 = "932f6efa3df2f7c46e308da64fbf48f78374efc9e868d12a0741676f31bdc7ec"  # doc at head 160571cf
PR962_SHA256 = "7f2d69785df15fd2c20c3c3dcd00e1a773a16e145bc699259da11e32fc1f8dbf"  # data/pr962-body.md


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(BUNDLE, f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


consist = _load("consist")
rederive = _load("rederive")


def _sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


@pytest.fixture(scope="module")
def inputs():
    jdir, doc = os.environ.get("PR960_JSON", ""), os.environ.get("PR960_DOC", "")
    assert os.path.isdir(jdir), "set PR960_JSON to the exported benchmarks/cobalt-v2-load-2026-12-30 dir"
    assert os.path.isfile(doc), "set PR960_DOC to the exported docs/evidence/cobalt-v2-load-2026-12-30.md"
    return jdir, doc, os.path.join(BUNDLE, "data", "pr962-body.md")


@pytest.fixture(scope="module")
def rows(inputs):
    jdir, doc, pr = inputs
    r, fails = rederive.run_all(rederive.load_dir(jdir), rederive.read_lines(doc), rederive.read_lines(pr))
    assert fails == []
    return r


# ---- classifier (pure) ----


@pytest.mark.parametrize(
    "printed, exact, want",
    [
        ("14.1", 14.106, "MATCH"),
        ("1,234", 1234, "MATCH"),
        ("-3.2", -3.24, "MATCH"),
        ("4.4", 4.46, "ROUNDING"),  # one unit in the last printed digit
        ("14.4", 14.106, "MISMATCH"),  # three units away
        ("2", 1, "MISMATCH"),  # integer count: never ROUNDING
        ("2", 1.4, "ROUNDING"),  # non-integer value printed without decimals
        ("45", None, "NOT-IN-DATA"),
    ],
)
def test_classify(printed, exact, want):
    assert rederive.classify(printed, exact)[0] == want


def test_decimals_and_nums():
    assert rederive.decimals("1,234.50") == 2
    assert rederive.decimals("17") == 0
    assert rederive.nums("`+17.0%` **3** / 1,234.5 ms") == ["+17.0", "3", "1,234.5"]


# ---- inputs are the pinned ones ----


def test_inputs_are_pinned(inputs):
    jdir, doc, pr = inputs
    assert _sha256(doc) == DOC_SHA256
    assert _sha256(pr) == PR962_SHA256
    assert len([n for n in os.listdir(jdir) if n.endswith(".json")]) == consist.EXPECTED_FILES


# ---- consist.py ----


def test_every_invariant_consistent_on_real_data(inputs):
    res = consist.run_invariants(consist.load_dir(inputs[0]))
    assert len(res) == len(consist.INVARIANTS) * consist.EXPECTED_FILES
    assert {k: r for k, r in res.items() if r is not None} == {}


@pytest.mark.parametrize("iid, fname, mutate", consist.CONTROLS, ids=[c[0] for c in consist.CONTROLS])
def test_each_control_fails_exactly_its_invariant(inputs, iid, fname, mutate):
    docs = consist.load_dir(inputs[0])
    m = copy.deepcopy(docs)
    mutate(m[fname])
    assert m[fname] != docs[fname]
    res = consist.run_invariants(m)
    assert sorted({k[0] for k, r in res.items() if r is not None}) == [iid]
    assert res[(iid, fname)] and not res[(iid, fname)].startswith("structure error")


def test_one_control_per_invariant():
    assert sorted(c[0] for c in consist.CONTROLS) == [i for i, _, _ in consist.INVARIANTS]


def test_missing_key_is_reported_not_raised(inputs):
    docs = consist.load_dir(inputs[0])
    del docs["quiet_20tps.json"]["refused"]
    r = consist.run_invariants(docs)[("I04", "quiet_20tps.json")]
    assert r.startswith("structure error: KeyError")


# ---- rederive.py ----


def _counts(rs):
    return {c: sum(r["cls"] == c for r in rs) for c in ("MATCH", "ROUNDING", "MISMATCH", "NOT-IN-DATA")}


def test_claim_counts_at_pin(rows):
    assert len(rows) == 892
    assert _counts(rows) == {"MATCH": 876, "ROUNDING": 1, "MISMATCH": 10, "NOT-IN-DATA": 5}
    assert _counts([r for r in rows if r["src"] == "doc"]) == {
        "MATCH": 819, "ROUNDING": 1, "MISMATCH": 5, "NOT-IN-DATA": 2,
    }  # fmt: skip


def test_every_mismatch_cites_line_and_json_path(rows):
    mism = [r for r in rows if r["cls"] == "MISMATCH"]
    assert mism
    for r in mism:
        assert int(r["line"]) > 0 and r["path"] not in ("", "-") and r["note"], r["id"]


def test_mismatch_locations(rows):
    got = sorted((r["src"], int(r["line"])) for r in rows if r["cls"] == "MISMATCH")
    want = [("doc", 21), ("doc", 28), ("doc", 28), ("doc", 56), ("doc", 94)]
    want += [("pr962", 49), ("pr962", 54), ("pr962", 60), ("pr962", 68), ("pr962", 68)]
    assert got == sorted(want)


def test_printed_number_sits_on_its_cited_line(inputs, rows):
    lines = {"doc": rederive.read_lines(inputs[1]), "pr962": rederive.read_lines(inputs[2])}
    for r in rows:
        on_line = lines[r["src"]][int(r["line"]) - 1]
        if r["doc"] == "baseline":  # the 3 off_* rows print the word in the slowdown column
            assert r["item"].startswith("slowdown") and "baseline" in on_line, r["id"]
            continue
        assert r["doc"].lstrip("+") in [n.lstrip("+") for n in rederive.nums(on_line)], r["id"]


def test_json_mutation_flips_a_match(inputs, rows):
    r = next(x for x in rows if x["cls"] == "MATCH" and x["scenario"] != "-" and x["path"] != "-")
    D = rederive.load_dir(inputs[0])
    D2 = rederive.mutate_json(D, r["scenario"], r["path"][len(r["scenario"]) :])
    rs2, _ = rederive.run_all(D2, rederive.read_lines(inputs[1]), rederive.read_lines(inputs[2]))
    assert next(x for x in rs2 if x["id"] == r["id"])["cls"] == "MISMATCH"


def test_doc_edit_flips_a_match(inputs, rows):
    r = next(x for x in rows if x["cls"] == "MATCH" and x["src"] == "doc" and "." in x["doc"])
    doc = rederive.read_lines(inputs[1])
    i = int(r["line"]) - 1
    bumped = f"{float(r['doc']) + 10:.{rederive.decimals(r['doc'])}f}"
    doc[i] = doc[i].replace(r["doc"], bumped, 1)
    rs2, _ = rederive.run_all(rederive.load_dir(inputs[0]), doc, rederive.read_lines(inputs[2]))
    assert next(x for x in rs2 if x["id"] == r["id"])["cls"] == "MISMATCH"
