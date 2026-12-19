#!/usr/bin/env python3
"""Cross-check seeded collected transactions against a second endpoint (Python 3 stdlib only).

  crosscheck_memos.py --data memos/data [--seed 20261219] [--n 50] [--wss wss://ws.testnet.postfiat.org/]

Selection (deterministic for a given tx.jsonl and seed): tx rows sorted by (ledger_index, tx_index);
random.Random(seed) samples min(n/2, available) memo-bearing rows and fills the rest from rows without
memos. For each, the second endpoint (WebSocket API, a different transport and host name from the
collector's JSON-RPC URL) is asked `tx` twice (JSON, then binary) and the privacy-safe row is rebuilt
with the same code as the collector: lib_memos.tx_row + blob_len, meta_len, memos_ser_len, memos_in_blob.
Every key must equal the collected row. The second endpoint's server_info (hostid, complete_ledgers,
build) is printed so a reader can see how independent it is.

Writes DIR/crosscheck.jsonl (seed, selection, both rows, equal, diff keys; no MemoData) and prints one
`XCHECK <hash> ok|DIFF <keys>` line per transaction. Methods: server_info, tx. At most 2n+1 requests,
one at a time, >= --gap s apart, retries logged as RETRY lines.
Exit 0 = all equal, 1 = any difference, 2 = endpoint failure.
"""

import argparse
import base64
import json
import os
import random
import socket
import ssl
import struct
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from lib_memos import RpcError, tx_row  # noqa: E402

ROW_KEYS = (
    "ledger_index",
    "tx_index",
    "hash",
    "type",
    "result",
    "account",
    "fee",
    "memo_count",
    "memos",
    "memo_malformed",
    "blob_len",
    "meta_len",
    "memos_ser_len",
    "memos_in_blob",
)


class Wss:
    """Minimal RFC 6455 client: text frames, masked sends, ping/pong, fragmented and 64-bit frames."""

    def __init__(self, url, gap=0.5, retries=5, backoff=2.0, log=print):
        u = urllib.parse.urlsplit(url)
        self.host, self.port, self.path = u.hostname, u.port or 443, u.path or "/"
        self.gap, self.retries, self.backoff, self.log = gap, retries, backoff, log
        self.sock, self.last, self.n, self.counts = None, 0.0, 0, {}

    def _connect(self):
        raw = socket.create_connection((self.host, self.port), timeout=30)
        s = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall(
            f"GET {self.path} HTTP/1.1\r\nHost: {self.host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = s.recv(4096)
            if not chunk:
                raise OSError("handshake: connection closed")
            head += chunk
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status:
            raise OSError(f"handshake: {status!r}")
        self.buf = head.split(b"\r\n\r\n", 1)[1]
        self.sock = s

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise OSError("connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send(self, opcode, payload):
        mask = os.urandom(4)
        n = len(payload)
        hdr = bytes([0x80 | opcode])
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _message(self):
        parts = []
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            op = b0 & 0x0F
            if op == 0x9:
                self._send(0xA, payload)
                continue
            if op == 0x8:
                raise OSError("server closed the websocket")
            if op in (0x1, 0x0, 0x2):
                parts.append(payload)
                if b0 & 0x80:
                    return b"".join(parts)

    def call(self, command, params, tag=""):
        for attempt in range(1, self.retries + 2):
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.counts[command] = self.counts.get(command, 0) + 1
            try:
                if self.sock is None:
                    self._connect()
                self.n += 1
                self._send(0x1, json.dumps(dict(params, id=self.n, command=command)).encode())
                while True:
                    msg = json.loads(self._message())
                    if msg.get("id") == self.n:
                        break
                if msg.get("status") != "success":
                    raise RpcError(f"{msg.get('error')}: {msg.get('error_message', '')}")
                return msg["result"]
            except (OSError, ValueError, RpcError) as e:
                if self.sock is not None:
                    self.sock.close()
                    self.sock = None
                if attempt > self.retries:
                    raise RpcError(f"{command} {tag}: {e}") from e
                delay = self.backoff * 2 ** (attempt - 1)
                self.log(f"RETRY {command} {tag} attempt={attempt} error={str(e)[:160]!r} sleep={delay}s")
                time.sleep(delay)
        raise AssertionError("unreachable")


def select(rows, seed, n):
    """Seeded selection: up to n//2 memo rows, the rest without memos. Returns [(row, kind)]."""
    rows = sorted(rows, key=lambda t: (t["ledger_index"], t["tx_index"] if t["tx_index"] is not None else -1))
    rng = random.Random(seed)
    memo = [t for t in rows if t["memo_count"]]
    plain = [t for t in rows if not t["memo_count"]]
    k = min(n // 2, len(memo))
    picked = [(t, "memo") for t in rng.sample(memo, k)]
    picked += [(t, "no_memo") for t in rng.sample(plain, min(n - k, len(plain)))]
    return sorted(picked, key=lambda p: (p[0]["ledger_index"], p[0]["tx_index"] or 0))


def second_row(api, h):
    """Privacy-safe row for tx h rebuilt from the second endpoint's JSON + binary `tx` answers."""
    j = api.call("tx", {"transaction": h}, tag=h[:12])
    if not j.get("validated"):
        raise RpcError(f"tx {h}: not validated on the second endpoint")
    row, ser = tx_row(j, j["ledger_index"])
    b = api.call("tx", {"transaction": h, "binary": True}, tag=h[:12] + "/bin")
    blob, meta = bytes.fromhex(b["tx"]), bytes.fromhex(b["meta"])
    row.update(
        blob_len=len(blob),
        meta_len=len(meta),
        memos_ser_len=None if ser is None else len(ser),
        memos_in_blob=None if ser is None else ser in blob,
    )
    return row


def compare(collected, second):
    """Keys whose values differ (missing keys count as different)."""
    return [k for k in ROW_KEYS if collected.get(k, "<absent>") != second.get(k, "<absent>")]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True)
    p.add_argument("--seed", type=int, default=20261219)
    p.add_argument("--n", type=int, default=50)
    p.add_argument("--wss", default="wss://ws.testnet.postfiat.org/")
    p.add_argument("--gap", type=float, default=0.5)
    a = p.parse_args(argv)
    with open(os.path.join(a.data, "tx.jsonl")) as f:
        rows = [json.loads(line) for line in f if line.strip()]
    picked = select(rows, a.seed, a.n)
    print(
        f"SELECT seed={a.seed} n={len(picked)} memo={sum(k == 'memo' for _, k in picked)} "
        f"no_memo={sum(k == 'no_memo' for _, k in picked)} of tx_rows={len(rows)}"
    )
    api = Wss(a.wss, gap=a.gap)
    out, diffs = [], 0
    try:
        info = api.call("server_info", {}, tag="info")["info"]
        print(
            f"SECOND endpoint={a.wss} hostid={info.get('hostid')} build={info.get('build_version')} "
            f"complete_ledgers={info.get('complete_ledgers')}"
        )
        for t, kind in picked:
            s = second_row(api, t["hash"])
            d = compare(t, s)
            diffs += bool(d)
            print(
                f"XCHECK {t['hash']} ledger={t['ledger_index']} {kind} memos={t['memo_count']} "
                f"{'ok' if not d else 'DIFF ' + ','.join(d)}"
            )
            out.append(
                {
                    "seed": a.seed,
                    "kind": kind,
                    "hash": t["hash"],
                    "collected": t,
                    "second": s,
                    "equal": not d,
                    "diff": d,
                }
            )
    except RpcError as e:
        print(f"FAIL {e}")
        return 2
    with open(os.path.join(a.data, "crosscheck.jsonl"), "w") as f:
        f.writelines(json.dumps(r, sort_keys=True) + "\n" for r in out)
    print(f"XCHECK_RESULT checked={len(out)} diffs={diffs} requests={json.dumps(api.counts, sort_keys=True)}")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
