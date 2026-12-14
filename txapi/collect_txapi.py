"""Collect the txapi audit data (read-only; signs nothing, changes no node).

  plan  pick the window (>= 2000 consecutive validated ledgers starting just after the own node's current
        validated ledger), cut it into segments, choose the sampled accounts with a published seed and
        write plan.json.
  run   follow the window: scan every validated ledger of it on the own node (ground truth, truth.jsonl),
        and as soon as a segment is complete, page account_tx for every sampled account with limits 1, 7,
        200 forward and backward (pages.jsonl) and look up sampled transactions with `tx` (lookups.jsonl),
        first on the own node (it keeps only ~512-1024 ledgers, online_delete=512, so each segment is read
        while it is still inside its complete_ledgers) and then on the public RPC (rate-limited, hard
        request cap). Every record is fsync'd; a restarted run resumes where it stopped.

Both servers are queried with the same per-segment [ledger_index_min, ledger_index_max], so every
segment is inside both servers' complete_ledgers when it is read (checked and recorded per segment).
"""

import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_txapi as L  # noqa: E402


def log(msg):
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}", flush=True)


def complete_range(rpc):
    info = rpc.call("server_info", {}).get("info", {})
    lo, hi = None, None
    for part in str(info.get("complete_ledgers", "")).split(","):
        if "-" in part:
            a, b = (int(x) for x in part.split("-"))
            if hi is None or b > hi:
                lo, hi = a, b
    return lo, hi, info.get("server_state")


def get_ledger(rpc, li):
    res = rpc.call("ledger", {"ledger_index": li, "transactions": True, "expand": True})
    led = res.get("ledger")
    if not led or not res.get("validated"):
        raise RuntimeError(f"ledger {li}: {res.get('error') or 'not validated'}")
    return led


def cmd_plan(a):
    own = L.Rpc("own", a.own, a.own_rate, a.own_cap, log=log)
    defs = own.call("server_definitions", {})
    acct_fields = sorted(f[0] for f in defs["FIELDS"] if f[1].get("type") == "AccountID")
    lo, hi, state = complete_range(own)
    if state != "full":
        raise SystemExit(f"own node state {state}, want full")
    # sample frame: accounts affected in the own node's retained ledgers before the window
    pre_lo = max(lo + 1, hi - a.prescan + 1)
    active = set()
    for li in range(pre_lo, hi + 1):
        for t in L.truth_ledger(get_ledger(own, li), acct_fields)["txs"]:
            active.update(t["affected"])
    frame_active = sorted(active)
    page = own.call("ledger_data", {"ledger_index": hi, "type": "account", "limit": 256})
    frame_quiet = sorted({o["Account"] for o in page.get("state", [])} - active)
    rng = random.Random(a.seed)
    n_quiet = min(a.quiet, len(frame_quiet))
    n_active = min(a.accounts - n_quiet, len(frame_active))
    pick_active = sorted(rng.sample(frame_active, n_active))
    pick_quiet = sorted(rng.sample(frame_quiet, a.accounts - n_active))
    start = hi + a.lead
    end = start + a.length - 1
    segs = [[s, min(s + a.seg - 1, end)] for s in range(start, end + 1, a.seg)]
    plan = {
        "seed": a.seed,
        "window": [start, end],
        "segments": segs,
        "limits": list(L.LIMITS),
        "lookups_per_segment": a.lookups,
        "accounts": [{"account": x, "stratum": "active-before"} for x in pick_active]
        + [{"account": x, "stratum": "quiet"} for x in pick_quiet],
        "frame": {
            "prescan": [pre_lo, hi],
            "active_before": len(frame_active),
            "quiet_candidates": len(frame_quiet),
            "quiet_source": f"ledger_data type=account limit=256 at {hi}",
        },
        "account_fields": acct_fields,
        "definitions_hash": defs.get("hash"),
        "servers": {
            "own": {"rate": a.own_rate, "cap": a.own_cap},
            "public": {"url": a.public, "rate": a.public_rate, "cap": a.public_cap},
        },
        "rules_sha": L.RULES_SHA,
        "plan_requests": own.counts(),
    }
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, "plan.json")
    if os.path.exists(path):
        raise SystemExit(f"{path} exists")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=1, sort_keys=True)
        f.write("\n")
    log(
        f"PLAN window={start}-{end} segments={len(segs)} accounts={len(plan['accounts'])} "
        f"(active-before {n_active}/{len(frame_active)}, quiet {len(pick_quiet)}) seed={a.seed} "
        f"own_requests={own.n}"
    )


class Runner:
    def __init__(self, a):
        self.dir = a.dir
        with open(os.path.join(a.dir, "plan.json"), encoding="utf-8") as f:
            self.plan = json.load(f)
        p = self.plan
        self.fields = set(p["account_fields"])
        self.rpc = {
            "own": L.Rpc("own", a.own, p["servers"]["own"]["rate"], p["servers"]["own"]["cap"], log=log),
            "public": L.Rpc(
                "public",
                p["servers"]["public"]["url"],
                p["servers"]["public"]["rate"],
                p["servers"]["public"]["cap"],
                log=log,
            ),
        }
        self.req_path = os.path.join(a.dir, "requests.json")
        prev = json.load(open(self.req_path, encoding="utf-8")) if os.path.exists(self.req_path) else {}
        self.prev = prev  # counts of earlier (resumed) invocations
        for name, r in self.rpc.items():
            r.n = prev.get(name, {}).get("requests", 0)  # the cap covers every invocation of the run
        self.truth_path = os.path.join(a.dir, "truth.jsonl")
        self.truth = L.load_truth(self.truth_path)
        self.tw = L.Jsonl(self.truth_path)
        self.pw = L.Jsonl(os.path.join(a.dir, "pages.jsonl"))
        self.lw = L.Jsonl(os.path.join(a.dir, "lookups.jsonl"))
        self.sw = L.Jsonl(os.path.join(a.dir, "segments.jsonl"))
        self.done = set()
        self.attempts = {}
        for r in L.read_jsonl(self.pw.path):
            k = (r["server"], r["seg"], r["account"], r["limit"], r["fwd"])
            if r["kind"] == "start":
                self.attempts[k] = r["attempt"]
            elif r["kind"] == "done":
                self.done.add(k)
        self.looked = {(r["server"], r["hash"]) for r in L.read_jsonl(self.lw.path)}
        self.segs_ok = {(r["server"], r["seg"]) for r in L.read_jsonl(self.sw.path)}
        self.tip, self.tip_at = 0, 0.0

    def save_counts(self):
        out = {}
        for name, r in self.rpc.items():
            c = r.counts()
            old = self.prev.get(name, {})
            c["by_method"] = merge(old.get("by_method", {}), c["by_method"])
            c["retries"] = merge(old.get("retries", {}), c["retries"])
            c["cap"] = self.plan["servers"][name]["cap"]
            out[name] = c
        tmp = self.req_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.req_path)

    def scan_truth(self):
        """Scan validated ledgers of the window up to the own node's validated tip."""
        start, end = self.plan["window"]
        nxt = max(self.truth) + 1 if self.truth else start
        if nxt > end:
            return False
        if nxt > self.tip:
            if time.monotonic() - self.tip_at < 2:  # at most one server_info per 2 s while waiting
                return False
            self.tip_at = time.monotonic()
            self.tip = complete_range(self.rpc["own"])[1] or 0
            if nxt > self.tip:
                return False
        rec = L.truth_ledger(get_ledger(self.rpc["own"], nxt), self.fields)
        prev = self.truth.get(nxt - 1)
        if prev is not None and rec["parent_hash"] != prev["ledger_hash"]:
            raise RuntimeError(f"ledger {nxt} parent_hash does not chain to {nxt - 1}")
        self.tw.write(rec)
        self.truth[nxt] = rec
        return True

    def seg_ready(self, i):
        return self.plan["segments"][i][1] in self.truth

    def check_segment(self, server, i):
        """Record that segment i is inside the server's complete_ledgers before it is read."""
        if (server, i) in self.segs_ok:
            return
        lo, hi = self.plan["segments"][i]
        clo, chi, state = complete_range(self.rpc[server])
        ok = clo is not None and clo <= lo and hi <= chi
        self.sw.write(
            {"server": server, "seg": i, "range": [lo, hi], "complete": [clo, chi], "state": state, "inside": ok}
        )
        if not ok:
            raise RuntimeError(f"{server} segment {i} [{lo},{hi}] not inside complete_ledgers {clo}-{chi}")
        self.segs_ok.add((server, i))

    def page_run(self, server, i, account, limit, fwd):
        """Generator: one account_tx run, yielding after every request.

        postfiatd does not apply ledger_index_min (AccountTx.cpp:233 passes 1 instead of the range minimum,
        commit 25b5b453 "force all account tx retrieval"), so every run sends the segment bounds and records
        what comes back, and:
          forward   page 0 is the plain request; it starts at the account's oldest retained row. If it holds
                    rows below the segment it is kept as a probe (seq false) and the run restarts with
                    marker = the account's first truth row in the segment (markers must name an existing
                    row, Node.cpp:1137-1146) and follows markers to the end (stop "end");
          backward  pages down from ledger_index_max and stops after the first page that holds a row below
                    the segment (stop "below_min"): a client-side cut, the rest is history before the window.
        """
        key = (server, i, account, limit, fwd)
        lo, hi = self.plan["segments"][i]
        att = self.attempts.get(key, -1) + 1
        self.attempts[key] = att
        base = {"server": server, "seg": i, "account": account, "limit": limit, "fwd": fwd, "attempt": att}
        self.pw.write({**base, "kind": "start"})
        exp_rows = L.expected(self.truth, account, lo, hi, True)
        guard = len(exp_rows) // limit + 5
        marker, n, stop = None, 0, "end"
        while True:
            params = {
                "account": account,
                "ledger_index_min": lo,
                "ledger_index_max": hi,
                "limit": limit,
                "forward": fwd,
            }
            if marker is not None:
                params["marker"] = marker
            res = self.rpc[server].call("account_tx", params)
            rec = {**base, "kind": "page", "page": n, "req_marker": marker, "seq": True}
            if res.get("status") == "error" or "transactions" not in res:
                self.pw.write({**rec, "rows": [], "error": res.get("error", "no transactions")})
                stop = "error"
                break
            rows = [L.row_of(e) for e in res["transactions"]]
            marker = res.get("marker")
            below = any(isinstance(r[1], int) and r[1] < lo for r in rows)
            probe = fwd and n == 0 and below
            self.pw.write(
                {
                    **rec,
                    "seq": not probe,
                    "rows": rows,
                    "marker": marker,
                    "li_min": res.get("ledger_index_min"),
                    "li_max": res.get("ledger_index_max"),
                    "validated": res.get("validated"),
                    "warning": res.get("warning"),
                }
            )
            n += 1
            if probe:
                if not exp_rows:
                    stop = "no_truth_rows"
                    break
                marker = {"ledger": exp_rows[0][0], "seq": exp_rows[0][1]}
                yield
                continue
            if not fwd and below:
                stop = "below_min"
                break
            if marker is None:
                break
            if n >= guard:
                stop = "guard"
                break
            yield
        self.pw.write({**base, "kind": "done", "pages": n, "stop": stop})
        self.done.add(key)
        yield

    def lookup_sample(self, i):
        lo, hi = self.plan["segments"][i]
        hashes = sorted(t["hash"] for li in range(lo, hi + 1) for t in self.truth[li]["txs"])
        rng = random.Random(f"{self.plan['seed']}:lookup:{i}")
        return sorted(rng.sample(hashes, min(self.plan["lookups_per_segment"], len(hashes))))

    def lookup(self, server, i, h):
        res = self.rpc[server].call("tx", {"transaction": h, "binary": False})
        rec = {"server": server, "seg": i, "hash": h}
        if res.get("status") == "error":
            rec["error"] = res.get("error")
        else:
            meta = res.get("meta") or {}
            rec.update(
                {
                    "ledger_index": res.get("ledger_index"),
                    "ti": meta.get("TransactionIndex"),
                    "tx_sha": L.tx_sha(res),
                    "meta_sha": L.meta_sha(meta),
                    "validated": res.get("validated"),
                    "ctid": res.get("ctid"),
                    "warning": res.get("warning"),
                }
            )
        self.lw.write(rec)
        self.looked.add((server, h))

    def units(self, server, i):
        for acc in self.plan["accounts"]:
            for limit in self.plan["limits"]:
                for fwd in (True, False):
                    key = (server, i, acc["account"], limit, fwd)
                    if key not in self.done:
                        yield ("page", key)
        for h in self.lookup_sample(i):
            if (server, h) not in self.looked:
                yield ("lookup", (server, i, h))

    def next_unit(self, server):
        for i in range(len(self.plan["segments"])):
            if not self.seg_ready(i):
                break
            for u in self.units(server, i):
                return u
        return None

    def work(self, server):
        """Generator over the server's ready work; yields after every request, ends when nothing is ready."""
        while True:
            u = self.next_unit(server)
            if u is None:
                return
            kind, key = u
            if (server, key[1]) not in self.segs_ok:
                self.check_segment(server, key[1])
                yield
            if kind == "page":
                yield from self.page_run(*key)
            else:
                self.lookup(*key)
                yield

    def step(self, gens, server):
        g = gens.get(server) or self.work(server)
        try:
            next(g)
        except StopIteration:
            gens[server] = None
            return False
        gens[server] = g
        return True

    def run(self):
        """One request per iteration: truth scan first, then own-node work of finished segments (pruned
        within ~25 min), then public work; a long public paging run is resumed between own requests."""
        last_save, gens = 0.0, {}
        while True:
            progressed = self.scan_truth()
            if not progressed:
                progressed = self.step(gens, "own") or self.step(gens, "public")
            if not progressed and max(self.truth, default=0) >= self.plan["window"][1]:
                break
            if time.monotonic() - last_save > 30:
                self.save_counts()
                last_save = time.monotonic()
                log(
                    f"PROGRESS truth={len(self.truth)} runs_done={len(self.done)} lookups={len(self.looked)} "
                    f"own={self.rpc['own'].n} public={self.rpc['public'].n}"
                )
            if not progressed:
                time.sleep(1)
        self.save_counts()
        log(
            f"RUN_DONE truth={len(self.truth)} runs={len(self.done)} lookups={len(self.looked)} "
            f"own={self.rpc['own'].n}/{self.rpc['own'].cap} public={self.rpc['public'].n}/{self.rpc['public'].cap}"
        )


def merge(a, b):
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + v
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--out", required=True)
    p.add_argument("--seed", required=True)
    p.add_argument("--length", type=int, default=2000)
    p.add_argument("--seg", type=int, default=250)
    p.add_argument("--lead", type=int, default=3, help="window starts this many ledgers after the tip")
    p.add_argument("--accounts", type=int, default=56)
    p.add_argument("--quiet", type=int, default=8, help="accounts drawn from ledger_data with no pre-window tx")
    p.add_argument("--prescan", type=int, default=400)
    p.add_argument("--lookups", type=int, default=30, help="tx lookups per segment")
    p.add_argument("--own", default="http://127.0.0.1:5005")
    p.add_argument("--own-rate", type=float, default=5.0)
    p.add_argument("--own-cap", type=int, default=30000)
    p.add_argument("--public", default="https://rpc.testnet.postfiat.org")
    p.add_argument("--public-rate", type=float, default=1.0)
    p.add_argument("--public-cap", type=int, default=9000)
    r = sub.add_parser("run")
    r.add_argument("dir")
    r.add_argument("--own", default="http://127.0.0.1:5005")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        cmd_plan(a)
    else:
        Runner(a).run()


if __name__ == "__main__":
    main()
