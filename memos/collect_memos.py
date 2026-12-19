#!/usr/bin/env python3
"""Read-only, resumable memo census collector over a pinned closed ledger window (Python 3 stdlib only).

  collect_memos.py --start A --end B --out DIR [--rpc URL] [--gap 0.5] [--pin SHA]
                   [--anchor-container postfiatd]

Methods sent: server_info, ledger. Nothing is signed or submitted.

Preflight (first start only, written to DIR/window.json): the RPC's complete_ledgers and validated
ledger, the window A..B (must lie inside complete_ledgers and be closed: B < validated ledger), the
repo pin, and an anchor: ledger B's hash from the own node (`docker exec <container> curl` on its
loopback admin port) next to the public answer. With the parent-hash chain checked over the whole
window (analyze_memos.py), every ledger header of the window is tied to the own node's validated
ledger B, so the census does not take the public RPC's word for any header.

Per ledger L (in order A..B):
  1. `ledger` L, transactions + expand (JSON): header fields and every transaction with its Memos
  2. only when the ledger has transactions or a non-zero transaction_hash: the same request with
     binary: true -> tx_blob + meta of every transaction
  checks recorded on the ledger row:
     hash_ok   ledger hash recomputed from the JSON header == reported (and == the binary answer's)
     root_ok   tx SHAMap root rebuilt from the blobs == header transaction_hash (zero root and no
               transactions for an empty ledger)
     ids_ok    tx IDs computed from the blobs == the JSON tx hashes (so tx_count is the header's count)
  and per transaction: blob_len, meta_len, memos_ser_len (size of the serialized Memos field) and
  memos_in_blob (that exact serialization occurs in tx_blob, i.e. lengths and labels were read right).

Outputs (DIR): tx.jsonl (one privacy-safe row per transaction, see lib_memos.tx_row; no MemoData),
ledgers.jsonl (one row per ledger), retries.jsonl (every failed attempt, also printed as RETRY lines),
window.json. Each ledger's tx lines are written before its ledger line, flushed and fsynced; on resume
a torn last line is cut and tx lines past the last ledger row are dropped, so a stop at any point
neither loses nor duplicates a ledger. SIGTERM/SIGINT stop after the current ledger.
Exit 0 = window complete, 2 = RPC failure after retries / preflight refused (resume later), 3 = stopped.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "hashverify"))
from lib_hashverify import ledger_hash, parse_ranges, tx_tree  # noqa: E402
from lib_memos import Rpc, RpcError, tx_row, txids_digest  # noqa: E402

ZERO_ROOT = "0" * 64
STOP = []


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print(f"{now()} {msg}", flush=True)


def own_ledger_hash(container, idx):
    body = json.dumps({"method": "ledger", "params": [{"ledger_index": idx}]})
    cmd = ["docker", "exec", container, "curl", "-s", "-m", "10", "-X", "POST",
           "-H", "Content-Type: application/json", "-d", body, "http://127.0.0.1:5005/"]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True).stdout
    res = json.loads(out)["result"]
    return {"ledger_hash": res.get("ledger_hash"), "validated": res.get("validated"),
            "ledger_index": int(res.get("ledger_index", -1)), "error": res.get("error")}


def read_lines(path):
    """Whole JSON lines of a file; a torn (unterminated or unparsable) last line is cut from the file."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        data = f.read()
    keep = data if data.endswith(b"\n") or not data else data[: data.rfind(b"\n") + 1]
    rows = []
    for line in keep.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            break
    good = b"".join(json.dumps(r, sort_keys=True).encode() + b"\n" for r in rows)
    if good != data:
        with open(path, "wb") as f:
            f.write(good)
            f.flush()
            os.fsync(f.fileno())
    return rows


def resume_state(out):
    """(next ledger to fetch or None, number of tx rows dropped) after repairing the output files."""
    ledgers = read_lines(os.path.join(out, "ledgers.jsonl"))
    txp = os.path.join(out, "tx.jsonl")
    txs = read_lines(txp)
    last = ledgers[-1]["ledger_index"] if ledgers else None
    keep = [t for t in txs if last is not None and t["ledger_index"] <= last]
    if len(keep) != len(txs):
        with open(txp, "w") as f:
            f.writelines(json.dumps(t, sort_keys=True) + "\n" for t in keep)
            f.flush()
            os.fsync(f.fileno())
    return (None if last is None else last + 1), len(txs) - len(keep)


def append(path, rows):
    if not rows:
        return
    with open(path, "a") as f:
        f.write("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        f.flush()
        os.fsync(f.fileno())


def fetch_ledger(rpc, idx):
    """(ledger row, tx rows) for ledger idx with every check of the module docstring."""
    a = rpc.call("ledger", {"ledger_index": idx, "transactions": True, "expand": True}, tag=idx)
    led = a["ledger"]
    if int(led["ledger_index"]) != idx or not led.get("closed") or not a.get("validated"):
        raise RpcError(f"ledger {idx}: answer ledger {led.get('ledger_index')} closed={led.get('closed')} "
                       f"validated={a.get('validated')}")
    rows, sers = [], {}
    for tx in led.get("transactions", []):
        row, ser = tx_row(tx, idx)
        rows.append(row)
        sers[row["hash"].upper()] = ser
    reported = str(led["ledger_hash"]).upper()
    hash_ok = ledger_hash(led) == reported and str(a.get("ledger_hash", reported)).upper() == reported
    th = str(led["transaction_hash"]).upper()
    binary = bool(rows) or th != ZERO_ROOT
    if binary:
        b = rpc.call("ledger", {"ledger_index": idx, "transactions": True, "expand": True, "binary": True},
                     tag=f"{idx}/bin")
        bled = b["ledger"]
        hash_ok = hash_ok and str(bled.get("ledger_hash", b.get("ledger_hash", ""))).upper() == reported
        root, ids = tx_tree(bled.get("transactions", []))
        blobs = {}
        for t in bled.get("transactions", []):
            blob = bytes.fromhex(t["tx_blob"])
            blobs[ids[len(blobs)]] = (blob, len(bytes.fromhex(t["meta"])))
        for r in rows:
            blob, meta_len = blobs.get(r["hash"].upper(), (None, None))
            ser = sers[r["hash"].upper()]
            r["blob_len"] = None if blob is None else len(blob)
            r["meta_len"] = meta_len
            r["memos_ser_len"] = None if ser is None else len(ser)
            r["memos_in_blob"] = None if ser is None else (blob is not None and ser in blob)
    else:
        root, ids = ZERO_ROOT, []
    lrow = {
        "ledger_index": idx,
        "ledger_hash": reported,
        "parent_hash": str(led["parent_hash"]).upper(),
        "close_time": int(led["close_time"]),
        "tx_count": len(rows),
        "tree_count": len(ids),
        "hash_ok": hash_ok,
        "root_ok": root == th,
        "ids_ok": sorted(ids) == sorted(r["hash"].upper() for r in rows),
        "binary_fetched": binary,
        "txids_sha256": txids_digest([r["hash"] for r in rows]),
    }
    return lrow, rows


def preflight(a, rpc):
    info = rpc.call("server_info", {}, tag="preflight")["info"]
    spans = parse_ranges(info.get("complete_ledgers", ""))
    validated = int(info.get("validated_ledger", {}).get("seq", 0))
    inside = any(lo <= a.start and a.end <= hi for lo, hi in spans)
    w = {"start": a.start, "end": a.end, "ledgers": a.end - a.start + 1, "rpc": a.rpc, "pin": a.pin,
         "preflight_utc": now(), "complete_ledgers": info.get("complete_ledgers"),
         "validated_ledger": validated, "build_version": info.get("build_version")}
    log(f"PREFLIGHT complete_ledgers={w['complete_ledgers']} validated={validated} window={a.start}-{a.end} "
        f"({w['ledgers']} ledgers) inside={inside} closed={a.end < validated}")
    if not inside or a.end >= validated or a.end < a.start:
        raise RpcError("window not inside complete_ledgers or not closed")
    end_pub = rpc.call("ledger", {"ledger_index": a.end}, tag="anchor")
    w["anchor"] = {"ledger_index": a.end, "public_hash": str(end_pub.get("ledger_hash", "")).upper(),
                   "public_validated": end_pub.get("validated")}
    if a.anchor_container:
        own = own_ledger_hash(a.anchor_container, a.end)
        w["anchor"].update({"own_hash": str(own["ledger_hash"] or "").upper(), "own_validated": own["validated"],
                            "own_error": own["error"]})
        w["anchor"]["match"] = bool(own["validated"]) and w["anchor"]["own_hash"] == w["anchor"]["public_hash"]
        log(f"ANCHOR ledger {a.end} own={w['anchor']['own_hash']} validated={own['validated']} "
            f"public={w['anchor']['public_hash']} match={w['anchor']['match']}")
        if not w["anchor"]["match"]:
            raise RpcError("anchor mismatch or own node lacks the window end")
    return w


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", type=int, required=True)
    p.add_argument("--end", type=int, required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--rpc", default="https://rpc.testnet.postfiat.org/")
    p.add_argument("--gap", type=float, default=0.5, help="min seconds between requests (default 0.5)")
    p.add_argument("--retries", type=int, default=6)
    p.add_argument("--pin", default="")
    p.add_argument("--anchor-container", default="")
    p.add_argument("--progress", type=int, default=1000, help="log a PROGRESS line every N ledgers")
    a = p.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    wpath = os.path.join(a.out, "window.json")
    retries_path = os.path.join(a.out, "retries.jsonl")
    rpc = Rpc(a.rpc, gap=a.gap, retries=a.retries, log=log)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: STOP.append(1))
    try:
        if os.path.exists(wpath):
            with open(wpath) as f:
                w = json.load(f)
            if (w["start"], w["end"]) != (a.start, a.end):
                log(f"REFUSE window.json has {w['start']}-{w['end']}, asked {a.start}-{a.end}")
                return 2
            nxt, dropped = resume_state(a.out)
            log(f"RESUME next={nxt} dropped_tx_rows={dropped}")
        else:
            w = preflight(a, rpc)
            with open(wpath, "w") as f:
                json.dump(w, f, indent=1, sort_keys=True)
                f.write("\n")
            nxt = None
        idx = a.start if nxt is None else nxt
        log(f"START ledger={idx} end={a.end} gap={a.gap}s")
        t0, n0 = time.monotonic(), idx
        while idx <= a.end:
            if STOP:
                log(f"STOPPED before ledger {idx} (signal); resume with the same arguments")
                return 3
            seen = len(rpc.retry_events)
            lrow, rows = fetch_ledger(rpc, idx)
            append(retries_path, [dict(e, logged_utc=now()) for e in rpc.retry_events[seen:]])
            append(os.path.join(a.out, "tx.jsonl"), rows)
            append(os.path.join(a.out, "ledgers.jsonl"), [lrow])
            if not (lrow["hash_ok"] and lrow["root_ok"] and lrow["ids_ok"]):
                log(f"CHECK_FAIL ledger {idx} hash_ok={lrow['hash_ok']} root_ok={lrow['root_ok']} "
                    f"ids_ok={lrow['ids_ok']}")
            if (idx - a.start + 1) % a.progress == 0:
                rate = (idx - n0 + 1) / max(time.monotonic() - t0, 1e-9)
                log(f"PROGRESS ledger={idx} done={idx - a.start + 1}/{w['ledgers']} rate={rate:.2f} ledgers/s "
                    f"requests={json.dumps(rpc.counts, sort_keys=True)} retries={len(rpc.retry_events)}")
            idx += 1
    except (RpcError, subprocess.SubprocessError, OSError, KeyError, ValueError) as e:
        append(retries_path, [{"fatal": str(e)[:300], "logged_utc": now()}])
        log(f"FAIL {e}; resume with the same arguments")
        return 2
    log(f"DONE window={a.start}-{a.end} requests={json.dumps(rpc.counts, sort_keys=True)} "
        f"retries={len(rpc.retry_events)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
