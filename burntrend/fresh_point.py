#!/usr/bin/env python3
"""Take one fresh validated-ledger header point from the own node and the public RPC (stdlib only).

Own node: `ledger` (validated) through `docker exec CONTAINER curl` to the admin port inside the
container. Public RPC: the same ledger_index from PUBLIC (default https://rpc.testnet.postfiat.org/),
retried up to 5 times 3 s apart while it is not yet validated there. Both raw `ledger` objects are printed
as RAW lines. CHECK lines: ledger_index, ledger_hash, total_coins and close_time equal on both sides, both
validated, and the ledger hash recomputed from the header fields equals the reported hash on both sides.

Writes OUT (JSON) with the agreed point and both raw objects. Exit 0 iff every CHECK is ok.
Two own-node requests and at most 5 public requests in total.

Usage: ./fresh_point.py --out fresh_point.json [--container postfiatd] [--public URL]
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract_points as E  # noqa: E402

FIELDS = ("ledger_index", "ledger_hash", "total_coins", "close_time")


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def own_ledger(container, docker):
    body = json.dumps({"method": "ledger", "params": [{"ledger_index": "validated"}]})
    cmd = docker + ["exec", container, "curl", "-s", "-m", "15", "-X", "POST", "-H",
                    "Content-Type: application/json", "-d", body, "http://127.0.0.1:5005/"]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=40, check=True)
    return json.loads(out.stdout)["result"]


def public_ledger(url, index):
    body = json.dumps({"method": "ledger", "params": [{"ledger_index": index}]}).encode()
    for attempt in range(1, 6):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.loads(r.read())["result"]
        if res.get("validated"):
            return res, attempt
        print(f"RETRY public attempt={attempt} status={res.get('status')} validated={res.get('validated')}")
        time.sleep(3)
    raise SystemExit("public RPC never returned the ledger as validated")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--container", default="postfiatd")
    ap.add_argument("--public", default="https://rpc.testnet.postfiat.org/")
    ap.add_argument("--no-sudo", action="store_true")
    a = ap.parse_args()
    docker = ["docker"] if a.no_sudo else ["sudo", "docker"]

    t0 = utc()
    own = own_ledger(a.container, docker)
    print(f"RAW own {t0} {json.dumps(own, sort_keys=True)}")
    oh = own["ledger"]
    pub, attempts = public_ledger(a.public, int(oh["ledger_index"]))
    t1 = utc()
    print(f"RAW public {t1} attempts={attempts} {json.dumps(pub, sort_keys=True)}")
    ph = pub["ledger"]

    def norm(h):
        return {"ledger_index": int(h["ledger_index"]), "ledger_hash": h["ledger_hash"].upper(),
                "total_coins": int(h["total_coins"]), "close_time": int(h["close_time"])}

    o, p = norm(oh), norm(ph)
    checks = [("validated own", bool(own.get("validated")), str(own.get("validated"))),
              ("validated public", bool(pub.get("validated")), str(pub.get("validated")))]
    for k in FIELDS:
        checks.append((f"{k} own==public", o[k] == p[k], f"{o[k]} vs {p[k]}"))
    for side, h in (("own", oh), ("public", ph)):
        rh = E.header_hash(h)
        checks.append((f"recomputed hash {side}", rh == h["ledger_hash"].upper(), f"{rh} vs {h['ledger_hash']}"))
    fails = 0
    for name, ok, detail in checks:
        print(f"CHECK {'ok' if ok else 'FAIL'} {name}: {detail}")
        fails += not ok
    doc = dict(o, close_time_iso=E.ripple_to_iso(o["close_time"]), fetched_utc=t0, public_fetched_utc=t1,
               public_url=a.public, own=oh, public=ph)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, sort_keys=True, indent=1)
        f.write("\n")
    print(f"FRESH ledger={o['ledger_index']} close={doc['close_time_iso']} total_coins={o['total_coins']} "
          f"hash={o['ledger_hash']} fails={fails}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
