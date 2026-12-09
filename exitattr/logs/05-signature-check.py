# Signature check over data/raw/logs.jsonl using analyze_exitattr's own parsers (run from exitattr/).
import json, sys
sys.path.insert(0, ".")
import analyze_exitattr as A
r = A.analyze("data")
recs = {}
for n, line in enumerate(open("data/raw/logs.jsonl"), 1):
    j = json.loads(line)
    recs[j["id"]] = (n, j)
def sig(f):
    n, rec = recs[f["id"]]
    state = None
    if f.get("t_exit_log") is not None:
        state = next(A.STATE.search(x).group(1) for x in rec["lines"]
                     if A.STATE.search(x) and A.log_ts(x) == f["t_exit_log"])
    ok = state == "syncing" and f["stall_ms"] >= 1000 and f["switched_ledger"]
    return n, state, ok
for kind in ("events", "controls"):
    cov = [f for f in r[kind] if f.get("log") == "ok"]
    hits = 0
    print("== %s: %d windows, %d log-covered (status ok)" % (kind, len(r[kind]), len(cov)))
    for f in cov:
        n, state, ok = sig(f)
        hits += ok
        print("%-26s logs.jsonl:L%-3d STATE->%-8s stall_ms=%-5d switchedLedger=%-5s signature=%s"
              % (f["id"], n, state, f["stall_ms"], f["switched_ledger"], ok))
    print("SIGNATURE %s: %d/%d log-covered (stall>=1000ms: %d, stall>=3000ms: %d, switchedLedger: %d, non-full STATE in window: %d)"
          % (kind, hits, len(cov), sum(f["stall_ms"] >= 1000 for f in cov), sum(f["stall_ms"] >= 3000 for f in cov),
             sum(bool(f["switched_ledger"]) for f in cov), sum(f.get("t_exit_log") is not None for f in cov)))
