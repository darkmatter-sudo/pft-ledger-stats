# One-off check of run live-1 META findings (read-only, 1 req/s to the public RPC, 48 requests):
#   python3 -I txapi/metaproof_live1.py txapi txapi/data/live-1 https://rpc.testnet.postfiat.org
import json
import sys
import time
import urllib.request

sys.path.insert(0, sys.argv[1])
import lib_txapi as L

D = sys.argv[2]
PUB = sys.argv[3]
# the server-key set of code 3ccc897 (run live-1), i.e. without "warning"
LIVE1_KEYS = L.SERVER_TX_KEYS - {"warning"}


def live1_tx_sha(tx):
    return L.sha({k: v for k, v in tx.items() if k not in LIVE1_KEYS})


own = {}
for line in open(f"{D}/lookups.jsonl"):
    r = json.loads(line)
    if r["server"] == "own":
        own[r["hash"]] = r
tru = {}
for line in open(f"{D}/truth.jsonl"):
    for t in json.loads(line)["txs"]:
        tru[t["hash"]] = t
bad = [h for h, r in own.items() if r["tx_sha"] != tru[h]["tx_sha"] or r["meta_sha"] != tru[h]["meta_sha"]]
print(
    f"# {time.strftime('%FT%TZ', time.gmtime())} own lookups {len(own)},"
    f" differing from truth {len(bad)} (tx_sha or meta_sha)"
)
ok = 0
for h in sorted(bad):
    time.sleep(1.1)
    req = urllib.request.Request(
        PUB,
        json.dumps({"method": "tx", "params": [{"transaction": h, "binary": False}]}).encode(),
        {"Content-Type": "application/json"},
    )
    res = json.load(urllib.request.urlopen(req, timeout=30))["result"]
    base = live1_tx_sha(res)
    withw = live1_tx_sha(dict(res, warning="load"))
    m = (base == tru[h]["tx_sha"], withw == own[h]["tx_sha"], own[h]["meta_sha"] == tru[h]["meta_sha"])
    ok += all(m)
    print(
        h,
        "public==truth" if m[0] else "public!=truth",
        "public+warning:load==own" if m[1] else "NOMATCH",
        "meta equal" if m[2] else "META DIFF",
    )
print(f"explained {ok}/{len(bad)}")
