"""Shared helpers for memos/: privacy-safe memo rows, Memos serialization size, percentiles, RPC client.

A transaction row keeps only what the census needs and never any memo content:
  ledger_index, tx_index, hash, type, result, account (12-hex token, see account_token), fee,
  memo_count, memos: [{type_label, type_len, format_label, format_len, data_len}] (lengths in bytes),
  memo_malformed (Memos present but not the documented shape), and, filled in by the collector
  from the binary answer, blob_len, meta_len, memos_ser_len, memos_in_blob.

MemoData is reduced to its byte length. MemoType / MemoFormat become a label only when the decoded
bytes are a short identifier (LABEL_RE); anything else is a class such as `other:text`.
"""

import hashlib
import http.client
import json
import math
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hashverify"))
from lib_hashverify import vl_prefix  # noqa: E402

LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+/:=-]{0,47}")
# Serialized field headers (XRPL binary format): Memos STArray(15) field 9, Memo STObject(14) field 10,
# MemoType/MemoData/MemoFormat Blob(7) fields 12/13/14, end-of-object / end-of-array markers.
F_MEMOS, F_MEMO, F_END_OBJ, F_END_ARR = 0xF9, 0xEA, 0xE1, 0xF1
MEMO_FIELDS = (("MemoType", 0x7C), ("MemoData", 0x7D), ("MemoFormat", 0x7E))
ACCOUNT_SALT = b"memos-v1|"


def account_token(account):
    """Stable 12-hex token for an account. Not a secret (the ledger is public); it keeps address
    lists out of the published files while letting every reader recompute it for a known address."""
    return hashlib.sha256(ACCOUNT_SALT + str(account).encode()).hexdigest()[:12]


def decode_hex(value):
    """bytes, or None when the value is not an even-length hex string."""
    if not isinstance(value, str) or len(value) % 2:
        return None
    try:
        return bytes.fromhex(value)
    except ValueError:
        return None


def label(value):
    """(label, byte length) for a MemoType / MemoFormat value; never returns free text."""
    if value is None:
        return "missing", None
    raw = decode_hex(value)
    if raw is None:
        return "malformed", None
    if not raw:
        return "empty", 0
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        return "other:binary", len(raw)
    if LABEL_RE.fullmatch(text):
        return text, len(raw)
    if all(0x20 <= ord(c) < 0x7F for c in text):
        return ("other:long-text" if len(raw) > 48 else "other:text"), len(raw)
    return "other:binary", len(raw)


def parse_memos(tx):
    """(memo rows, malformed flag, serialized Memos bytes or None) for one JSON transaction.

    The serialized bytes are rebuilt from the hex values in canonical field order and are used only to
    measure the field and to prove the reading against tx_blob; they are never written anywhere."""
    memos = tx.get("Memos")
    if memos is None:
        return [], False, None
    if not isinstance(memos, list):
        return [], True, None
    rows, malformed, ser = [], False, bytearray([F_MEMOS])
    for item in memos:
        m = item.get("Memo") if isinstance(item, dict) else None
        if not isinstance(m, dict):
            malformed = True
            continue
        tl, tlen = label(m.get("MemoType"))
        fl, flen = label(m.get("MemoFormat"))
        data = m.get("MemoData")
        draw = decode_hex(data) if data is not None else b""
        if draw is None or "malformed" in (tl, fl):
            malformed = True
        rows.append(
            {
                "type_label": tl,
                "type_len": tlen,
                "format_label": fl,
                "format_len": flen,
                "data_len": None if data is None else (len(draw) if draw is not None else None),
            }
        )
        ser.append(F_MEMO)
        for name, code in MEMO_FIELDS:
            raw = decode_hex(m[name]) if name in m else None
            if raw is not None:
                ser += bytes([code]) + vl_prefix(len(raw)) + raw
        ser.append(F_END_OBJ)
    ser.append(F_END_ARR)
    return rows, malformed, (None if malformed else bytes(ser))


def tx_row(tx, ledger_index):
    """Privacy-safe row for one expanded JSON transaction (`ledger` metaData or `tx` meta form)."""
    meta = tx.get("metaData") or tx.get("meta") or {}
    memos, malformed, ser = parse_memos(tx)
    row = {
        "ledger_index": int(ledger_index),
        "tx_index": meta.get("TransactionIndex"),
        "hash": tx.get("hash"),
        "type": tx.get("TransactionType"),
        "result": meta.get("TransactionResult"),
        "account": account_token(tx.get("Account")),
        "fee": int(tx.get("Fee", 0)),
        "memo_count": len(memos),
        "memos": memos,
        "memo_malformed": malformed,
    }
    return row, ser


def memo_bytes(row):
    """Sum of MemoType + MemoData + MemoFormat bytes of one row (fields with unknown length count 0)."""
    return sum((m["type_len"] or 0) + (m["data_len"] or 0) + (m["format_len"] or 0) for m in row["memos"])


def percentile(values, p):
    """Nearest-rank percentile of a list (p in [0, 100]); None for an empty list."""
    if not 0 <= p <= 100:
        raise ValueError(f"percentile {p} outside [0, 100]")
    if not values:
        return None
    s = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(s)))
    return s[rank - 1]


def txids_digest(hashes):
    """sha256 over the sorted upper-case tx hashes of one ledger, joined by newlines."""
    return hashlib.sha256("\n".join(sorted(h.upper() for h in hashes)).encode()).hexdigest()


class RpcError(Exception):
    pass


RETRY_ERRORS = {"lgrNotFound", "internal", "tooBusy", "slowDown", "noNetwork", "noCurrent", "notReady"}


class Rpc:
    """Persistent-connection JSON-RPC client: one request at a time, at least `gap` s apart, logged
    exponential backoff on transport errors and RETRY_ERRORS, exact request counts per method."""

    def __init__(self, url, gap=0.5, retries=6, backoff=2.0, log=print, sleep=time.sleep, conn_factory=None):
        u = urllib.parse.urlsplit(url)
        self.host, self.port, self.path = u.hostname, u.port, (u.path or "/")
        self.https = u.scheme == "https"
        self.gap, self.retries, self.backoff, self.log, self.sleep = gap, retries, backoff, log, sleep
        self.conn_factory = conn_factory or self._connect
        self.conn, self.last = None, 0.0
        self.counts, self.retry_events = {}, []

    def _connect(self):
        cls = http.client.HTTPSConnection if self.https else http.client.HTTPConnection
        return cls(self.host, self.port, timeout=30)

    def _post(self, body):
        if self.conn is None:
            self.conn = self.conn_factory()
        self.conn.request("POST", self.path, body, {"Content-Type": "application/json"})
        resp = self.conn.getresponse()
        data = resp.read()
        if resp.status != 200:
            raise RpcError(f"HTTP {resp.status}")
        return json.loads(data)

    def call(self, method, params, tag=""):
        body = json.dumps({"method": method, "params": [params]})
        for attempt in range(1, self.retries + 2):
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                self.sleep(wait)
            self.last = time.monotonic()
            self.counts[method] = self.counts.get(method, 0) + 1
            try:
                res = self._post(body).get("result", {})
                err = res.get("error")
                if res.get("status") == "error" or err:
                    if err in RETRY_ERRORS:
                        raise RpcError(f"rpc error {err}")
                    raise RpcError(f"fatal rpc error {err}: {res.get('error_message', '')}")
                return res
            except (OSError, http.client.HTTPException, ValueError, RpcError) as e:
                if self.conn is not None:
                    self.conn.close()
                    self.conn = None
                if str(e).startswith("fatal") or attempt > self.retries:
                    raise RpcError(f"{method} {tag}: {e} (attempt {attempt})") from e
                delay = self.backoff * 2 ** (attempt - 1)
                ev = {"method": method, "tag": tag, "attempt": attempt, "error": str(e)[:200], "sleep": delay}
                self.retry_events.append(ev)
                self.log(f"RETRY {method} {tag} attempt={attempt} error={str(e)[:200]!r} sleep={delay}s")
                self.sleep(delay)
        raise AssertionError("unreachable")
