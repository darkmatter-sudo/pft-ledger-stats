"""Shared code of txapi/: account-history API audit against a ledger-scan ground truth (Python 3 stdlib only).

Ground truth is a forward scan of validated ledgers (`ledger` with transactions + expand) on the own node.
For every transaction the set of accounts `account_tx` must list it under is derived exactly like postfiatd
indexes it (TxMeta::getAffectedAccounts, src/libxrpl/protocol/TxMeta.cpp:142-210 at RULES_SHA): every
AccountID field of each affected node's NewFields (CreatedNode) or FinalFields (Modified/DeletedNode), the
issuer of LowLimit/HighLimit/TakerPays/TakerGets, and the issuer inside an MPTokenIssuanceID. AccountID field
names come from the node's own `server_definitions` (stored in plan.json).

Discrepancy classes (one row per finding, see reconcile()):
  MISSING    a truth transaction of the account inside [min, max] that the paged result never returned
  EXTRA      a returned transaction that is not in the truth set of that account and range
  DUPLICATE  the same hash returned more than once across the pages of one paging run
  ORDER      returned rows not in (ledger_index, TransactionIndex) ascending (forward) / descending order
  MARKER     a page longer than its limit, a repeated marker, a marker that does not point at the next
             returned row, a short page that still carries a marker, or a run stopped by the page guard
  META       tx fields, meta, ledger_index, TransactionIndex or validated differ from the truth
  RANGE      a returned row outside the requested [ledger_index_min, ledger_index_max], or the response's
             echoed ledger_index_min/max differ from the request
"""

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from collections import Counter

RULES_SHA = "0085a1ff885d6a446369cf73a4430f75af22be55"  # postfiatorg/postfiatd main, version 1.0.9
CLASSES = ("MISSING", "EXTRA", "DUPLICATE", "ORDER", "MARKER", "META", "RANGE")
LIMITS = (1, 7, 200)
ISSUER_AMOUNT_FIELDS = ("LowLimit", "HighLimit", "TakerPays", "TakerGets")  # TxMeta.cpp:173-176
ACCOUNT_ZERO = "rrrrrrrrrrrrrrrrrrrrrhoLvTp"
# keys the server adds to a transaction's JSON (not part of the signed transaction). `warning` is a
# response-level key ("load" when the client nears its resource limit) that `tx` returns next to the
# transaction fields because its result is flat; run live-1 hashed it into 48 own-node tx_sha values.
SERVER_TX_KEYS = frozenset(
    {"hash", "ctid", "date", "inLedger", "ledger_index", "metaData", "meta", "validated", "status", "warning"}
)
# meta keys tx/account_tx add and `ledger` does not (Tx.cpp:273-274, AccountTx.cpp:351-352 at RULES_SHA:
# insertNFTSyntheticInJson -> nftoken_id, nftoken_ids, offer_id; insertMPTokenIssuanceID -> mpt_issuance_id)
SYNTHETIC_META_KEYS = frozenset({"nftoken_id", "nftoken_ids", "offer_id", "mpt_issuance_id"})
B58 = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"
RETRY_ERRORS = frozenset({"tooBusy", "slowDown", "noNetwork", "noCurrent", "noClosed", "internal"})


class CapReached(RuntimeError):
    pass


def canon(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha(o):
    return hashlib.sha256(canon(o).encode()).hexdigest()


def tx_sha(tx):
    return sha({k: v for k, v in tx.items() if k not in SERVER_TX_KEYS})


def meta_sha(meta):
    return sha({k: v for k, v in meta.items() if k not in SYNTHETIC_META_KEYS})


def b58check(payload):
    data = payload + hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    n, out = int.from_bytes(data, "big"), ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return B58[0] * (len(data) - len(data.lstrip(b"\0"))) + out


def account_id(b):
    return b58check(b"\0" + b)


def mpt_issuer(mpt_id_hex):
    """MPTokenIssuanceID = 4-byte sequence + 20-byte issuer AccountID (MPTIssue::getIssuer)."""
    raw = bytes.fromhex(mpt_id_hex)
    return account_id(raw[4:24]) if len(raw) == 24 else None


def affected_accounts(meta, account_fields):
    """Accounts whose account_tx lists this transaction (TxMeta.cpp:142-210)."""
    out = set()
    for node in meta.get("AffectedNodes", []):
        ((kind, body),) = node.items()
        inner = body.get("NewFields" if kind == "CreatedNode" else "FinalFields")  # TxMeta.cpp:151-152
        if not isinstance(inner, dict):
            continue  # index == -1: no such inner object (TxMeta.cpp:154)
        for k, v in inner.items():
            if k in account_fields:  # STAccount (TxMeta.cpp:164-171)
                if isinstance(v, str) and v and v != ACCOUNT_ZERO:
                    out.add(v)
            elif k in ISSUER_AMOUNT_FIELDS and isinstance(v, dict):  # TxMeta.cpp:172-191
                iss = v.get("issuer")
                if iss is None and "mpt_issuance_id" in v:
                    iss = mpt_issuer(v["mpt_issuance_id"])
                if iss and iss != ACCOUNT_ZERO:
                    out.add(iss)
            elif k == "MPTokenIssuanceID" and isinstance(v, str):  # TxMeta.cpp:192-203
                iss = mpt_issuer(v)
                if iss and iss != ACCOUNT_ZERO:
                    out.add(iss)
    return sorted(out)


def truth_ledger(ledger, account_fields):
    """One ground-truth record from a `ledger` result (transactions + expand)."""
    txs = []
    for t in ledger.get("transactions", []):
        meta = t.get("metaData") or t.get("meta")
        txs.append(
            {
                "hash": t["hash"],
                "ti": meta["TransactionIndex"],
                "type": t.get("TransactionType"),
                "result": meta.get("TransactionResult"),
                "affected": affected_accounts(meta, account_fields),
                "tx_sha": tx_sha(t),
                "meta_sha": meta_sha(meta),
            }
        )
    txs.sort(key=lambda r: r["ti"])
    return {
        "ledger_index": int(ledger["ledger_index"]),
        "ledger_hash": ledger["ledger_hash"],
        "parent_hash": ledger["parent_hash"],
        "close_time_iso": ledger.get("close_time_iso"),
        "txs": txs,
    }


def row_of(entry):
    """Compact row of one account_tx entry (api_version 1, binary false)."""
    tx, meta = entry.get("tx") or {}, entry.get("meta") or {}
    return [
        tx.get("hash"),
        tx.get("ledger_index"),
        meta.get("TransactionIndex"),
        tx_sha(tx),
        meta_sha(meta),
        bool(entry.get("validated")),
    ]


class Rpc:
    """JSON-RPC client with a request rate, a hard request cap and exact per-method request counts.
    Every HTTP request (retries included) counts toward the cap and the counters."""

    def __init__(self, name, url, rate, cap, retries=5, backoff=2.0, log=print, sleep=time.sleep):
        self.name, self.url, self.cap = name, url, cap
        self.gap = 1.0 / rate
        self.retries, self.backoff, self.log, self.sleep = retries, backoff, log, sleep
        self.last = 0.0
        self.n = 0
        self.by_method = Counter()
        self.retried = Counter()

    def _post(self, body):
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())

    def call(self, method, params):
        body = json.dumps({"method": method, "params": [params]}).encode()
        for attempt in range(self.retries + 1):
            if self.n >= self.cap:
                raise CapReached(f"{self.name}: request cap {self.cap} reached")
            wait = self.last + self.gap - time.monotonic()
            if wait > 0:
                self.sleep(wait)
            self.last = time.monotonic()
            self.n += 1
            self.by_method[method] += 1
            err = None
            try:
                res = self._post(body).get("result", {})
            except (urllib.error.URLError, OSError, ValueError) as e:
                res, err = None, f"{type(e).__name__}"
            if res is not None:
                err = res.get("error") if res.get("status") == "error" else None
                if err not in RETRY_ERRORS:
                    return res
            if attempt < self.retries:
                self.retried[method] += 1
                self.log(f"RETRY {self.name} {method} attempt={attempt + 1} error={err}")
                self.sleep(self.backoff * (2**attempt))
        return res if res is not None else {"status": "error", "error": err}

    def counts(self):
        return {"requests": self.n, "by_method": dict(self.by_method), "retries": dict(self.retried)}


class Jsonl:
    """Append-only JSONL file; every record is flushed and fsync'd before write() returns."""

    def __init__(self, path):
        self.path = path
        repair_tail(path)
        self.f = open(path, "a", encoding="utf-8")

    def write(self, obj):
        self.f.write(canon(obj) + "\n")
        self.f.flush()
        os.fsync(self.f.fileno())

    def close(self):
        self.f.close()


def repair_tail(path):
    """Drop a torn last line (no trailing newline) left by a crash; returns bytes dropped."""
    if not os.path.exists(path):
        return 0
    with open(path, "rb+") as f:
        data = f.read()
        if not data or data.endswith(b"\n"):
            return 0
        cut = data.rfind(b"\n") + 1
        f.truncate(cut)
        return len(data) - cut


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.endswith("\n") and line.strip()]


def load_truth(path):
    return {r["ledger_index"]: r for r in read_jsonl(path)}


def expected(truth, account, lo, hi, forward):
    """Truth rows of account in [lo, hi] in the order account_tx must return them."""
    rows = []
    for li in range(lo, hi + 1):
        for t in truth[li]["txs"]:
            if account in t["affected"]:
                rows.append((li, t["ti"], t["hash"]))
    return rows if forward else rows[::-1]


def truth_index(truth):
    """hash -> (ledger_index, tx record)."""
    return {t["hash"]: (li, t) for li, r in truth.items() for t in r["txs"]}


def finding(cls, key, detail):
    server, seg, account, limit, fwd = key
    return {
        "class": cls,
        "server": server,
        "seg": seg,
        "account": account,
        "limit": limit,
        "dir": "fwd" if fwd else "back",
        "detail": detail,
    }


def reconcile_run(key, pages, truth, tidx, lo, hi, stop="end"):
    """Findings of one paging run: key = (server, seg, account, limit, forward); pages in request order.

    RANGE is one finding per run and side (rows below ledger_index_min / above ledger_index_max, with the
    count). The other classes use the rows inside [lo, hi] of the pages that form the paging sequence
    (`seq`; a forward probe page that was followed by a restart is not part of it). Returns
    (findings, stats) with stats = returned (in-range sequence rows), expected, below, above."""
    server, seg, account, limit, fwd = key
    out = []
    below, above, low = 0, 0, None
    for i, p in enumerate(pages):
        if not p.get("error") and (p.get("li_min"), p.get("li_max")) != (lo, hi):
            out.append(finding("RANGE", key, f"page {i} echoed [{p.get('li_min')},{p.get('li_max')}] != [{lo},{hi}]"))
        for r in p.get("rows", []):
            if not isinstance(r[1], int) or r[1] < lo:
                below += 1
                low = r[1] if low is None or not isinstance(r[1], int) else min(low, r[1])
            elif r[1] > hi:
                above += 1
    if below:
        out.append(finding("RANGE", key, f"{below} rows below ledger_index_min {lo} (lowest {low})"))
    if above:
        out.append(finding("RANGE", key, f"{above} rows above ledger_index_max {hi}"))
    seq = [p for p in pages if p.get("seq", True)]
    rows = []
    seen_markers = set()
    for i, p in enumerate(seq):
        if p.get("error"):
            out.append(finding("MARKER", key, f"page {p.get('page', i)} error {p['error']}"))
            continue
        if len(p["rows"]) > limit:
            out.append(finding("MARKER", key, f"page {p.get('page', i)} has {len(p['rows'])} rows > limit {limit}"))
        m = p.get("marker")
        last = i + 1 == len(seq)
        if m is not None:
            mk = (m.get("ledger"), m.get("seq"))
            if mk in seen_markers:
                out.append(finding("MARKER", key, f"page {p.get('page', i)} repeats marker {mk}"))
            seen_markers.add(mk)
            if len(p["rows"]) < limit:
                out.append(
                    finding(
                        "MARKER", key, f"page {p.get('page', i)} short ({len(p['rows'])}<{limit}) but has marker {mk}"
                    )
                )
            nxt = seq[i + 1].get("rows", [])[:1] if not last else []
            if nxt and (nxt[0][1], nxt[0][2]) != mk:
                out.append(finding("MARKER", key, f"marker {mk} != next row ({nxt[0][1]},{nxt[0][2]})"))
            if last and stop not in ("below_min",):
                out.append(finding("MARKER", key, f"run stopped with open marker {mk} (stop {stop})"))
        rows.extend(r for r in p["rows"] if isinstance(r[1], int) and lo <= r[1] <= hi)
    exp = expected(truth, account, lo, hi, fwd)
    exp_hashes = [h for _, _, h in exp]
    exp_set = set(exp_hashes)
    got = [r[0] for r in rows]
    got_set = set(got)
    for h, c in sorted(Counter(got).items()):
        if c > 1:
            out.append(finding("DUPLICATE", key, f"{h} returned {c}x"))
    for h in exp_hashes:
        if h not in got_set:
            out.append(finding("MISSING", key, h))
    in_range_any = sorted(
        {r[0] for p in pages for r in p.get("rows", []) if isinstance(r[1], int) and lo <= r[1] <= hi}
    )
    for h in in_range_any:
        if h not in exp_set:
            why = "not in truth" if h not in tidx else "account not affected"
            out.append(finding("EXTRA", key, f"{h} ({why})"))
    for r in rows:
        h, li, ti, tsha, msha, val = r
        if h not in exp_set:
            continue
        tli, t = tidx[h]
        bad = [
            n
            for n, a, b in (
                ("ledger_index", li, tli),
                ("TransactionIndex", ti, t["ti"]),
                ("tx", tsha, t["tx_sha"]),
                ("meta", msha, t["meta_sha"]),
                ("validated", val, True),
            )
            if a != b
        ]
        if bad:
            out.append(finding("META", key, f"{h} differs: {','.join(bad)}"))
    first = []
    for h in got:
        if h in exp_set and h not in first:
            first.append(h)
    want = [h for h in exp_hashes if h in set(first)]
    if first != want:
        k = next(i for i, (a, b) in enumerate(zip(first, want, strict=True)) if a != b)
        out.append(finding("ORDER", key, f"position {k}: got {first[k]} want {want[k]}"))
    return out, {"returned": len(rows), "expected": len(exp), "below": below, "above": above}


def reconcile_lookup(rec, tidx):
    """Findings of one `tx` lookup (class, detail) against the truth."""
    h = rec["hash"]
    if rec.get("error"):
        return [("MISSING", f"{h} error {rec['error']}")]
    tli, t = tidx[h]
    bad = [
        n
        for n, a, b in (
            ("ledger_index", rec.get("ledger_index"), tli),
            ("TransactionIndex", rec.get("ti"), t["ti"]),
            ("tx", rec.get("tx_sha"), t["tx_sha"]),
            ("meta", rec.get("meta_sha"), t["meta_sha"]),
            ("validated", rec.get("validated"), True),
        )
        if a != b
    ]
    return [("META", f"{h} differs: {','.join(bad)}")] if bad else []
