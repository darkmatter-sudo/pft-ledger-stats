"""Pure analysis functions for vhsaudit (Python 3 stdlib only, no network, no wall clock).

Model of the VHS hourly bucket (postfiatorg/validator-history-service, src/connection-manager/
agreement.ts + chains.ts; see README "How VHS computes agreement_1h"): at each calculation time C
(every AGREEMENT_S), VHS takes every ledger hash that has validations from more than one signing key
and was first seen at least FIRST_SEEN_AGE_S before C but after the previous calculation's cut-off,
keeps one hash per ledger index (the first seen), and scores each validator as
missed = |bucket| - |bucket hashes the validator's signing key had validated by C|.
"""

import bisect
import gzip
import hashlib
import json
import math

AGREEMENT_S = 3600.0
FIRST_SEEN_AGE_S = 10.0
B58_ALPHABET = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"
NODE_PUBLIC_PREFIX = 0x1C


# ---------------------------------------------------------------- keys


def b58encode(data):
    n = int.from_bytes(data, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58_ALPHABET[r] + out
    pad = len(data) - len(data.lstrip(b"\x00"))
    return B58_ALPHABET[0] * pad + out


def node_public_b58(key_hex):
    """hex 33-byte public key -> nH... (NodePublic) string."""
    raw = bytes([NODE_PUBLIC_PREFIX]) + bytes.fromhex(key_hex)
    check = hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]
    return b58encode(raw + check)


def vl_master_keys(vl_doc):
    """Master keys (nH...) listed in a published VL document (v1 `blob` or v2 `blobs_v2`), plus its
    sequence and expiration. Only the first v2 blob is used (the current one)."""
    import base64

    blob = vl_doc.get("blob") or vl_doc["blobs_v2"][0]["blob"]
    body = json.loads(base64.b64decode(blob))
    keys = {node_public_b58(v["validation_public_key"]) for v in body["validators"]}
    return keys, body.get("sequence"), body.get("expiration")


# ---------------------------------------------------------------- record loading


def open_text(path):
    return gzip.open(path, "rt") if path.endswith(".gz") else open(path)


def load(path):
    """Parse a record into plain structures. Key ids restart in every session, so `v` lines are
    mapped through the key table of the session they appear in (lines are in file order)."""
    rec = {
        "sessions": [],
        "conns": [],
        "discs": [],
        "gaps": [],
        "ledgers": {},  # li -> (lh, t)
        "ledger_order": [],  # li in arrival order
        "vals": {},  # sk -> {h16: (li, t)} first receipt per hash
        "keymap": {},  # sk -> set of master keys seen in validations
        "mans": [],
        "mfs": [],
        "sis": [],
        "vhs": [],
        "vl": [],
        "skips": [],
        "stops": [],
        "last_t": None,
        "lines": 0,
    }
    keys = {}
    with open_text(path) as fh:
        for line in fh:
            o = json.loads(line)
            rec["lines"] += 1
            ev = o["ev"]
            t = o.get("t")
            if ev == "v":
                sk = keys[o["k"]]
                d = rec["vals"].setdefault(sk, {})
                if o["h"] not in d:
                    d[o["h"]] = (o["li"], o["t"])
            elif ev == "ledger":
                if o["li"] not in rec["ledgers"]:
                    rec["ledgers"][o["li"]] = (o["lh"], o["t"])
                    rec["ledger_order"].append(o["li"])
            elif ev == "key":
                keys[o["id"]] = o["sk"]
                rec["keymap"].setdefault(o["sk"], set())
                if o.get("mk"):
                    rec["keymap"][o["sk"]].add(o["mk"])
            elif ev == "session":
                keys = {}
                if rec["last_t"] is not None:
                    o = dict(o, prev_last_t=rec["last_t"])
                rec["sessions"].append(o)
                t = o["start"]
            elif ev == "conn":
                rec["conns"].append(o)
            elif ev == "disc":
                rec["discs"].append(o)
            elif ev == "gap":
                rec["gaps"].append(o)
            elif ev == "man":
                rec["mans"].append(o)
            elif ev == "mf":
                rec["mfs"].append(o)
            elif ev == "si":
                rec["sis"].append(o)
            elif ev == "vhs":
                rec["vhs"].append(o)
            elif ev == "vl":
                rec["vl"].append(o)
            elif ev == "vhs_skip":
                rec["skips"].append(o)
            elif ev == "stop":
                rec["stops"].append(o)
            if t is not None:
                rec["last_t"] = t if rec["last_t"] is None else max(rec["last_t"], t)
    return rec


# ---------------------------------------------------------------- coverage


def coverage(rec):
    """Ledger-index coverage: every index between the first and the last streamed ledger must be
    either streamed or inside a logged gap. Returns a dict with the unlogged indices."""
    lis = sorted(rec["ledgers"])
    if not lis:
        return {"first": None, "last": None, "streamed": 0, "logged": 0, "unlogged": [], "gaps": 0}
    logged = set()
    for g in rec["gaps"]:
        logged.update(range(g["from"], g["to"] + 1))
    have = set(lis)
    missing = [i for i in range(lis[0], lis[-1] + 1) if i not in have]
    unlogged = [i for i in missing if i not in logged]
    return {
        "first": lis[0],
        "last": lis[-1],
        "streamed": len(lis),
        "logged": len([i for i in missing if i in logged]),
        "unlogged": unlogged,
        "gaps": len(rec["gaps"]),
    }


def blind_intervals(rec):
    """Time intervals in which the recorder could have missed stream messages: before the first
    connection, every disconnect -> next connect, every collector restart, every stream_skip
    (time of the last ledger before it -> the gap line), and after the last message."""
    out = []
    conns = sorted(rec["conns"], key=lambda c: c["t"])
    for d in rec["discs"]:
        nxt = [c["t"] for c in conns if c["t"] > d["t"]]
        out.append((d["t"], nxt[0] if nxt else math.inf, "disconnect"))
    for s in rec["sessions"][1:]:
        nxt = [c["t"] for c in conns if c["t"] >= s["start"]]
        out.append((s.get("prev_last_t", s["start"]), nxt[0] if nxt else math.inf, "restart"))
    for g in rec["gaps"]:
        if g["reason"] == "stream_skip":
            before = rec["ledgers"].get(g["from"] - 1)
            out.append((before[1] if before else g["t"], g["t"], "stream_skip"))
    return sorted(out)


def observed_span(rec):
    """(first connection time, last message time)."""
    first = min(c["t"] for c in rec["conns"]) if rec["conns"] else None
    return first, rec["last_t"]


def overlaps_blind(lo, hi, blinds):
    return [b for b in blinds if b[0] < hi and b[1] > lo]


# ---------------------------------------------------------------- VHS-style chain


def build_chain(rec):
    """The VHS bucket candidates: one hash per ledger index, the first seen among hashes validated
    by more than one signing key. Returns (sorted first-seen times, [(first_seen, li, h16)],
    {h16: {sk: receive time}}, fork count = indices where the pick differs from the validated hash)."""
    by_hash = {}
    for sk, d in rec["vals"].items():
        for h, (li, t) in d.items():
            e = by_hash.setdefault(h, {"li": li, "first": t, "keys": {}})
            e["first"] = min(e["first"], t)
            e["keys"][sk] = t
    picks = {}
    for h, e in by_hash.items():
        if len(e["keys"]) < 2:
            continue
        cur = picks.get(e["li"])
        if cur is None or (e["first"], h) < (by_hash[cur]["first"], cur):
            picks[e["li"]] = h
    rows = sorted((by_hash[h]["first"], li, h) for li, h in picks.items())
    forks = 0
    for li, h in picks.items():
        lv = rec["ledgers"].get(li)
        if lv is not None and lv[0][:16] != h:
            forks += 1
    who = {h: by_hash[h]["keys"] for _, _, h in rows}
    return [r[0] for r in rows], rows, who, forks


def bucket(chain, c):
    """Index range [i, j) of chain rows whose first-seen time is in (c - AGREEMENT_S - age, c - age]."""
    times = chain[0]
    lo = c - AGREEMENT_S - FIRST_SEEN_AGE_S
    hi = c - FIRST_SEEN_AGE_S
    return bisect.bisect_right(times, lo), bisect.bisect_right(times, hi)


def missed_for(chain, c, sk):
    """(total, missed, missed ledger indices) for signing key sk in the bucket computed at time c:
    a bucket hash counts as validated when sk's validation of it was received by c."""
    _, rows, who, _ = chain
    i, j = bucket(chain, c)
    miss = [rows[k][1] for k in range(i, j) if who[rows[k][2]].get(sk, math.inf) > c]
    return j - i, len(miss), miss


def breakpoints(chain, lo, hi):
    """All times in [lo, hi] at which the bucket content can change, plus lo and hi."""
    times = chain[0]
    pts = {lo, hi}
    for shift in (FIRST_SEEN_AGE_S, AGREEMENT_S + FIRST_SEEN_AGE_S):
        a = bisect.bisect_left(times, lo - shift)
        b = bisect.bisect_right(times, hi - shift)
        for t in times[a:b]:
            pts.add(t + shift)
    return sorted(pts)


def feasible_times(chain, lo, hi, total):
    """Representative calculation times c in [lo, hi] (midpoints of the constant pieces) whose bucket
    has exactly `total` ledgers. The bucket size alone selects them; no per-validator value is used."""
    pts = breakpoints(chain, lo, hi)
    out = []
    for a, b in zip(pts, pts[1:], strict=False):
        if b <= a:
            continue
        c = (a + b) / 2
        i, j = bucket(chain, c)
        if j - i == total:
            out.append(c)
    return out


# ---------------------------------------------------------------- VHS calculation times


def signature(validators):
    return tuple(
        sorted(
            (v.get("master_key") or v["signing_key"], v["agreement_1h"]["missed"], v["agreement_1h"]["total"])
            for v in validators
        )
    )


def calc_ranges(polls):
    """Calculation-time range of the bucket each poll reports. `polls` = [(n, t0, t1, validators or
    None)] in order. A bucket first seen at poll k after a different answer at poll k-1 was computed
    in (t0[k-1], t1[k]]. Calculations run every AGREEMENT_S, so all observed changes must share one
    phase; when they do, every range is narrowed to that phase. The bucket already present at the
    first valid poll is the one computed AGREEMENT_S before the first change. A poll answered more
    than AGREEMENT_S after its bucket's range with an unchanged answer is moved on by whole periods
    (the later calculation gave identical values). Returns ({n: (lo, hi)}, phase_consistent)."""
    ok = [p for p in polls if p[3] is not None]
    groups = []  # [first index in ok, lo, hi]
    for idx, p in enumerate(ok):
        if idx == 0 or signature(p[3]) != signature(ok[idx - 1][3]):
            lo, hi = (ok[idx - 1][1], p[2]) if idx else (None, None)
            groups.append([idx, lo, hi])
    changes = [(g[1], g[2]) for g in groups if g[1] is not None]
    consistent, phase = True, None
    if changes:
        ref = changes[0][0]
        plo, phi = -math.inf, math.inf
        for lo, hi in changes:
            k = round((lo - ref) / AGREEMENT_S)
            plo, phi = max(plo, lo - k * AGREEMENT_S), min(phi, hi - k * AGREEMENT_S)
        consistent = plo <= phi
        phase = (plo, phi) if consistent else None
    for g in groups:
        if g[1] is not None and phase is not None:
            k = round((g[1] - phase[0]) / AGREEMENT_S)
            g[1], g[2] = max(g[1], phase[0] + k * AGREEMENT_S), min(g[2], phase[1] + k * AGREEMENT_S)
    if groups and groups[0][1] is None:
        if len(groups) > 1:
            groups[0][1], groups[0][2] = groups[1][1] - AGREEMENT_S, groups[1][2] - AGREEMENT_S
        else:
            groups[0][1], groups[0][2] = ok[0][2] - AGREEMENT_S, ok[0][2]
    out = {}
    for gi, (start, lo, hi) in enumerate(groups):
        end = groups[gi + 1][0] if gi + 1 < len(groups) else len(ok)
        for idx in range(start, end):
            n, t0 = ok[idx][0], ok[idx][1]
            k = max(0, math.ceil((t0 - hi) / AGREEMENT_S) - 1)
            out[n] = (lo + k * AGREEMENT_S, hi + k * AGREEMENT_S)
    return out, consistent


# ---------------------------------------------------------------- classification


def classify(vhs_missed, vhs_total, best, lo_m, hi_m):
    """match / within-tolerance / mismatch for one (poll, validator).
    best = (total, missed) at the chosen calculation time; [lo_m, hi_m] = missed over the tolerance
    family (every feasible time widened by the allowance)."""
    if best[0] == vhs_total and best[1] == vhs_missed:
        return "match"
    if lo_m <= vhs_missed <= hi_m:
        return "within-tolerance"
    return "mismatch"


def nearest_rank(values, p):
    if not values:
        return None
    s = sorted(values)
    k = max(1, math.ceil(p * len(s) / 100))
    return s[k - 1]


def seeded_sample(items, k, seed_text):
    """k items chosen deterministically from a SHA-256 seed (no random module state)."""
    scored = sorted(items, key=lambda it: hashlib.sha256((seed_text + json.dumps(it)).encode()).hexdigest())
    return sorted(scored[:k])
