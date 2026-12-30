#!/usr/bin/env python3
"""Probe the edges of the public history horizon and sample its advertised range for gaps (stdlib only).

Read-only. For each distinct floor F found in the collector's JSONL (--horizon), or given with --floor:
  edge   `ledger` (header only) for F-1, F and F+1. F-1 is expected to fail with lgrNotFound.
  txnear the first ledger at or above F whose header has a non-zero transaction_hash (at most --scan
         headers, F.. F+scan-1), then that ledger again with transactions=true; the returned tx count is
         recorded.
  gap    --gaps random ledgers (seeded RNG, seed printed and stored) across the advertised range of the
         most recent sample [floor, tip], each fetched as a header; anything but a header for the
         requested index is reported.
Requests go to --public one at a time, --pause seconds apart, with the retry/backoff of
lib_horizon.rpc (every failed attempt is stored). Output: one JSONL row per request in --out.
Re-ask: an lgrNotFound for a ledger at or above the probe's floor (F, F+1, scan, gap; never F-1) is asked
again up to --reask times, --reask-pause seconds apart, stopping at the first other answer. Every answer is
kept as its own row ("reask": 0 for the first ask, 1.. for repeats), so a transient in-range miss stays
visible next to the answer that followed it.

  python3 -u probe_edges.py --horizon data/horizon.jsonl --out data/probes.jsonl --seed 20261230
"""

import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_horizon as L  # noqa: E402

PUBLIC = "https://rpc.testnet.postfiat.org"
ZERO = "0" * 64


def log(msg):
    print(f"{L.utcnow()} {msg}", flush=True)


def outcome(result):
    """(status, header) where status is 'present', an RPC error code, or 'no_response'."""
    if result is None:
        return "no_response", None
    if result.get("status") == "error":
        return result.get("error") or "error", None
    led = result.get("ledger") or {}
    return "present", led


def header_row(led, want):
    idx = int(led.get("ledger_index", -1))
    txs = led.get("transactions")
    return {
        "ledger_index": idx,
        "index_matches": idx == want,
        "ledger_hash": led.get("ledger_hash"),
        "close_time_iso": led.get("close_time_iso"),
        "transaction_hash": led.get("transaction_hash"),
        "tx_count": len(txs) if isinstance(txs, list) else None,
    }


class Prober:
    def __init__(self, url, out, pause, sleep=time.sleep, rpc=L.rpc, reask=0, reask_pause=5.0):
        self.url, self.out, self.pause, self.sleep, self.rpc = url, out, pause, sleep, rpc
        self.reask, self.reask_pause = reask, reask_pause
        self.requests = 0

    def get(self, kind, floor, ledger, transactions=False):
        row = self.ask(kind, floor, ledger, transactions, 0)
        n = 0
        while row["status"] == "lgrNotFound" and ledger >= floor and n < self.reask:
            n += 1
            row = self.ask(kind, floor, ledger, transactions, n, self.reask_pause)
        return row

    def ask(self, kind, floor, ledger, transactions, reask, pause=None):
        if self.requests:
            self.sleep(self.pause if pause is None else pause)
        self.requests += 1
        params = {"ledger_index": ledger, "transactions": transactions, "expand": False}
        result, attempts, errors = self.rpc(self.url, "ledger", params)
        status, led = outcome(result)
        row = {
            "t": L.utcnow(),
            "kind": kind,
            "floor": floor,
            "ledger": ledger,
            "transactions": transactions,
            "status": status,
            "attempts": attempts,
            "errors": errors,
            "reask": reask,
        }
        if led is not None:
            row.update(header_row(led, ledger))
        self.out.write(json.dumps(row, sort_keys=True) + "\n")
        self.out.flush()
        extra = f" hash={row.get('ledger_hash')} txs={row.get('tx_count')}" if led is not None else ""
        log(
            f"{kind:6s} floor={floor} ledger={ledger} tx={int(transactions)} -> {status} "
            f"attempts={attempts}{extra}" + (f" reask={reask}" if reask else "")
        )
        return row


def floors_and_range(path):
    """Distinct public floors in first-seen order, and (floor, tip) of the last good sample."""
    floors, last = [], None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            info = (row.get("public") or {}).get("info") or {}
            f, t = info.get("floor"), info.get("tip")
            if f is None:
                continue
            if f not in floors:
                floors.append(f)
            last = (f, t)
    return floors, last


def run(prober, floors, rng_range, gaps, seed, scan):
    for f in floors:
        for led in (f - 1, f, f + 1):
            prober.get("edge", f, led)
        for led in range(f, f + scan):
            row = prober.get("scan", f, led)
            if row["status"] == "present" and row.get("transaction_hash") not in (None, ZERO):
                prober.get("txnear", f, led, transactions=True)
                break
        else:
            log(f"txnear floor={f}: no tx-bearing ledger in {scan} headers")
    lo, hi = rng_range
    rng = random.Random(seed)
    picks = sorted(rng.randint(lo, hi) for _ in range(gaps))
    log(f"gap sample: {gaps} ledgers in [{lo}, {hi}] seed={seed}")
    for led in picks:
        prober.get("gap", lo, led)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--horizon", help="collector JSONL (floors and last range are read from it)")
    p.add_argument("--floor", type=int, action="append", help="probe this floor (repeatable)")
    p.add_argument("--tip", type=int, help="top of the gap-sample range (with --floor)")
    p.add_argument("--out", required=True)
    p.add_argument("--public", default=PUBLIC)
    p.add_argument("--gaps", type=int, default=50)
    p.add_argument("--seed", type=int, default=20261230)
    p.add_argument("--scan", type=int, default=20, help="max headers scanned for a tx-bearing ledger")
    p.add_argument("--pause", type=float, default=1.0)
    p.add_argument("--reask", type=int, default=2, help="repeats of an in-range lgrNotFound (0 = off)")
    p.add_argument("--reask-pause", type=float, default=5.0)
    args = p.parse_args(argv)

    if args.horizon:
        floors, last = floors_and_range(args.horizon)
    else:
        floors, last = list(args.floor or []), None
    if args.floor and args.tip:
        last = (min(args.floor), args.tip)
    if not floors or last is None:
        p.error("no floor/range: give --horizon with good samples, or --floor and --tip")
    log(
        f"floors={floors} gap_range={list(last)} gaps={args.gaps} seed={args.seed} reask={args.reask} "
        f"public={args.public}"
    )
    with open(args.out, "a", encoding="utf-8") as out:
        prober = Prober(args.public, out, args.pause, reask=args.reask, reask_pause=args.reask_pause)
        run(prober, floors, last, args.gaps, args.seed, args.scan)
    log(f"done: {prober.requests} requests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
