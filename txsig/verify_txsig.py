#!/usr/bin/env python3
"""txsig: verify every transaction signature, its authorization and its tx ID over a ledger range.

Read-only. Online mode reads `ledger` (binary + JSON hash list) and `ledger_entry` (binary, pinned
to the parent ledger hash) from one server and writes a gzipped JSONL record; --offline re-runs the
same checks from a record without any RPC. Outputs in --out: txsig.csv (one row per transaction),
ledgers.csv (per ledger), summary.json; stdout ends with `SUMMARY ... fails=N`.

Exit codes: 0 = every transaction passed, 1 = any failure (FAIL lines name hash + reasons),
2 = RPC failure, 3 = bad arguments / record.
"""

import argparse
import collections
import csv
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import lib_txsig as L  # noqa: E402

RETRY_ERRORS = {"slowDown", "tooBusy", "internal", "lgrNotFound", "noNetwork", "noCurrent"}
TX_COLUMNS = [
    "ledger_index",
    "tx_index",
    "hash",
    "tx_type",
    "account",
    "delegate",
    "class",
    "key_type",
    "auth",
    "auth_state",
    "low_s",
    "signers",
    "weight",
    "quorum",
    "result",
    "reasons",
]


class RpcFailure(Exception):
    pass


class Rpc:
    def __init__(self, url, gap=0.0, attempts=7):
        self.url, self.gap, self.attempts = url, gap, attempts
        self.calls = self.retries = 0

    def __call__(self, method, params, retry=RETRY_ERRORS):
        delay = 2.0
        for attempt in range(1, self.attempts + 1):
            if self.gap:
                time.sleep(self.gap)
            self.calls += 1
            err = None
            try:
                req = urllib.request.Request(
                    self.url,
                    json.dumps({"method": method, "params": [params]}).encode(),
                    {"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=60) as r:
                    res = json.load(r)["result"]
                if res.get("status") == "success" or res.get("error") not in retry:
                    return res
                err = res.get("error")
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                err = type(e).__name__
            if attempt < self.attempts:
                self.retries += 1
                print(f"RETRY method={method} error={err} attempt={attempt} sleep={delay:g}", flush=True)
                time.sleep(delay)
                delay *= 2
        raise RpcFailure(f"{method} {params} -> {err}")


def collect_ledger(rpc, n, fallback=None):
    """One record line: binary txs, reported hashes, parent-ledger state for every keylet read.
    A `ledger_entry` the primary answers with `internal` (postfiatd logs "Missing node": the object
    was pruned from that historical state tree) is read from `fallback`, pinned to the same parent
    ledger hash, and listed in `state_fallback`."""
    js = rpc("ledger", {"ledger_index": n, "transactions": True})
    if js.get("status") != "success" or not js.get("validated"):
        raise RpcFailure(f"ledger {n}: {js.get('error', 'not validated')}")
    led = js["ledger"]
    b = rpc(
        "ledger", {"ledger_hash": led["ledger_hash"], "transactions": True, "expand": True, "binary": True}
    )
    if b.get("status") != "success":
        raise RpcFailure(f"ledger {n} binary: {b.get('error')}")
    txs = [{"blob": t["tx_blob"], "meta": t["meta"]} for t in b["ledger"]["transactions"]]
    keylets = set()
    for t in txs:
        try:
            keylets.update(L.needed_keylets(L.decode_tx(bytes.fromhex(t["blob"]))))
        except (L.CodecError, KeyError, IndexError):
            pass  # the verifier reports parse_error; nothing to look up
    keylets.add(L.AMENDMENTS_KEYLET)  # RequireFullyCanonicalSig at the parent ledger
    state, fell_back = {}, []
    no_internal = RETRY_ERRORS - {"internal"}
    for k in sorted(keylets):
        params = {"index": k.hex().upper(), "ledger_hash": led["parent_hash"], "binary": True}
        e = rpc("ledger_entry", params, retry=no_internal)
        if e.get("error") == "internal" and fallback is not None:
            print(f"FALLBACK ledger={n} keylet={k.hex().upper()} primary=internal", flush=True)
            e = fallback("ledger_entry", params, retry=no_internal)
            fell_back.append(k.hex().upper())
        if e.get("status") == "success":
            state[k.hex().upper()] = e["node_binary"]
        elif e.get("error") == "entryNotFound":
            state[k.hex().upper()] = None
        else:
            raise RpcFailure(f"ledger_entry {k.hex()} @ {led['parent_hash']}: {e.get('error')}")
    return {
        "ledger_index": int(led["ledger_index"]),
        "ledger_hash": led["ledger_hash"],
        "parent_hash": led["parent_hash"],
        "reported_hashes": led["transactions"],
        "txs": txs,
        "parent_state": state,
        "state_fallback": fell_back,
    }


def verify_ledger(rec):
    """-> (tx rows, ledger row). Transactions are checked in TransactionIndex order; each one's
    AccountRoot/SignerList changes are overlaid before the next is checked."""
    state = L.AuthState(
        {bytes.fromhex(k): (bytes.fromhex(v) if v else None) for k, v in rec["parent_state"].items()}
    )
    reported = collections.Counter(h.upper() for h in rec["reported_hashes"])
    ordered = []
    for t in rec["txs"]:
        blob = bytes.fromhex(t["blob"])
        if t["meta"] is None:  # a signed but never-submitted control (standalone fixtures)
            idx, changes = None, []
        else:
            try:
                idx, changes = L.meta_changes(bytes.fromhex(t["meta"]))
            except (L.CodecError, KeyError, IndexError):
                idx, changes = None, None
        ordered.append((idx if idx is not None else 1 << 32, blob, changes))
    ordered.sort(key=lambda x: x[0])
    rows = []
    computed = collections.Counter()
    for idx, blob, changes in ordered:
        h = L.tx_id(blob).hex().upper()
        computed[h] += 1
        try:
            res = L.verify_tx(blob, h if h in reported else None, state)
        except KeyError as e:  # a keylet the record does not hold
            res = {"class": "single", "reasons": ["state_not_recorded"], "detail": str(e)}
        if h not in reported:
            res["reasons"].insert(0, "hash_mismatch")
        if changes is None:
            res["reasons"].append("meta_parse_error")
        else:
            state.apply_meta(changes)
        row = {c: res.get(c, "") for c in TX_COLUMNS}
        row.update(
            ledger_index=rec["ledger_index"],
            tx_index="" if idx == 1 << 32 else idx,
            hash=h,
            result="fail" if res["reasons"] else "pass",
            reasons=";".join(res["reasons"]),
        )
        rows.append(row)
    led = {
        "ledger_index": rec["ledger_index"],
        "ledger_hash": rec["ledger_hash"],
        "txs": len(rows),
        "reported": sum(reported.values()),
        "set_match": "yes" if computed == reported else "no",
        "keylets": len(rec["parent_state"]),
        "fallback": len(rec.get("state_fallback", [])),
        "canonical_required": "yes" if state.require_canonical else "no",
        "fails": sum(r["result"] == "fail" for r in rows),
    }
    return rows, led


def read_record(path):
    with gzip.open(path, "rt") as fh:
        for line in fh:
            yield json.loads(line)


def summarize(rows, ledgers, rpc=None, fallback=None):
    c = collections.Counter
    s = {
        "ledgers": len(ledgers),
        "first": min((x["ledger_index"] for x in ledgers), default=None),
        "last": max((x["ledger_index"] for x in ledgers), default=None),
        "consecutive": sorted(x["ledger_index"] for x in ledgers)
        == list(
            range(
                min((x["ledger_index"] for x in ledgers), default=0),
                max((x["ledger_index"] for x in ledgers), default=-1) + 1,
            )
        ),
        "ledgers_with_txs": sum(x["txs"] > 0 for x in ledgers),
        "set_mismatch_ledgers": [x["ledger_index"] for x in ledgers if x["set_match"] != "yes"],
        "txs": len(rows),
        "pass": sum(r["result"] == "pass" for r in rows),
        "fail": sum(r["result"] == "fail" for r in rows),
        "by_class": dict(c(r["class"] for r in rows)),
        "by_key_type": dict(c(r["key_type"] for r in rows if r["key_type"])),
        "by_auth": dict(c(r["auth"] for r in rows if r["auth"])),
        "by_auth_state": dict(c(r["auth_state"] for r in rows if r["auth_state"])),
        "by_tx_type": dict(c(r["tx_type"] for r in rows)),
        "signatures_verified": sum(
            (int(r["signers"]) if r["class"] == "multi" else 1)
            for r in rows
            if r["class"] in ("single", "multi")
            and "bad_signature" not in r["reasons"]
            and "missing_signature" not in r["reasons"]
            and "parse_error" not in r["reasons"]
        ),
        "secp256k1_low_s": sum(r["low_s"] == "yes" for r in rows),
        "noncanonical_high_s": sum(r["low_s"] == "no" for r in rows),
        "reasons": dict(c(x for r in rows for x in r["reasons"].split(";") if x)),
        "failures": [
            {"ledger_index": r["ledger_index"], "hash": r["hash"], "reasons": r["reasons"]}
            for r in rows
            if r["result"] == "fail"
        ],
    }
    s["state_fallback_entries"] = sum(x["fallback"] for x in ledgers)
    s["canonical_required_ledgers"] = sum(x["canonical_required"] == "yes" for x in ledgers)
    s["state_fallback_ledgers"] = [x["ledger_index"] for x in ledgers if x["fallback"]]
    if rpc is not None:
        s["rpc_calls"], s["rpc_retries"] = rpc.calls, rpc.retries
    if fallback is not None:
        s["fallback_rpc_calls"] = fallback.calls
    return s


def parse_range(text):
    a, _, b = text.partition("-")
    a, b = int(a), int(b)
    if b < a:
        raise ValueError("empty range")
    return a, b


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--source", help="JSON-RPC URL (read-only methods only)")
    src.add_argument("--offline", help="gzipped JSONL record to re-verify without RPC")
    ap.add_argument("--range", help="A-B ledger range (online mode)")
    ap.add_argument("--record", help="write the gzipped JSONL record here (online mode)")
    ap.add_argument("--gap", type=float, default=0.0, help="seconds between RPC calls")
    ap.add_argument(
        "--fallback",
        help="JSON-RPC URL for ledger_entry objects the source cannot serve (internal = pruned "
        "state node); same parent ledger hash, 0.5 s gap, listed per ledger",
    )
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.source and not a.range:
        ap.error("--source needs --range")
    os.makedirs(a.out, exist_ok=True)
    rows, ledgers, rpc, fb = [], [], None, None
    try:
        if a.offline:
            source = read_record(a.offline)
        else:
            lo, hi = parse_range(a.range)
            rpc = Rpc(a.source, a.gap)
            fb = Rpc(a.fallback, 0.5) if a.fallback else None
            rec_fh = gzip.open(a.record, "wt") if a.record else None

            def online():
                for n in range(lo, hi + 1):
                    rec = collect_ledger(rpc, n, fb)
                    if rec_fh:
                        rec_fh.write(json.dumps(rec, sort_keys=True) + "\n")
                    yield rec

            source = online()
        for rec in source:
            r, led = verify_ledger(rec)
            rows += r
            ledgers.append(led)
            for x in r:
                if x["result"] == "fail":
                    print(
                        f"FAIL ledger={x['ledger_index']} hash={x['hash']} reasons={x['reasons']}", flush=True
                    )
            if led["set_match"] != "yes":
                print(
                    f"FAIL ledger={led['ledger_index']} check=tx_set computed={led['txs']} "
                    f"reported={led['reported']}",
                    flush=True,
                )
    except RpcFailure as e:
        print(f"RPC_FAILURE {e}", flush=True)
        return 2
    except (OSError, ValueError, KeyError) as e:
        print(f"BAD_INPUT {type(e).__name__}: {e}", flush=True)
        return 3
    finally:
        if a.source and a.record and "rec_fh" in locals() and rec_fh:
            rec_fh.close()
    with open(os.path.join(a.out, "txsig.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, TX_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(a.out, "ledgers.csv"), "w", newline="") as fh:
        cols = ["ledger_index", "ledger_hash", "txs", "reported", "set_match", "keylets", "fallback"]
        cols += ["canonical_required", "fails"]
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerows(ledgers)
    s = summarize(rows, ledgers, rpc, fb if a.source else None)
    with open(os.path.join(a.out, "summary.json"), "w") as fh:
        json.dump(s, fh, indent=1, sort_keys=True)
    fails = s["fail"] + len(s["set_mismatch_ledgers"])
    print(
        f"SUMMARY ledgers={s['ledgers']} range={s['first']}-{s['last']} "
        f"consecutive={s['consecutive']} txs={s['txs']} pass={s['pass']} "
        f"sigs_verified={s['signatures_verified']} classes={json.dumps(s['by_class'], sort_keys=True)} "
        f"keys={json.dumps(s['by_key_type'], sort_keys=True)} "
        f"auth={json.dumps(s['by_auth'], sort_keys=True)} "
        f"noncanonical={s['noncanonical_high_s']} fails={fails}",
        flush=True,
    )
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
