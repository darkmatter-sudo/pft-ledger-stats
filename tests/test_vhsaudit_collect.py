"""Tests for vhsaudit/collect_vhsaudit.py: pure helpers, stream handling and gap logging on
synthetic messages, body storage + SHA-256 against a local HTTP server, and resume state."""

import hashlib
import http.server
import io
import json
import os
import sys
import threading

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "vhsaudit"))
import collect_vhsaudit as co  # noqa: E402


def rec():
    r = co.Recorder("/nonexistent", 0, 3, 600, "wss://127.0.0.1:6005/", None)
    r.fh, r.s, r.c, r.c_seen, r.jump = io.StringIO(), 1, 1, False, "reconnect"
    return r


def lines(r):
    return [json.loads(x) for x in r.fh.getvalue().splitlines()]


def ledger(li, h="AB" * 32):
    return {
        "type": "ledgerClosed",
        "ledger_index": li,
        "ledger_hash": h,
        "ledger_time": 1,
        "txn_count": 0,
        "validated_ledgers": "1-9",
    }


def test_schedule_and_vl_polls():
    assert co.schedule(1000.0, 600, 3) == [1000.0, 1600.0, 2200.0]
    assert len(co.schedule(0, 600, 73)) == 73 and co.schedule(0, 600, 73)[-1] == 43200
    assert co.vl_polls(73) == [0, 36, 72]
    assert co.vl_polls(1) == [0]


def test_drop_torn_tail(tmp_path):
    p = tmp_path / "r.ndjson"
    p.write_bytes(b'{"a":1}\n{"b":')
    assert co.drop_torn_tail(str(p)) == 5
    assert p.read_bytes() == b'{"a":1}\n'
    assert co.drop_torn_tail(str(p)) == 0


def test_limiter():
    now = [10.0]
    lim = co.Limiter(1.0, clock=lambda: now[0])
    assert lim.wait_s() == 0.0
    lim.mark()
    now[0] = 10.4
    assert lim.wait_s() == pytest.approx(0.6)
    now[0] = 11.0
    assert lim.wait_s() == 0.0


def test_request_refuses_commands_outside_allowlist():
    r = rec()
    for cmd in ("validators", "ledger_accept", "stop", "validation_create", "peers"):
        with pytest.raises(ValueError):
            r.request(cmd)
    assert co.ALLOWED_COMMANDS == {"subscribe", "server_info", "manifest"}


def test_stream_skip_reconnect_restart_and_duplicates():
    r = rec()
    r.on_message(ledger(100), 1.0)
    r.on_message(ledger(101), 2.0)
    r.on_message(ledger(101), 2.1)  # duplicate: ignored
    r.on_message(ledger(99), 2.2)  # older: ignored
    r.on_message(ledger(104), 3.0)  # same connection -> stream_skip
    r.c, r.c_seen, r.jump = 2, False, "reconnect"
    r.on_message(ledger(107), 4.0)
    r.c, r.c_seen, r.jump = 3, False, "restart"
    r.on_message(ledger(108), 5.0)  # contiguous: no gap even on a new connection
    r.on_message(ledger(110), 6.0)
    out = lines(r)
    assert [o["li"] for o in out if o["ev"] == "ledger"] == [100, 101, 104, 107, 108, 110]
    gaps = [(o["from"], o["to"], o["count"], o["reason"]) for o in out if o["ev"] == "gap"]
    assert gaps == [(102, 103, 2, "stream_skip"), (105, 106, 2, "reconnect"), (109, 109, 1, "stream_skip")]


def test_validation_keys_and_manifest_lines():
    r = rec()
    v = {
        "type": "validationReceived",
        "validation_public_key": "n9A",
        "master_key": "nHA",
        "ledger_index": "7",
        "ledger_hash": "0123456789ABCDEF" + "00" * 24,
        "full": True,
    }
    r.on_message(v, 1.2345)
    r.on_message(dict(v, ledger_index="8", full=False), 2.0)
    r.on_message(dict(v, validation_public_key="n9B", master_key=None), 3.0)
    r.on_message({"type": "manifestReceived", "master_key": "nHA", "signing_key": "n9C", "seq": 4}, 4.0)
    out = lines(r)
    keys = [(o["id"], o["sk"], o["mk"]) for o in out if o["ev"] == "key"]
    assert keys == [(1, "n9A", "nHA"), (2, "n9B", None)]
    vs = [(o["k"], o["li"], o["h"], o["f"], o["t"]) for o in out if o["ev"] == "v"]
    assert vs == [
        (1, 7, "0123456789ABCDEF", 1, 1.234),
        (1, 8, "0123456789ABCDEF", 0, 2.0),
        (2, 7, "0123456789ABCDEF", 1, 3.0),
    ]
    assert [o for o in out if o["ev"] == "man"][0]["sk"] == "n9C"


@pytest.fixture()
def server():
    body = b'{"result":"success","count":1,"validators":[]}'

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/missing":
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"nope")
                return
            self.send_response(200)
            self.send_header("ETag", '"x1"')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{s.server_port}", body
    s.shutdown()


def test_http_get_stores_body_and_sha(tmp_path, server):
    url, body = server
    (tmp_path / "vhs").mkdir()
    r = co.http_get(url + "/v", str(tmp_path / "vhs" / "poll-000.json"))
    assert r["status"] == 200 and r["etag"] == '"x1"' and r["err"] is None
    assert r["sha256"] == hashlib.sha256(body).hexdigest() and r["bytes"] == len(body)
    assert r["file"] == "vhs/poll-000.json"
    assert (tmp_path / "vhs" / "poll-000.json").read_bytes() == body
    bad = co.http_get(url + "/missing", str(tmp_path / "vhs" / "poll-001.json"))
    assert bad["status"] == 404 and bad["err"] == "HTTP 404"
    down = co.http_get("http://127.0.0.1:9/", str(tmp_path / "vhs" / "poll-002.json"))
    assert down["status"] is None and down["err"] and down["file"] is None


def test_verify_bodies(tmp_path, server):
    url, body = server
    (tmp_path / "vhs").mkdir()
    r = co.http_get(url + "/v", str(tmp_path / "vhs" / "poll-000.json"))
    (tmp_path / "record.ndjson").write_text(json.dumps({"ev": "vhs", "n": 0, **r}) + "\n")
    assert co.verify_bodies(str(tmp_path)) == 0
    (tmp_path / "vhs" / "poll-000.json").write_bytes(body + b" ")
    assert co.verify_bodies(str(tmp_path)) == 1


def test_scan_resume_state(tmp_path):
    p = tmp_path / "record.ndjson"
    evs = [
        {"ev": "session", "s": 1, "poll0": 100.0, "poll_s": 600, "polls": 73, "end": 43480.0},
        {"ev": "conn", "s": 1, "c": 1},
        {"ev": "ledger", "c": 1, "li": 5},
        {"ev": "vhs", "n": 0},
        {"ev": "vl", "n": 0},
        {"ev": "conn", "s": 1, "c": 2},
        {"ev": "ledger", "c": 2, "li": 9},
        {"ev": "vhs_skip", "n": 1},
        {"ev": "session", "s": 2, "poll0": 999.0, "poll_s": 1, "polls": 1, "end": 1.0},
    ]
    p.write_text("".join(json.dumps(e) + "\n" for e in evs))
    st = co.scan(str(p))
    assert st["sessions"] == 2 and st["first"]["poll0"] == 100.0 and st["first"]["end"] == 43480.0
    assert st["last"] == 9 and st["c"] == 2 and st["polls"] == {0, 1} and st["vl"] == {0}


def test_cli_limits():
    with pytest.raises(SystemExit):
        co.main(["record", "--out", "/nonexistent", "--polls", "74"])
    with pytest.raises(SystemExit):
        co.main(["record", "--out", "/nonexistent", "--poll-s", "10"])
