#!/usr/bin/env python3
"""24 h history-horizon window: public server_info every 10 min, own node in parallel (stdlib only).

Read-only. Per slot it sends ONE server_info to the public endpoint (default
https://rpc.testnet.postfiat.org; retried with backoff 2/4/8/16 s on transport errors, HTTP 429/5xx or a
transient RPC error, every failed attempt recorded) and, at the same moment in a second thread, one
server_info to our own node (default http://127.0.0.1:5005/). Nothing else is requested.

Slots are fixed: slot i is due at --start + i * --interval, for i in 0..--samples-1, so a restarted run
(Restart=on-failure) resumes at the next unrecorded slot. A slot whose due time passed more than half an
interval ago is written as kind="missed" instead of being sampled late. Rows are appended to --out
(JSONL, fsynced; a torn last line from a crash is cut off and counted on restart). Only whitelisted
server_info fields are kept (complete_ledgers, parsed segments, floor, tip, build_version, server_state,
validated_ledger seq/hash, peers); host identifiers such as hostid or pubkey_node are never stored.

  python3 -u collect_horizon.py --out pubhorizon/data/horizon.jsonl --start 2026-12-30T02:00:00Z
"""

import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_horizon as L  # noqa: E402

PUBLIC = "https://rpc.testnet.postfiat.org"
OWN = "http://127.0.0.1:5005/"


def log(msg):
    print(f"{L.utcnow()} {msg}", flush=True)


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def load_done(path):
    """Slot numbers already written; cuts a torn last line. Returns (done_set, torn_bytes)."""
    done, torn = set(), 0
    if not os.path.exists(path):
        return done, torn
    with open(path, "rb") as fh:
        data = fh.read()
    good = data[: data.rfind(b"\n") + 1] if data and not data.endswith(b"\n") else data
    if good != data:
        torn = len(data) - len(good)
        with open(path, "wb") as fh:
            fh.write(good)
    for line in good.splitlines():
        done.add(json.loads(line)["slot"])
    return done, torn


def summarize(result):
    """Whitelisted view of a server_info result (or None)."""
    if result is None:
        return None
    if result.get("status") == "error":
        return {"rpc_error": result.get("error")}
    info = result.get("info", {})
    cl = info.get("complete_ledgers")
    out = {
        "complete_ledgers": cl,
        "build_version": info.get("build_version"),
        "server_state": info.get("server_state"),
        "peers": info.get("peers"),
    }
    vl = info.get("validated_ledger") or {}
    out["validated_seq"] = vl.get("seq")
    out["validated_hash"] = vl.get("hash")
    try:
        segs = L.parse_segments(cl)
        out["segments"] = [list(s) for s in segs]
        out["floor"], out["tip"] = L.floor_tip(segs)
    except ValueError as e:
        out["parse_error"] = str(e)
    return out


def query(url, retries, timeout, box):
    t0 = time.time()
    result, attempts, errors = L.rpc(url, "server_info", {}, timeout=timeout, retries=retries)
    box.update(
        t=iso(t0),
        attempts=attempts,
        retries=attempts - 1,
        errors=errors,
        ok=result is not None,
        info=summarize(result),
        seconds=round(time.time() - t0, 3),
    )


def sample(slot, due, args):
    pub, own = {}, {}
    threads = [
        threading.Thread(target=query, args=(args.public, args.retries, args.timeout, pub)),
        threading.Thread(target=query, args=(args.own, 2, 10, own)),
    ]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return {"slot": slot, "kind": "sample", "due": iso(due), "public": pub, "own": own}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--start", required=True, help="UTC time of slot 0, e.g. 2026-12-30T02:00:00Z")
    p.add_argument("--interval", type=int, default=600)
    p.add_argument("--samples", type=int, default=145, help="145 slots = 0 h .. 24 h inclusive")
    p.add_argument("--public", default=PUBLIC)
    p.add_argument("--own", default=OWN)
    p.add_argument("--retries", type=int, default=5)
    p.add_argument("--timeout", type=int, default=20)
    args = p.parse_args(argv)

    start = parse_iso(args.start)
    end = start + (args.samples - 1) * args.interval
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    done, torn = load_done(args.out)
    log(
        f"window start={iso(start)} end={iso(end)} interval={args.interval}s samples={args.samples} "
        f"public={args.public} already_recorded={len(done)} torn_tail_bytes={torn}"
    )
    with open(args.out, "a", encoding="utf-8") as fh:
        for slot in range(args.samples):
            if slot in done:
                continue
            due = start + slot * args.interval
            now = time.time()
            if now > due + args.interval / 2:
                row = {"slot": slot, "kind": "missed", "due": iso(due), "noticed": iso(now)}
                log(f"slot {slot:3d} MISSED due={iso(due)}")
            else:
                if due > now:
                    time.sleep(due - now)
                row = sample(slot, due, args)
                pi, oi = row["public"].get("info") or {}, row["own"].get("info") or {}
                log(
                    f"slot {slot:3d} public ok={row['public']['ok']} retries={row['public']['retries']} "
                    f"cl={pi.get('complete_ledgers')} build={pi.get('build_version')} "
                    f"| own ok={row['own']['ok']} "
                    f"cl={oi.get('complete_ledgers')} state={oi.get('server_state')}"
                )
                for e in row["public"]["errors"]:
                    log(f"slot {slot:3d} public retry reason: {e}")
            fh.write(json.dumps(row, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    log("window complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
