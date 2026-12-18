"""Tests for burntrend/extract_points.py. Offline; hand-built header objects + one real header vector."""

import gzip
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "burntrend"))
import extract_points as E  # noqa: E402

# delres/data/live-1/snapshot/header.json (ledger 8871608, 2026-12-13T14:19:42Z); 99999999964567894 drops is
# above 2**53, so a double-based reader (jq) shows ...890: the decoder must stay exact
REAL_HEX = (
    "00875EB8016345785B6D5956626B6A8A1539945FF39E914B035D5B80045ECC21D7A50191C7090B396E144F14"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "8850316313C47A17F35016F15EB223DF7A5DA8E440ABA34A5301AFC6567510FE32B165FD32B165FE0A00"
)
REAL_HASH = "4A5743A6FD65132AFDABB88F833B2E23AA1CDFB3857D8FB52924C68E694FDED3"
H1 = "A" * 64
H2 = "B" * 64


def hdr(li=100, ct=850000000, tc=99_999_999_964_000_000, h=H1, **kw):
    o = {"ledger_index": str(li), "close_time": ct, "total_coins": str(tc), "ledger_hash": h}
    o.update(kw)
    return o


# ------------------------------------------------------------- header recognition


def test_header_point_rpc_shape():
    assert E.header_point(hdr()) == {"ledger_index": 100, "close_time": 850000000,
                                     "total_coins": 99_999_999_964_000_000, "ledger_hash": H1}


def test_header_point_seq_and_iso_only():
    o = {"seq": 7, "close_time_iso": "2000-01-01T00:00:10Z", "total_coins": 5}
    assert E.header_point(o) == {"ledger_index": 7, "close_time": 10, "total_coins": 5, "ledger_hash": None}


def test_header_point_iso_must_agree_with_close_time():
    with pytest.raises(ValueError):
        E.header_point(hdr(ct=10, close_time_iso="2000-01-01T00:00:11Z"))


@pytest.mark.parametrize("o", [
    {"ledger_index": 1, "close_time": 1},                                  # no total_coins
    {"ledger_index": 1, "total_coins": "5"},                               # no time
    {"close_time": 1, "total_coins": "5"},                                 # no index
    {"ledger_index": 1, "close_time": 1, "total_coins": {"A": 1}},         # non-scalar coins
    {"ledger_index": 1, "close_time": 1, "total_coins": "-5"},             # negative
    {"ledger_index": True, "close_time": 1, "total_coins": "5"},           # bool is not an index
    {"ledger_index": 1, "total_coins": "5",  # non-UTC offset:
     "close_time_iso": "2026-11-01T00:00:00-07:00"},  # pubscan:allow=utc-offset
])
def test_header_point_rejects(o):
    assert E.header_point(o) is None


def test_bad_hash_dropped_not_fatal():
    assert E.header_point(hdr(h="xyz"))["ledger_hash"] is None


def test_decode_real_header_hex():
    d = E.decode_header_hex(REAL_HEX)
    assert d == {"ledger_index": 8871608, "total_coins": 99_999_999_964_567_894,
                 "close_time": 850486782, "ledger_hash": REAL_HASH}
    assert E.ripple_to_iso(d["close_time"]) == "2026-12-13T14:19:42Z"


def test_header_hex_object_checked_against_stated_fields():
    ok = {"header_hex": REAL_HEX, "ledger_index": 8871608, "close_time": 850486782, "ledger_hash": REAL_HASH}
    assert E.header_point(ok)["total_coins"] == 99_999_999_964_567_894
    with pytest.raises(ValueError):
        E.header_point(dict(ok, ledger_hash=H1))
    with pytest.raises(ValueError):
        E.header_point(dict(ok, ledger_index=8871609))
    with pytest.raises(ValueError):
        E.decode_header_hex(REAL_HEX[:-2])


# ------------------------------------------------------------- file types


def test_points_from_csv_jsonl_json():
    csv_text = "ledger_index,ledger_hash,close_time,total_coins\n1,%s,10,50\n2,%s,13,40\n" % (H1, H2)
    assert [p["ledger_index"] for p in E.points_from_text("x/ledgers.csv", csv_text)] == [1, 2]
    assert E.points_from_text("x/other.csv", "a,b\n1,2\n") == []
    jl = '{"header": {"ledger_index": "3", "close_time": 1, "total_coins": "9"}}\n{"type": "AccountRoot"}\n'
    assert [p["ledger_index"] for p in E.points_from_text("x/s.jsonl.gz", jl)] == [3]
    nested = '{"a": [{"ledger": {"seq": 4, "close_time": 1, "total_coins": 8}}, {"seq": 5}]}'
    assert [p["ledger_index"] for p in E.points_from_text("x/s.json", nested)] == [4]


def test_classify_rules():
    assert E.classify("reviews/pr1/x.json") == "excluded"
    assert E.classify("tests/fixtures/x.jsonl") == "excluded"
    assert E.classify("burntrend/data/x.json") == "excluded"
    assert E.classify("a/crosscheck-B-negative.json") == "control"
    assert E.classify("hashverify/data/tamper-7/headers.csv") == "control"
    assert E.classify("a/logs/x.log") == "other"
    assert E.classify("a/data/snap.jsonl.gz") == "candidate"


# ------------------------------------------------------------- dedupe + conflicts


def P(**kw):
    return E.header_point(hdr(**kw))


def test_merge_dedupes_and_fills_hash():
    found = [(P(li=2, h=None), "a.json", "b1"), (P(li=1), "a.json", "b1"), (P(li=2, h=H2), "b.json", "b2"),
             (P(li=2, h=H2), "b.json", "b2")]
    pts, conf = E.merge(found)
    assert conf == []
    assert [p["ledger_index"] for p in pts] == [1, 2]
    assert pts[1]["ledger_hash"] == H2 and pts[1]["source"] == "a.json" and pts[1]["n_files"] == 2


@pytest.mark.parametrize("kw,field", [({"tc": 1}, "total_coins"), ({"ct": 1}, "close_time"),
                                      ({"h": H2}, "ledger_hash")])
def test_merge_conflict_each_field(kw, field):
    pts, conf = E.merge([(P(), "a.json", "b1"), (P(**kw), "b.json", "b2")])
    assert len(conf) == 1 and conf[0]["fields"] == [field]
    assert conf[0]["a"]["source"] == "a.json" and conf[0]["b"]["source"] == "b.json"
    assert len(pts) == 1


# ------------------------------------------------------------- end to end on a throwaway git repo


def run_cli(repo, out):
    cmd = [sys.executable, os.path.join(HERE, "..", "burntrend", "extract_points.py"),
           "--repo", str(repo), "--commit", "HEAD", "--out", str(out)]
    return subprocess.run(cmd, capture_output=True, text=True)


def test_cli_on_git_repo(tmp_path):
    r = tmp_path / "repo"
    (r / "d").mkdir(parents=True)
    (r / "reviews").mkdir()
    line = b'{"ledger_index": 1, "close_time": 1, "total_coins": 9}\n'
    (r / "d" / "h.jsonl.gz").write_bytes(gzip.compress(line))
    (r / "d" / "neg-negative.json").write_text('{"ledger_index": 1, "close_time": 1, "total_coins": 8}')
    (r / "reviews" / "x.json").write_text('{"ledger_index": 1, "close_time": 1, "total_coins": 7}')
    (r / "d" / "ok.json").write_text('{"ledger_index": 2, "close_time": 4, "total_coins": 9}')
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@e")
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(r), *cmd], check=True, env=env)
    # an untracked working-tree change must not be read
    (r / "d" / "ok.json").write_text('{"ledger_index": 2, "close_time": 4, "total_coins": 1}')
    out = tmp_path / "p.json"
    cp = run_cli(r, out)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "SKIP control d/neg-negative.json" in cp.stdout
    assert "POINTS raw=2 distinct=2 conflicts=0" in cp.stdout
    # negative: a second tracked source with altered total_coins must be a conflict and exit 1
    (r / "d" / "ok.json").write_text('{"ledger_index": 2, "close_time": 4, "total_coins": 9}')
    (r / "d" / "alt.json").write_text('{"ledger_index": 1, "close_time": 1, "total_coins": 10}')
    for cmd in (["add", "-A"], ["commit", "-qm", "y"]):
        subprocess.run(["git", "-C", str(r), *cmd], check=True, env=env)
    cp = run_cli(r, out)
    assert cp.returncode == 1
    assert "CONFLICT ledger=1 fields=total_coins a=d/alt.json" in cp.stdout
    assert "EXTRACT conflicts=1" in cp.stdout
