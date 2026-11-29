#!/usr/bin/env python3
"""Resumable, read-only consensus-round timing recorder (Python 3 stdlib only).

Subscribes to the `ledger` stream of your own node's loopback WebSocket and stamps every
`ledgerClosed` message with this host's monotonic clock and UTC clock at the moment the frame was
read. After each ledger it samples `server_info` (last_close converge_time / proposers, quorum,
server_state) and then `ledger_closed`; the sample belongs to that ledger only when the closed
ledger is still the streamed one afterwards (see `assoc` below). Only the public, read-only commands
in ALLOWED_COMMANDS are sent, and never more than one request per second (MIN_GAP_S, counted from
the previous send, the subscribe included). Run it inside the node container's network namespace
(run-collector.sh): the WebSocket port listens on the container's own loopback.

Record: one JSON object per line in DIR/record.ndjson, appended. On start a torn last line is cut,
so a kill loses at most one line. `ev` is one of
  session  collector (re)start: {s, start, end, resumed, last_ledger, torn_bytes, host, ver}
           `end` is fixed by the first session; resumed sessions keep it.
  conn     connected + subscribed: {s, c, t, m, res, sub_li}; res = close_time_resolution of the
           validated ledger at connect (one `ledger` request per connection)
  ledger   ledgerClosed stream message: {s, c, li, lh, ct, txn, fb, rb, t, m}
           t = UTC unix seconds, m = time.monotonic() of this process, both taken when read
  lc       sample after ledger `after`: {s, c, after, vseq, conv, prop, q, st, lcl, lclh, assoc, t, m}
           assoc = (lcl == after): the closed ledger after server_info returned was still `after`,
           so last_close described that ledger's round
  skip     samples not taken because a newer ledger arrived first: {s, c, after, n}
  gap      ledgers the stream never delivered: {s, from, to, count, reason, t}
           reason = stream_skip (same connection) | reconnect | restart (collector was down)
  disc     connection lost: {s, c, t, m, reason}
  stop     clean stop: {s, t, reason}
"""

import argparse
import json
import os
import select
import signal
import socket
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "txflow"))  # python3 -I drops the script dir
from wsclient import WsClient  # noqa: E402

VERSION = 1
ALLOWED_COMMANDS = {"subscribe", "server_info", "ledger_closed", "ledger"}
MIN_GAP_S = 1.0
STALL_S = 60.0
RECONNECT_S = 5.0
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
    """(sessions, window end, last ledger index) of an existing record."""
    sessions, end, last = 0, None, None
    if not os.path.exists(path):
        return sessions, end, last
    with open(path) as fh:
        for line in fh:
            o = json.loads(line)
            if o["ev"] == "session":
                sessions += 1
                end = o["end"] if end is None else end
            elif o["ev"] == "ledger":
                last = o["li"] if last is None else max(last, o["li"])
    return sessions, end, last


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


class Recorder:
    def __init__(self, out, host, hours, url, log):
        self.path = os.path.join(out, "record.ndjson")
        self.host, self.hours, self.url, self.logf = host, hours, url, log
        self.lim = Limiter()
        self.id = 0
        self.prev_li = None
        self.want = None  # ledger index waiting for its lc sample

    # ---- output
    def emit(self, obj):
        self.fh.write(json.dumps(obj, separators=(",", ":"), sort_keys=True) + "\n")
        self.fh.flush()

    def log(self, msg):
        line = f"{iso(time.time())} {msg}"
        print(line, flush=True)
        if self.logf:
            with open(self.logf, "a") as fh:
                fh.write(line + "\n")

    # ---- websocket
    def poll(self, timeout):
        """Next decoded message, or None after `timeout` seconds without one. The clocks are read
        right after the frame is complete, before any decoding."""
        if not self.ws._buf:
            r, _, _ = select.select([self.ws.sock], [], [], max(0.0, timeout))
            if not r:
                return None
        raw = self.ws.recv()
        t, m = time.time(), time.monotonic()
        return json.loads(raw), t, m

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
                    raise ConnectionError(f"{cmd}: {msg.get('error', msg.get('status'))}")
                return msg["result"], got[1], got[2]
            self.on_message(*got)

    # ---- stream handling
    def on_message(self, msg, t, m):
        if msg.get("type") != "ledgerClosed":
            return
        li = int(msg["ledger_index"])
        if self.prev_li is not None and li <= self.prev_li:
            return  # duplicate / out of order: the first arrival wins
        if self.prev_li is not None and li > self.prev_li + 1:
            reason = "stream_skip" if self.c_seen else self.jump
            self.gap(self.prev_li + 1, li - 1, reason, t)
        self.c_seen = True
        self.prev_li = li
        self.emit(
            {
                "ev": "ledger",
                "s": self.s,
                "c": self.c,
                "li": li,
                "lh": msg["ledger_hash"],
                "ct": int(msg["ledger_time"]),
                "txn": int(msg.get("txn_count", 0)),
                "fb": int(msg.get("fee_base", 0)),
                "rb": int(msg.get("reserve_base", 0)),
                "t": round(t, 6),
                "m": round(m, 6),
            }
        )
        if self.want is not None:
            self.skipped += 1
        self.want = li

    def gap(self, lo, hi, reason, t):
        self.emit(
            {
                "ev": "gap",
                "s": self.s,
                "from": lo,
                "to": hi,
                "count": hi - lo + 1,
                "reason": reason,
                "t": round(t, 6),
            }
        )
        self.log(f"GAP {lo}-{hi} ({hi - lo + 1}) {reason}")

    def sample(self):
        after = self.want
        self.want = None
        if self.skipped:
            self.emit({"ev": "skip", "s": self.s, "c": self.c, "after": after, "n": self.skipped})
            self.skipped = 0
        info, _, _ = self.request("server_info")
        closed, t, m = self.request("ledger_closed")
        i = info["info"]
        lc = i.get("last_close", {})
        lcl = int(closed["ledger_index"])
        self.emit(
            {
                "ev": "lc",
                "s": self.s,
                "c": self.c,
                "after": after,
                "vseq": int(i.get("validated_ledger", {}).get("seq", 0)),
                "conv": lc.get("converge_time_s"),
                "prop": lc.get("proposers"),
                "q": i.get("validation_quorum"),
                "st": i.get("server_state"),
                "lcl": lcl,
                "lclh": closed["ledger_hash"],
                "assoc": lcl == after,
                "t": round(t, 6),
                "m": round(m, 6),
            }
        )

    def open_ws(self):
        return WsClient(self.url, timeout=10)

    def connect(self):
        self.ws = self.open_ws()
        self.c += 1
        self.c_seen = False
        self.jump = "restart" if self.c == 1 and self.resumed else "reconnect"
        self.want, self.skipped = None, 0
        led, _, _ = self.request("ledger", ledger_index="validated")
        res = int(led["ledger"]["close_time_resolution"])
        sub, t, m = self.request("subscribe", streams=["ledger"])
        self.emit(
            {
                "ev": "conn",
                "s": self.s,
                "c": self.c,
                "t": round(t, 6),
                "m": round(m, 6),
                "res": res,
                "sub_li": int(sub.get("ledger_index", 0)),
            }
        )
        self.log(f"connected c={self.c} res={res} sub_li={sub.get('ledger_index')}")

    def run(self):
        torn = drop_torn_tail(self.path)
        n, end, last = scan(self.path)
        now = time.time()
        end = end if end is not None else round(now + self.hours * 3600, 3)
        self.s, self.c, self.prev_li = n + 1, 0, last
        self.fh = open(self.path, "a")
        self.emit(
            {
                "ev": "session",
                "s": self.s,
                "start": round(now, 6),
                "end": end,
                "resumed": n > 0,
                "last_ledger": last,
                "torn_bytes": torn,
                "host": self.host,
                "ver": VERSION,
            }
        )
        self.log(f"session {self.s} host={self.host} end={iso(end)} resumed={n > 0} last={last} torn={torn}")
        self.resumed = n > 0
        reason = "window_end"
        while True:
            if _stop:
                reason = f"signal {_stop}"
                break
            if time.time() >= end:
                break
            try:
                self.connect()
                last_ledger_m = time.monotonic()
                while not _stop and time.time() < end:
                    got = self.poll(1.0)
                    if got:
                        before = self.prev_li
                        self.on_message(*got)
                        if self.prev_li != before:
                            last_ledger_m = time.monotonic()
                    if self.want is not None:
                        self.sample()
                    if time.monotonic() - last_ledger_m > STALL_S:
                        raise ConnectionError(f"no ledger for {STALL_S:.0f} s")
            except (OSError, ConnectionError, ValueError, KeyError) as e:
                t, m = time.time(), time.monotonic()
                self.emit(
                    {
                        "ev": "disc",
                        "s": self.s,
                        "c": self.c,
                        "t": round(t, 6),
                        "m": round(m, 6),
                        "reason": str(e)[:200],
                    }
                )
                self.log(f"DISCONNECT c={self.c}: {e}")
                try:
                    self.ws.close()
                except (OSError, AttributeError):
                    pass
                time.sleep(RECONNECT_S)
                continue
        self.emit({"ev": "stop", "s": self.s, "t": round(time.time(), 6), "reason": reason})
        self.log(f"stop: {reason}")
        self.fh.close()
        try:
            self.ws.close()
        except (OSError, AttributeError):
            pass
        return 0 if reason == "window_end" else 2


def _sig(signum, _frame):
    global _stop
    _stop = signal.Signals(signum).name


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="record the ledger stream until the window ends")
    r.add_argument("--out", required=True, help="output directory (record.ndjson is appended)")
    r.add_argument("--host", required=True, help="label written into the session line")
    r.add_argument("--hours", type=float, required=True, help="window length (first session only)")
    r.add_argument("--url", default="ws://127.0.0.1:6006/")
    r.add_argument("--log", default=None)
    a = p.parse_args(argv)
    if a.hours <= 0:
        p.error("--hours must be > 0")
    os.makedirs(a.out, exist_ok=True)
    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    socket.setdefaulttimeout(30)
    return Recorder(a.out, a.host, a.hours, a.url, a.log).run()


if __name__ == "__main__":
    sys.exit(main())
