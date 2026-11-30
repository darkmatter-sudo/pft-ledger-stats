#!/usr/bin/env python3
"""Resumable, read-only recorder for vhsaudit (Python 3 stdlib only).

Records, on this host's clock, everything needed to recompute the public Validator History
Service (VHS) `agreement_1h` scores from your own node:

  * the `ledger` stream (validated ledgers) and the `validations` and `manifests` streams of the
    node's PUBLIC WebSocket port on loopback (wss://127.0.0.1:6005/, self-signed certificate,
    loopback IP literals only, see wsclient.py),
  * `server_info` once per VHS poll, `manifest` once per VHS master key after the first and the
    last poll (only the commands in ALLOWED_COMMANDS, never more than one request per second),
  * at most `--polls` (default 73) GETs of the VHS validators endpoint, one every `--poll-s`
    (default 600 s) on a fixed schedule, never retried, each response stored byte for byte with
    its SHA-256, plus the mirrored validator list (VL) at the first, middle and last poll.

The stream recording starts `--lead-min` (default 130) minutes before poll 0, because a VHS
hourly bucket reported at poll 0 can cover ledgers up to two hours old.

Record: one JSON object per line in DIR/record.ndjson, appended; VHS bodies in DIR/vhs/,
VL bodies in DIR/vl/. On start a torn last line is cut, so a kill loses at most one line.
`ev` is one of
  session  (re)start: {s, start, poll0, poll_s, polls, end, resumed, last_ledger, torn_bytes, ver}
           poll0/end are fixed by the first session; resumed sessions keep them
  conn     connected + subscribed: {s, c, t, sub_li, sub_lh}
  ledger   ledgerClosed: {c, li, lh, ct, txn, vl, t}; t = UTC unix seconds when the frame was read
  key      first validation seen from a signing key in this session: {s, id, sk, mk}
  v        validationReceived: {c, k, li, h, f, t}; k = key id, h = first 16 hex of ledger_hash,
           f = 1 if full
  man      manifests stream message: {c, mk, sk, seq, t}
  mf       `manifest` answer for a VHS master key: {n, mk, sk, seq, t} (sk/seq null if unknown)
  si       server_info after poll n: {n, st, vseq, vl, peers, q, t}
  vhs      VHS poll: {n, due, t0, t1, status, bytes, sha256, file, date, etag, err}
  vl       VL mirror fetch: same fields as vhs
  vhs_skip scheduled poll not made: {n, due, reason}
  gap      ledgers the stream never delivered: {s, from, to, count, reason, t}
           reason = stream_skip (same connection) | reconnect | restart (collector was down)
  disc     connection lost: {s, c, t, reason}
  stop     clean stop: {s, t, reason}
"""

import argparse
import hashlib
import json
import os
import select
import signal
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script dir
from wsclient import WsClient  # noqa: E402

VERSION = 1
ALLOWED_COMMANDS = {"subscribe", "server_info", "manifest"}
STREAMS = ["ledger", "validations", "manifests"]
VHS_URL = "https://vhs.testnet.postfiat.org/v1/network/validators"
VL_URL = "https://postfiat.org/testnet_vl.json"
UA = "pft-ledger-stats-vhsaudit/1 (read-only; 1 GET per 10 min)"
MIN_GAP_S = 1.0
STALL_S = 60.0
RECONNECT_S = 5.0
HTTP_TIMEOUT_S = 30
_stop = None


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def drop_torn_tail(path):
    """Cut a partial last line. Returns the number of bytes removed."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return 0
    with open(path, "rb+") as fh:
        data = fh.read()
        if data.endswith(b"\n"):
            return 0
        keep = data.rfind(b"\n") + 1
        fh.truncate(keep)
        return len(data) - keep


def scan(path):
    """State of an existing record: sessions, first session line, last ledger, max conn id,
    polls already made or skipped, VL fetches made."""
    st = {"sessions": 0, "first": None, "last": None, "c": 0, "polls": set(), "vl": set()}
    if not os.path.exists(path):
        return st
    with open(path) as fh:
        for line in fh:
            o = json.loads(line)
            ev = o["ev"]
            if ev == "session":
                st["sessions"] += 1
                st["first"] = st["first"] or o
            elif ev == "ledger":
                st["last"] = o["li"] if st["last"] is None else max(st["last"], o["li"])
            elif ev == "conn":
                st["c"] = max(st["c"], o["c"])
            elif ev in ("vhs", "vhs_skip"):
                st["polls"].add(o["n"])
            elif ev == "vl":
                st["vl"].add(o["n"])
    return st


def schedule(poll0, poll_s, polls):
    """Due time of every poll: poll0 + n * poll_s."""
    return [round(poll0 + n * poll_s, 3) for n in range(polls)]


def vl_polls(polls):
    """Polls at which the VL mirror is fetched: first, middle, last."""
    return sorted({0, (polls - 1) // 2, polls - 1})


class Limiter:
    """At most one request per MIN_GAP_S, measured send to send on the monotonic clock."""

    def __init__(self, gap=MIN_GAP_S, clock=time.monotonic):
        self.gap, self.clock, self.last = gap, clock, None

    def wait_s(self):
        if self.last is None:
            return 0.0
        return max(0.0, self.last + self.gap - self.clock())

    def mark(self):
        self.last = self.clock()


def http_get(url, path):
    """GET url once (no retry), write the body byte for byte to path. Returns the event fields."""
    t0 = time.time()
    out = {
        "t0": round(t0, 6),
        "status": None,
        "bytes": 0,
        "sha256": None,
        "file": None,
        "date": None,
        "etag": None,
        "err": None,
    }
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as r:
            body = r.read()
            out["status"] = r.status
            out["date"] = r.headers.get("Date")
            out["etag"] = r.headers.get("ETag")
    except urllib.error.HTTPError as e:
        body = e.read()
        out["status"] = e.code
        out["err"] = f"HTTP {e.code}"
    except (OSError, ValueError) as e:
        body = b""
        out["err"] = str(e)[:200]
    out["t1"] = round(time.time(), 6)
    if body:
        with open(path, "wb") as fh:
            fh.write(body)
        out["bytes"] = len(body)
        out["sha256"] = hashlib.sha256(body).hexdigest()
        out["file"] = os.path.relpath(path, os.path.dirname(os.path.dirname(path)))
    return out


class Recorder:
    def __init__(self, out, lead_min, polls, poll_s, url, log, vhs_url=VHS_URL, vl_url=VL_URL):
        self.out = out
        self.path = os.path.join(out, "record.ndjson")
        self.lead_min, self.polls, self.poll_s = lead_min, polls, poll_s
        self.url, self.logf, self.vhs_url, self.vl_url = url, log, vhs_url, vl_url
        self.lim = Limiter()
        self.lock = threading.Lock()
        self.id = 0
        self.prev_li = None
        self.keys = {}
        self.todo = []  # (cmd, params, tag) requests queued by the poller for the main thread
        self.todo_lock = threading.Lock()

    # ---- output
    def emit(self, obj):
        with self.lock:
            self.fh.write(json.dumps(obj, separators=(",", ":"), sort_keys=True) + "\n")
            self.fh.flush()

    def log(self, msg):
        line = f"{iso(time.time())} {msg}"
        with self.lock:
            print(line, flush=True)
            if self.logf:
                with open(self.logf, "a") as fh:
                    fh.write(line + "\n")

    # ---- websocket
    def poll(self, timeout):
        """Next decoded message with its arrival time, or None after `timeout` seconds."""
        if not self.ws.pending():
            r, _, _ = select.select([self.ws.sock], [], [], max(0.0, timeout))
            if not r:
                return None
        raw = self.ws.recv()
        t = time.time()
        return json.loads(raw), t

    def request(self, cmd, **params):
        if cmd not in ALLOWED_COMMANDS:
            raise ValueError(f"command not allowed: {cmd}")
        while True:
            w = self.lim.wait_s()
            if w <= 0:
                break
            got = self.poll(w)
            if got:
                self.on_message(*got)
        self.id += 1
        rid = self.id
        self.lim.mark()
        self.ws.send(json.dumps({"id": rid, "command": cmd, **params}))
        deadline = time.monotonic() + 20
        while True:
            got = self.poll(deadline - time.monotonic())
            if got is None:
                raise ConnectionError(f"no answer to {cmd} in 20 s")
            msg = got[0]
            if msg.get("id") == rid:
                if msg.get("status") != "success":
                    return None, msg.get("error", msg.get("status")), got[1]
                return msg["result"], None, got[1]
            self.on_message(*got)

    # ---- stream handling
    def key_id(self, sk, mk):
        kid = self.keys.get(sk)
        if kid is None:
            kid = len(self.keys) + 1
            self.keys[sk] = kid
            self.emit({"ev": "key", "s": self.s, "id": kid, "sk": sk, "mk": mk})
        return kid

    def on_message(self, msg, t):
        typ = msg.get("type")
        if typ == "validationReceived":
            kid = self.key_id(msg["validation_public_key"], msg.get("master_key"))
            self.emit(
                {
                    "ev": "v",
                    "c": self.c,
                    "k": kid,
                    "li": int(msg["ledger_index"]),
                    "h": msg["ledger_hash"][:16],
                    "f": 1 if msg.get("full") else 0,
                    "t": round(t, 3),
                }
            )
        elif typ == "manifestReceived":
            self.emit(
                {
                    "ev": "man",
                    "c": self.c,
                    "mk": msg.get("master_key"),
                    "sk": msg.get("signing_key"),
                    "seq": msg.get("seq"),
                    "t": round(t, 3),
                }
            )
        elif typ == "ledgerClosed":
            self.on_ledger(msg, t)

    def on_ledger(self, msg, t):
        li = int(msg["ledger_index"])
        if self.prev_li is not None and li <= self.prev_li:
            return  # duplicate / out of order: the first arrival wins
        if self.prev_li is not None and li > self.prev_li + 1:
            reason = "stream_skip" if self.c_seen else self.jump
            self.gap(self.prev_li + 1, li - 1, reason, t)
        self.c_seen = True
        self.prev_li = li
        self.last_ledger_m = time.monotonic()
        self.emit(
            {
                "ev": "ledger",
                "c": self.c,
                "li": li,
                "lh": msg["ledger_hash"],
                "ct": int(msg["ledger_time"]),
                "txn": int(msg.get("txn_count", 0)),
                "vl": msg.get("validated_ledgers"),
                "t": round(t, 3),
            }
        )

    def gap(self, lo, hi, reason, t):
        self.emit(
            {
                "ev": "gap",
                "s": self.s,
                "from": lo,
                "to": hi,
                "count": hi - lo + 1,
                "reason": reason,
                "t": round(t, 3),
            }
        )
        self.log(f"GAP {lo}-{hi} ({hi - lo + 1}) {reason}")

    def connect(self):
        self.ws = WsClient(self.url, timeout=10)
        self.c += 1
        self.c_seen = False
        self.jump = "restart" if self.first_conn and self.resumed else "reconnect"
        self.first_conn = False
        sub, err, t = self.request("subscribe", streams=STREAMS)
        if err:
            raise ConnectionError(f"subscribe: {err}")
        self.emit(
            {
                "ev": "conn",
                "s": self.s,
                "c": self.c,
                "t": round(t, 3),
                "sub_li": int(sub.get("ledger_index", 0)),
                "sub_lh": sub.get("ledger_hash"),
            }
        )
        self.log(f"connected c={self.c} sub_li={sub.get('ledger_index')}")
        self.last_ledger_m = time.monotonic()

    def run_todo(self):
        """Send the requests the poller queued (server_info, manifest), one per MIN_GAP_S."""
        while True:
            with self.todo_lock:
                if not self.todo:
                    return
                cmd, params, tag = self.todo[0]
            res, err, t = self.request(cmd, **params)
            with self.todo_lock:
                self.todo.pop(0)
            if cmd == "server_info":
                i = (res or {}).get("info", {})
                self.emit(
                    {
                        "ev": "si",
                        "n": tag,
                        "st": i.get("server_state"),
                        "vseq": i.get("validated_ledger", {}).get("seq"),
                        "vl": i.get("complete_ledgers"),
                        "peers": i.get("peers"),
                        "q": i.get("validation_quorum"),
                        "err": err,
                        "t": round(t, 3),
                    }
                )
            elif cmd == "manifest":
                d = (res or {}).get("details") or {}
                self.emit(
                    {
                        "ev": "mf",
                        "n": tag,
                        "mk": params["public_key"],
                        "sk": d.get("ephemeral_key"),
                        "seq": d.get("seq"),
                        "err": err,
                        "t": round(t, 3),
                    }
                )

    # ---- VHS poller thread
    def poller(self, due, done, vl_done):
        os.makedirs(os.path.join(self.out, "vhs"), exist_ok=True)
        os.makedirs(os.path.join(self.out, "vl"), exist_ok=True)
        made = len([n for n in done])
        for n, when in enumerate(due):
            if n in done:
                continue
            while not _stop and time.time() < when:
                time.sleep(min(1.0, when - time.time()))
            if _stop:
                return
            if time.time() - when > self.poll_s / 2:
                self.emit({"ev": "vhs_skip", "n": n, "due": when, "reason": "collector_down"})
                self.log(f"VHS poll {n} skipped (collector was down at {iso(when)})")
                continue
            if made >= self.polls:
                return
            made += 1
            r = http_get(self.vhs_url, os.path.join(self.out, "vhs", f"poll-{n:03d}.json"))
            self.emit({"ev": "vhs", "n": n, "due": when, **r})
            self.log(
                f"VHS poll {n} status={r['status']} bytes={r['bytes']} sha256={r['sha256']} err={r['err']}"
            )
            with self.todo_lock:
                self.todo.append(("server_info", {}, n))
            if n in vl_polls(self.polls) and n not in vl_done:
                v = http_get(self.vl_url, os.path.join(self.out, "vl", f"vl-{n:03d}.json"))
                self.emit({"ev": "vl", "n": n, "due": when, **v})
                self.log(f"VL fetch {n} status={v['status']} bytes={v['bytes']} sha256={v['sha256']}")
            if n in (0, self.polls - 1) and r["status"] == 200:
                try:
                    with open(os.path.join(self.out, "vhs", f"poll-{n:03d}.json"), "rb") as fh:
                        vals = json.loads(fh.read()).get("validators", [])
                except (OSError, ValueError):
                    vals = []
                keys = sorted({v["master_key"] for v in vals if v.get("master_key")})
                with self.todo_lock:
                    self.todo.extend(("manifest", {"public_key": k}, n) for k in keys)

    def run(self):
        global _stop
        torn = drop_torn_tail(self.path)
        st = scan(self.path)
        now = time.time()
        first = st["first"]
        if first:
            poll0, self.poll_s, self.polls, end = (
                first["poll0"],
                first["poll_s"],
                first["polls"],
                first["end"],
            )
        else:
            poll0 = round(now + self.lead_min * 60, 3)
            end = round(poll0 + (self.polls - 1) * self.poll_s + 180, 3)
        self.s, self.c, self.prev_li = st["sessions"] + 1, st["c"], st["last"]
        self.resumed, self.first_conn = st["sessions"] > 0, True
        self.fh = open(self.path, "a")
        self.emit(
            {
                "ev": "session",
                "s": self.s,
                "start": round(now, 3),
                "poll0": poll0,
                "poll_s": self.poll_s,
                "polls": self.polls,
                "end": end,
                "resumed": self.resumed,
                "last_ledger": st["last"],
                "torn_bytes": torn,
                "ver": VERSION,
            }
        )
        self.log(
            f"session {self.s} poll0={iso(poll0)} end={iso(end)} resumed={self.resumed} "
            f"last={st['last']} torn={torn}"
        )
        due = schedule(poll0, self.poll_s, self.polls)
        th = threading.Thread(target=self.poller, args=(due, st["polls"], st["vl"]), daemon=True)
        th.start()
        reason = "window_end"
        while True:
            if _stop:
                reason = f"signal {_stop}"
                break
            if time.time() >= end:
                with self.todo_lock:
                    pending = len(self.todo)
                if not pending or time.time() >= end + 300:
                    break
            try:
                self.connect()
                while not _stop:
                    got = self.poll(1.0)
                    if got:
                        self.on_message(*got)
                    self.run_todo()
                    if time.monotonic() - self.last_ledger_m > STALL_S:
                        raise ConnectionError(f"no ledger for {STALL_S:.0f} s")
                    if time.time() >= end:
                        with self.todo_lock:
                            if not self.todo:
                                break
                if time.time() >= end:
                    continue
            except (OSError, ConnectionError, ValueError, KeyError) as e:
                t = time.time()
                self.emit({"ev": "disc", "s": self.s, "c": self.c, "t": round(t, 3), "reason": str(e)[:200]})
                self.log(f"DISCONNECT c={self.c}: {e}")
                try:
                    self.ws.close()
                except (OSError, AttributeError):
                    pass
                time.sleep(RECONNECT_S)
                continue
        if reason == "window_end":
            _stop = "window_end"  # ends the poller thread
        th.join(timeout=HTTP_TIMEOUT_S + 5)
        self.emit({"ev": "stop", "s": self.s, "t": round(time.time(), 3), "reason": reason})
        self.log(f"stop: {reason}")
        self.fh.close()
        try:
            self.ws.close()
        except (OSError, AttributeError):
            pass
        return 0 if reason == "window_end" else 2


def verify_bodies(out):
    """Every vhs/vl event's body file must exist with the recorded size and SHA-256. Returns the
    number of problems (0 = all bodies verified)."""
    import gzip

    path = os.path.join(out, "record.ndjson")
    opener = open if os.path.exists(path) else gzip.open
    path = path if os.path.exists(path) else path + ".gz"
    ok = bad = 0
    with opener(path, "rt") as fh:
        for line in fh:
            o = json.loads(line)
            if o["ev"] not in ("vhs", "vl") or not o.get("file"):
                continue
            try:
                with open(os.path.join(out, o["file"]), "rb") as b:
                    body = b.read()
            except OSError:
                body = None
            if (
                body is not None
                and len(body) == o["bytes"]
                and hashlib.sha256(body).hexdigest() == o["sha256"]
            ):
                ok += 1
            else:
                bad += 1
                print(f"MISMATCH {o['ev']} {o['n']} {o['file']}")
    print(f"bodies verified: {ok} ok, {bad} bad")
    return bad


def _sig(signum, _frame):
    global _stop
    _stop = signal.Signals(signum).name


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="record streams and VHS polls until the window ends")
    r.add_argument("--out", required=True, help="output directory (record.ndjson is appended)")
    r.add_argument("--lead-min", type=float, default=130, help="stream lead-in before poll 0 (first session)")
    r.add_argument("--polls", type=int, default=73, help="number of VHS polls (first session, max 73)")
    r.add_argument("--poll-s", type=float, default=600, help="seconds between VHS polls (first session)")
    r.add_argument("--url", default="wss://127.0.0.1:6005/", help="the node's PUBLIC WebSocket port")
    r.add_argument("--vhs-url", default=VHS_URL)
    r.add_argument("--vl-url", default=VL_URL)
    r.add_argument("--log", default=None)
    vb = sub.add_parser("verify-bodies", help="check every stored body against its recorded SHA-256")
    vb.add_argument("--out", required=True, help="directory with record.ndjson[.gz], vhs/ and vl/")
    a = p.parse_args(argv)
    if a.cmd == "verify-bodies":
        return 1 if verify_bodies(a.out) else 0
    if not 1 <= a.polls <= 73:
        p.error("--polls must be 1..73")
    if a.poll_s < 60 or a.lead_min < 0:
        p.error("--poll-s must be >= 60 and --lead-min >= 0")
    os.makedirs(a.out, exist_ok=True)
    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    socket.setdefaulttimeout(30)
    return Recorder(a.out, a.lead_min, a.polls, a.poll_s, a.url, a.log, a.vhs_url, a.vl_url).run()


if __name__ == "__main__":
    sys.exit(main())
