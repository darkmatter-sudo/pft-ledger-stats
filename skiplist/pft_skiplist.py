#!/usr/bin/env python3
"""LedgerHashes skip-list verifier (read-only: server_info, ledger_entry, ledger).

Every validated ledger's state holds LedgerHashes objects (rippled/postfiatd Ledger::updateSkipList):

  recent list  keylet SHA-512Half(0x0073)                      = B4979A36...2AB0D66B
               in ledger N: LastLedgerSequence = N-1, Hashes = the hashes of ledgers
               N-len .. N-1 (oldest first), len = min(256, N-1)
  long page B  keylet SHA-512Half(0x0073 || u32 B), B = seq >> 16
               one entry per flag ledger F (F % 256 == 0, F > 0) with F >> 16 == B, appended when
               ledger F+1 is built; LastLedgerSequence = the newest such F

This tool reads those objects from two sources (your own node and the public RPC), maps each entry
to the ledger sequence it must belong to, and compares it with the ledger hash RECOMPUTED from that
ledger's header fields (hashverify/lib_hashverify.py; no reported hash is trusted). Findings:

  KEYLET          the answer's object index != the derived keylet, wrong LedgerEntryType, or the
                  answer is for another ledger
  SEQ_RULE        LastLedgerSequence / entry count break the rules above (or a long page is missing)
  HASH_MISMATCH   an entry != the recomputed header hash of its ledger on that source, or that
                  header's reported ledger_hash != its recomputed hash
  DISAGREE        the same object differs between the two sources (per differing entry)
  OUT_OF_HISTORY  (not a finding) the entry's ledger is older than the source's complete_ledgers;
                  bounded: every such ledger must lie strictly below the source's history floor

Subcommands (all share --data DIR, which holds record.jsonl = the resumable cache of every answer):
  recent   50 seeded ledgers from the two sources' history overlap plus the pinned newest
           validated ledger T: recent list at each, from both sources -> DIR/recent.json
  long     every long page 0 .. (T-1)>>16 at T from both sources, every entry inside a source's
           history checked against that source's header -> DIR/long.json
  report   REPORT.md from DIR/recent.json + DIR/long.json (no RPC)

--offline REC   answer every request from a record (record.jsonl or .gz); no network at all
--tamper SPEC   (with --offline) negative control on the loaded record before checking:
                hash:SRC:OBJ  flip the last entry          seq:SRC:OBJ    LastLedgerSequence + 1
                index:SRC:OBJ flip the object index        disagree:SRC:OBJ flip the first entry
                header:SRC:SEQ close_time + 1 in that header
                OBJ = recent:N or page:B; SRC = local or public
Rate limit: one request start per --gap seconds across BOTH sources together (default 0.5 = at
most 2 requests/s). Exit 0 = no finding, 1 = any finding, 2 = RPC/usage error.
"""

import argparse
import gzip
import json
import os
import random
import struct
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I does not add the script directory (report_skiplist import)
sys.path.insert(0, os.path.join(HERE, "..", "hashverify"))
from lib_hashverify import ledger_hash, parse_ranges, sha512half  # noqa: E402

NS_SKIP = struct.pack(">H", ord("s"))  # LedgerNameSpace::SKIP_LIST
RECENT_MAX = 256
FLAG = 256
PAGE_SHIFT = 16
METHODS = frozenset({"server_info", "ledger_entry", "ledger"})
RETRY = {"slowDown", "tooBusy", "noNetwork", "noCurrent", "noClosed", "lgrNotFound", "internal"}
SOURCES = ("local", "public")
HEADER_FIELDS = (
    "ledger_index",
    "ledger_hash",
    "parent_hash",
    "transaction_hash",
    "account_hash",
    "total_coins",
    "parent_close_time",
    "close_time",
    "close_time_resolution",
    "close_flags",
)
KINDS = ("OK", "HASH_MISMATCH", "SEQ_RULE", "DISAGREE", "KEYLET", "OUT_OF_HISTORY")
MARGIN = 10  # ledgers above a source's history floor treated as out of history (pruning race)


def out(msg):
    print(msg, flush=True)


class RpcError(Exception):
    pass


def recent_keylet():
    return sha512half(NS_SKIP).hex().upper()


def page_keylet(seq):
    """Long page holding flag ledger `seq` (page number = seq >> 16)."""
    return sha512half(NS_SKIP, struct.pack(">I", seq >> PAGE_SHIFT)).hex().upper()


def page_first(page):
    """Oldest flag ledger a page can hold (ledger 0 does not exist)."""
    return max(page << PAGE_SHIFT, FLAG)


def page_last_expected(page, at):
    """Newest flag ledger of `page` whose hash is in ledger `at`'s state (None = page empty)."""
    newest = min((at - 1), (page << PAGE_SHIFT) + (1 << PAGE_SHIFT) - 1)
    newest -= newest % FLAG
    return newest if newest >= page_first(page) else None


def entry_seqs(kind, last, n):
    step = 1 if kind == "recent" else FLAG
    return [last - step * (n - 1 - i) for i in range(n)]


class Limiter:
    """At most one request start per `gap` seconds, shared by every source."""

    def __init__(self, gap, clock=time.monotonic, sleep=time.sleep):
        self.gap, self.clock, self.sleep, self.next = gap, clock, sleep, None

    def wait(self):
        now = self.clock()
        if self.next is not None and now < self.next:
            self.sleep(self.next - now)
            now = self.next
        self.next = now + self.gap


class Record:
    """Resumable cache of every answer, one JSON line per request ({"k": key, "r": result})."""

    def __init__(self, path=None, offline=None):
        self.data, self.fh, self.offline = {}, None, offline is not None
        src = offline or path
        if src and os.path.exists(src):
            op = gzip.open if src.endswith(".gz") else open
            with op(src, "rt") as fh:
                for line in fh:
                    d = json.loads(line)
                    self.data[d["k"]] = d["r"]
        if path and not self.offline:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            self.fh = open(path, "a")

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = value
        if self.fh:
            self.fh.write(json.dumps({"k": key, "r": value}, sort_keys=True) + "\n")
            self.fh.flush()


class Source:
    def __init__(self, name, url, record, limiter, retries=6, backoff=2.0, post=None, sleep=time.sleep):
        self.name, self.url, self.rec, self.lim = name, url, record, limiter
        self.retries, self.backoff, self.sleep = retries, backoff, sleep
        self.post = post or self._post
        self.calls = self.cached = 0

    def _post(self, body):
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    def raw(self, method, params, retry=RETRY):
        if method not in METHODS:
            raise ValueError(f"refusing non read-only method {method}")
        body = json.dumps({"method": method, "params": [params]}).encode()
        delay = self.backoff
        for attempt in range(1, self.retries + 1):
            self.lim.wait()
            self.calls += 1
            try:
                res = self.post(body)["result"]
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as ex:
                err = f"{type(ex).__name__}: {ex}"
            else:
                if res.get("status") == "success" or "error" not in res:
                    return res
                err = res.get("error")
                if err not in retry:
                    return {"error": err}
            if attempt == self.retries:
                raise RpcError(f"{self.name} {method}: giving up after {attempt} attempts: {err}")
            out(f"RETRY source={self.name} {method} attempt {attempt}/{self.retries} error={err}")
            self.sleep(delay)
            delay *= 2

    def key(self, method, params):
        return f"{self.name} {method} {json.dumps(params, sort_keys=True)}"

    def cached_call(self, method, params, fetch):
        k = self.key(method, params)
        v = self.rec.get(k)
        if v is not None:
            self.cached += 1
            return v
        if self.rec.offline:
            raise RpcError(f"offline record has no answer for: {k}")
        v = fetch()
        self.rec.put(k, v)
        return v

    def history(self):
        """(floor, validated seq) from server_info; only these two numbers are stored."""
        r = self.raw("server_info", {})
        info = r.get("info", {})
        v = (info.get("validated_ledger") or {}).get("seq")
        spans = parse_ranges(info.get("complete_ledgers", ""))
        if not spans or v is None:
            raise RpcError(f"{self.name} server_info: no complete_ledgers/validated_ledger")
        span = [s for s in spans if s[0] <= v <= s[1]]
        if not span:
            raise RpcError(f"{self.name}: validated ledger {v} outside complete_ledgers")
        return span[0][0], int(v)

    def oldest(self):
        """Oldest ledger the source still has (start of its lowest complete_ledgers span).

        Only a ledger below this counts as pruned; a ledger in a momentary hole of
        complete_ledgers (seen live: one lgrNotFound right after an online_delete rotation)
        is retried instead."""
        r = self.raw("server_info", {})
        spans = parse_ranges(r.get("info", {}).get("complete_ledgers", ""))
        if not spans:
            raise RpcError(f"{self.name} server_info: no complete_ledgers")
        return min(lo for lo, _ in spans)

    def object(self, index, at):
        def fetch():
            params = {"index": index, "ledger_index": at}
            r = self.raw("ledger_entry", params, retry=RETRY - {"lgrNotFound"})
            if r.get("error") == "lgrNotFound":
                floor = self.oldest()
                if at < floor:
                    return {"pruned": True, "floor": floor}
                r = self.raw("ledger_entry", params)
            if "error" in r:
                return {"error": r["error"]}
            return {"ledger_index": r.get("ledger_index"), "index": r.get("index"), "node": r.get("node")}

        return self.cached_call("ledger_entry", {"index": index, "ledger_index": at}, fetch)

    def header(self, seq):
        def fetch():
            params = {"ledger_index": seq, "transactions": False}
            r = self.raw("ledger", params, retry=RETRY - {"lgrNotFound"})
            if r.get("error") == "lgrNotFound":
                floor = self.oldest()
                if seq < floor:
                    return {"pruned": True, "floor": floor}
                r = self.raw("ledger", params)
            if "error" in r:
                raise RpcError(f"{self.name} ledger {seq}: {r['error']}")
            led = r["ledger"]
            return {f: led[f] for f in HEADER_FIELDS} | {"closed": led.get("closed", False)}

        return self.cached_call("ledger", {"ledger_index": seq, "transactions": False}, fetch)


def pin(rec, sources, seed, samples):
    """Pinned run parameters, created once and stored in the record (resume/offline reuse it)."""
    meta = rec.get("meta")
    if meta is not None:
        return meta
    if rec.offline:
        raise RpcError("offline record has no meta")
    hist = {s.name: s.history() for s in sources}
    at = min(v for _, v in hist.values())
    floors = {n: f for n, (f, _) in hist.items()}
    lo = max(floors.values()) + MARGIN
    picks = sorted(random.Random(seed).sample(range(lo + 1, at), samples))
    meta = {"at": at, "seed": seed, "floors": floors, "overlap": [lo, at], "samples": picks + [at]}
    rec.put("meta", meta)
    return meta


def check_object(kind, ident, at, ans, index, floor, get_header):
    """Findings + per-entry rows for one object answer from one source.

    get_header(seq) -> header dict or {"pruned": True}. floor = history floor (+margin)."""
    f, rows = [], []
    if "error" in ans:
        f.append(("SEQ_RULE", f"{kind}:{ident}", f"ledger_entry error {ans['error']}"))
        return f, rows
    node = ans.get("node") or {}
    if str(ans.get("index", "")).upper() != index:
        f.append(("KEYLET", f"{kind}:{ident}", f"index {ans.get('index')} != derived {index}"))
    if node.get("LedgerEntryType") != "LedgerHashes":
        f.append(("KEYLET", f"{kind}:{ident}", f"LedgerEntryType {node.get('LedgerEntryType')}"))
    if int(ans.get("ledger_index") or -1) != at:
        f.append(("KEYLET", f"{kind}:{ident}", f"answer ledger {ans.get('ledger_index')} != {at}"))
    hashes = [h.upper() for h in node.get("Hashes", [])]
    last = int(node.get("LastLedgerSequence", -1))
    if kind == "recent":
        want_last, want_n = at - 1, min(RECENT_MAX, at - 1)
    else:
        want_last = page_last_expected(ident, at)
        want_n = 0 if want_last is None else (want_last - page_first(ident)) // FLAG + 1
    if last != want_last or len(hashes) != want_n:
        why = f"last={last} n={len(hashes)} want last={want_last} n={want_n}"
        f.append(("SEQ_RULE", f"{kind}:{ident}", why))
    if kind == "page" and (last % FLAG or last >> PAGE_SHIFT != ident):
        f.append(("SEQ_RULE", f"{kind}:{ident}", f"last={last} not a flag ledger of page {ident}"))
    seqs = entry_seqs(kind, last, len(hashes))
    future = sum(1 for seq in seqs if seq >= at)
    if future:
        f.append(("SEQ_RULE", f"{kind}:{ident}", f"{future} entries map to ledgers >= {at}"))
    for seq, h in zip(seqs, hashes, strict=True):
        if seq >= at:
            continue
        if seq < floor:
            rows.append((seq, "OUT_OF_HISTORY"))
            continue
        hdr = get_header(seq)
        if hdr.get("pruned"):
            rows.append((seq, "OUT_OF_HISTORY"))
            continue
        comp = ledger_hash(hdr)
        if comp != hdr["ledger_hash"].upper():
            f.append(("HASH_MISMATCH", seq, f"header reported {hdr['ledger_hash']} computed {comp}"))
            rows.append((seq, "HASH_MISMATCH"))
        elif comp != h:
            f.append(("HASH_MISMATCH", seq, f"{kind}:{ident} entry {h} computed {comp}"))
            rows.append((seq, "HASH_MISMATCH"))
        else:
            rows.append((seq, "OK"))
    return f, rows


def compare(kind, ident, answers):
    """DISAGREE findings between the two sources' answers for one object."""
    a, b = (answers[s].get("node") or {} for s in SOURCES)
    f = []
    if a.get("LastLedgerSequence") != b.get("LastLedgerSequence") or len(a.get("Hashes", [])) != len(
        b.get("Hashes", [])
    ):
        f.append(("DISAGREE", f"{kind}:{ident}", "LastLedgerSequence/count differ"))
        return f
    for i, (x, y) in enumerate(zip(a.get("Hashes", []), b.get("Hashes", []), strict=True)):
        if x.upper() != y.upper():
            f.append(("DISAGREE", f"{kind}:{ident}", f"entry {i} local {x} public {y}"))
    return f


def run(mode, meta, sources):
    """Check every object of `mode` (recent|long) on both sources. Returns the result dict."""
    at = meta["at"]
    if mode == "recent":
        objs = [("recent", n, n, recent_keylet()) for n in meta["samples"]]
    else:
        objs = [("page", p, at, page_keylet(p << PAGE_SHIFT)) for p in range(((at - 1) >> PAGE_SHIFT) + 1)]
    findings = []
    counts = {s.name: dict.fromkeys(KINDS, 0) for s in sources}
    ooh_max = {s.name: None for s in sources}
    floor_seen = {s.name: meta["floors"][s.name] for s in sources}
    checked = {s.name: [] for s in sources}
    stat = {s.name: {"present": 0, "entries": 0, "pruned_objects": 0, "pruned_headers": 0} for s in sources}
    answers = {}
    # one source at a time, own node first: its short history (online_delete) is pruned in jumps
    for s in sources:
        floor = meta["floors"][s.name] + MARGIN

        def header(seq, s=s):
            h = s.header(seq)
            if h.get("pruned"):
                stat[s.name]["pruned_headers"] += 1
                floor_seen[s.name] = max(floor_seen[s.name], h["floor"])
            return h

        for i, (kind, ident, at_ledger, index) in enumerate(objs, 1):
            ans = answers[(s.name, kind, ident)] = s.object(index, at_ledger)
            if ans.get("pruned"):
                stat[s.name]["pruned_objects"] += 1
                floor_seen[s.name] = max(floor_seen[s.name], ans["floor"])
                out(f"PRUNED source={s.name} {kind}:{ident} (floor now {ans['floor']})")
                continue
            f, rows = check_object(kind, ident, at_ledger, ans, index, floor, header)
            if "error" not in ans:
                stat[s.name]["present"] += 1
                stat[s.name]["entries"] += len((ans.get("node") or {}).get("Hashes", []))
            findings += [(s.name, *x) for x in f]
            for seq, k in rows:
                counts[s.name][k] += 1
                if k == "OUT_OF_HISTORY":
                    ooh_max[s.name] = seq if ooh_max[s.name] is None else max(ooh_max[s.name], seq)
                else:
                    checked[s.name].append(seq)
            for k in ("SEQ_RULE", "KEYLET"):
                counts[s.name][k] += sum(1 for x in f if x[0] == k)
            if i % 10 == 0 or i == len(objs):
                out(f"PROGRESS {mode} source={s.name} {i}/{len(objs)} objects, {s.calls} RPC requests")
    compared = 0
    for kind, ident, _, _ in objs:
        pair = {s.name: answers[(s.name, kind, ident)] for s in sources}
        if any("error" in a or a.get("pruned") for a in pair.values()):
            continue
        compared += 1
        d = compare(kind, ident, pair)
        findings += [("both", *x) for x in d]
        for s in sources:
            counts[s.name]["DISAGREE"] += len(d)
    res = {
        "mode": mode,
        "meta": meta,
        "at": at,
        "objects": len(objs),
        "compared": compared,
        "counts": counts,
        "findings": findings,
        "sources": {},
    }
    for s in sources:
        floor = floor_seen[s.name] + MARGIN
        c = checked[s.name]
        res["sources"][s.name] = {
            "floor": meta["floors"][s.name],
            "checked_min": min(c) if c else None,
            "checked_max": max(c) if c else None,
            "headers_checked": len(set(c)),
            "ooh_max": ooh_max[s.name],
            "ooh_bounded": ooh_max[s.name] is None or ooh_max[s.name] < floor,
            "floor_seen": floor_seen[s.name],
            "objects_present": stat[s.name]["present"],
            "entries": stat[s.name]["entries"],
            "pruned_objects": stat[s.name]["pruned_objects"],
            "pruned_headers": stat[s.name]["pruned_headers"],
        }
        if not res["sources"][s.name]["ooh_bounded"]:
            findings.append((s.name, "SEQ_RULE", "OUT_OF_HISTORY", f"max {ooh_max[s.name]} >= floor {floor}"))
    return res


def flip(h):
    return h[:-1] + ("0" if h[-1] != "0" else "1")


def tamper(rec, meta, spec):
    """Apply one --tamper spec to the loaded record in memory. Returns a description."""
    parts = spec.split(":")
    what, src = parts[0], parts[1]
    probe = Source(src, None, rec, None)
    if what == "header":
        seq = int(parts[2])
        k = probe.key("ledger", {"ledger_index": seq, "transactions": False})
        rec.data[k] = dict(rec.data[k], close_time=int(rec.data[k]["close_time"]) + 1)
        return f"{src} header {seq} close_time+1"
    kind, ident = parts[2], int(parts[3])
    if kind == "recent":
        index, at = recent_keylet(), ident
    else:
        index, at = page_keylet(ident << PAGE_SHIFT), meta["at"]
    k = probe.key("ledger_entry", {"index": index, "ledger_index": at})
    ans = json.loads(json.dumps(rec.data[k]))
    node = ans["node"]
    if what == "hash":
        node["Hashes"][-1] = flip(node["Hashes"][-1])
    elif what == "disagree":
        node["Hashes"][0] = flip(node["Hashes"][0])
    elif what == "seq":
        node["LastLedgerSequence"] += 1
    elif what == "index":
        ans["index"] = flip(ans["index"])
    else:
        raise ValueError(f"--tamper: unknown kind {what}")
    rec.data[k] = ans
    return f"{src} {kind}:{ident} {what}"


def dump(path, obj):
    with open(path, "w") as fh:
        json.dump(obj, fh, indent=1, sort_keys=True)
        fh.write("\n")


def cmd_check(a):
    rec = Record(None if a.offline else os.path.join(a.data, "record.jsonl"), offline=a.offline)
    lim = Limiter(a.gap)
    sources = [Source("local", a.local, rec, lim), Source("public", a.public, rec, lim)]
    meta = pin(rec, sources, a.seed, a.samples)
    out(
        f"PIN at={meta['at']} seed={meta['seed']} overlap={meta['overlap'][0]}-{meta['overlap'][1]} "
        f"floors local={meta['floors']['local']} public={meta['floors']['public']} "
        f"samples={len(meta['samples'])}"
    )
    if a.tamper:
        if not a.offline:
            raise SystemExit("--tamper needs --offline")
        out(f"TAMPER {tamper(rec, meta, a.tamper)}")
    res = run(a.cmd, meta, sources)
    for f in res["findings"]:
        out("FINDING " + " ".join(str(x) for x in f))
    for s in SOURCES:
        c, info = res["counts"][s], res["sources"][s]
        out(
            f"COUNTS {a.cmd} source={s} "
            + " ".join(f"{k}={c[k]}" for k in KINDS)
            + f" headers={info['headers_checked']} objects={info['objects_present']}/{res['objects']}"
            + f" ooh_max={info['ooh_max']} floor={info['floor']} bounded={info['ooh_bounded']}"
        )
    calls = sum(s.calls for s in sources)
    cached = sum(s.cached for s in sources)
    out(f"RPC requests={calls} cached_answers={cached}{' (offline)' if a.offline else ''}")
    os.makedirs(a.out or a.data, exist_ok=True)
    dump(os.path.join(a.out or a.data, f"{a.cmd}.json"), res)
    bad = len(res["findings"])
    out(f"RESULT: {'PASS' if bad == 0 else 'FAIL'} {a.cmd} findings={bad}")
    return 1 if bad else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("recent", "long"):
        c = sub.add_parser(name)
        c.add_argument("--data", required=True, help="run directory (record.jsonl + results)")
        c.add_argument("--out", default=None, help="results directory (default --data)")
        c.add_argument("--local", default="http://127.0.0.1:5005")
        c.add_argument("--public", default="https://rpc.testnet.postfiat.org")
        c.add_argument("--gap", type=float, default=0.5, help="seconds between request starts (all sources)")
        c.add_argument("--seed", type=int, default=20261129)
        c.add_argument("--samples", type=int, default=50)
        c.add_argument("--offline", default=None, help="answer from this record only (no network)")
        c.add_argument("--tamper", default=None)
    r = sub.add_parser("report")
    r.add_argument("--data", required=True)
    r.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if a.cmd != "report" and a.gap < 0.5:
        raise SystemExit("--gap below 0.5 s would exceed 2 requests/s")
    try:
        if a.cmd == "report":
            from report_skiplist import write_report

            write_report(a.data, a.out)
            out(f"wrote {a.out}")
            return 0
        return cmd_check(a)
    except RpcError as ex:
        out(f"RPC_ERROR {ex}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
