#!/usr/bin/env python3
"""Six-endpoint harness for the monitor clock-skew check (postfiatl1v2 PR #821).

Usage: harness.py <tree> <work dir> run     -> one JSON line per case on stdout
       harness.py <tree> <work dir> wants   -> the written expectation of every case (no run)

<tree> holds scripts/testnet-monitor-snapshot and scripts/testnet-rpc-doctor (base, head, head
merged onto main, or the "legacy" mix: head snapshot + base doctor). Every case runs
`python3 scripts/testnet-monitor-snapshot --endpoint ... --no-build` as a real child process in a
copy of the tree under <work>; the snapshot starts the doctor as a real grandchild:
  live    the tree's REAL testnet-rpc-doctor (target/debug/postfiat-rpc-sdk = stub_sdk.py) reads six
          fake JSON-RPC servers on 127.0.0.1 run by this harness, one after another. Each server
          sleeps PRE ms after reading a request, samples its clock (wall clock + SKEW ms), sleeps
          POST ms and answers. All six share this host's clock, so the true skew of a case is
          max(SKEW) - min(SKEW).
  replay  scripts/testnet-rpc-doctor = replay_doctor.py writes a report with exact field values
          (thresholds, malformed fields, reports without request times).
Per case it records the snapshot's validator_clock_skew_ms and clock alert class, and re-derives
two candidate values from the doctor report the snapshot read:
  observed_spread  max - min of every int-typed metrics observed_unix_ms (the base rule)
  offset_spread    max - min of round(observed - (requested + latency / 2)) over the endpoints whose
                   three fields are int / int / finite int-or-float (the PR's per-request rule)
"""

from __future__ import annotations

import json
import math
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MON = "scripts/testnet-monitor-snapshot"
DOC = "scripts/testnet-rpc-doctor"
RPC_VERSION = "postfiat-local-rpc-v1"
TOL = 150  # ms; allowed distance of a live head value from its expected value (timer/loopback/load noise)
N = 6

# ---------------------------------------------------------------- cases
# wants: class = "none" | "warn" | "critical" (validator_clock_skew_* in the snapshot)
#        rule  = "observed" | "offset" | "none" (which re-derived value equals the reported skew;
#                "none" = reported skew is null)
#        range = [lo, hi] for the reported value at head, or null
# tag: FIXED (base false alarm, head correct), KEPT (real skew still alerted), LIMIT (inherent bound
#      of the midpoint estimate), GAP (head falls back to the read-order rule or keeps a base defect),
#      GUARD (the PR's own fallback/type guard), SAME (no change expected)
CASES: list[dict] = []


def live(cid, eps, wb, wh, rule, rng, tag, note, base_rule="observed"):
    CASES.append(
        {
            "id": cid,
            "kind": "live",
            "eps": eps,
            "want_base": f"{wb}|{base_rule}",
            "want_head": f"{wh}|{rule}",
            "range": rng,
            "tag": tag,
            "note": note,
        }
    )


def replay(cid, eps, wb, wh, rule, value, tag, note, base_rule="observed"):
    CASES.append(
        {
            "id": cid,
            "kind": "replay",
            "eps": eps,
            "want_base": f"{wb}|{base_rule}",
            "want_head": f"{wh}|{rule}",
            "range": None if value is None else [value, value],
            "tag": tag,
            "note": note,
        }
    )


# live endpoint overrides: {index: {"skew", "pre", "post", "mpre", "mpost", "metrics"}}
# defaults: skew 0, every call PRE 30 / POST 30 ms; metrics answer "ok"
# The doctor reads ~15 calls per endpoint, so endpoint i is read ~1.5 s after endpoint i-1 and the
# base read-order spread over six endpoints is ~7 s: every live case is critical at base.
C = "critical"
live("l01-shared-clock", {}, C, "none", "offset", [0, TOL], "FIXED", "six nodes, one clock, read in turn")
live(
    "l02-shared-clock-slow-metrics",
    {3: {"mpre": 1500, "mpost": 1500}},
    C,
    "none",
    "offset",
    [0, TOL],
    "FIXED",
    "validator-3 answers metrics after 3 s, symmetric",
)
live(
    "l03-plus6s-middle",
    {3: {"skew": 6000}},
    C,
    C,
    "offset",
    [6000 - TOL, 6000 + TOL],
    "KEPT",
    "true +6 s skew",
)
live(
    "l04-plus6s-read-first",
    {0: {"skew": 6000}},
    C,
    C,
    "offset",
    [6000 - TOL, 6000 + TOL],
    "KEPT",
    "the PR's case: +6 s on the first endpoint read",
)
live(
    "l05-minus6s-read-last",
    {5: {"skew": -6000}},
    C,
    C,
    "offset",
    [6000 - TOL, 6000 + TOL],
    "KEPT",
    "-6 s on the last",
)
live(
    "l06-plus1500-warn",
    {2: {"skew": 1500}},
    C,
    "warn",
    "offset",
    [1500 - TOL, 1500 + TOL],
    "FIXED",
    "base over-escalates to critical",
)
live(
    "l07-plus2000-minus2000",
    {1: {"skew": 2000}, 4: {"skew": -2000}},
    C,
    "warn",
    "offset",
    [4000 - TOL, 4000 + TOL],
    "KEPT",
    "two skewed nodes in opposite directions",
)
live(
    "l08-asym-late-reply-900",
    {2: {"mpre": 0, "mpost": 1800}},
    C,
    "none",
    "offset",
    [900 - TOL, 900 + TOL],
    "LIMIT",
    "clock sampled at once, reply 1.8 s later: -900 ms error, under the 1000 ms warn",
)
live(
    "l09-asym-slow-node-1200",
    {2: {"mpre": 2400, "mpost": 0}},
    C,
    "warn",
    "offset",
    [1200 - TOL, 1200 + TOL],
    "LIMIT",
    "node samples its clock 2.4 s after the request: +1200 ms error -> warn with no real skew",
)
live(
    "l10-asym-hides-1500",
    {2: {"skew": 1500, "mpre": 0, "mpost": 3000}},
    C,
    "none",
    "offset",
    [0, TOL],
    "LIMIT",
    "real +1.5 s skew cancelled by a 3 s one-sided delay: warn missed",
)
live(
    "l11-metrics-okfalse",
    {2: {"metrics": "okfalse"}},
    "nosnap",
    "nosnap",
    "none",
    None,
    "SAME",
    "metrics ok:false -> doctor exits 1 -> snapshot RuntimeError, no snapshot (open PR #727 changes this)",
    base_rule="none",
)
live(
    "l12-closed-port",
    {2: {"metrics": "closed"}},
    "nosnap",
    "nosnap",
    "none",
    None,
    "SAME",
    "nothing listens for validator-2: as l11",
    base_rule="none",
)
live(
    "l13-metrics-bad-id",
    {2: {"metrics": "badid"}},
    "nosnap",
    "nosnap",
    "none",
    None,
    "SAME",
    "reply saved, then the SDK id check fails: as l11 (r08 replays the report shape)",
    base_rule="none",
)
live(
    "l14-metrics-secret-key",
    {2: {"metrics": "secret"}},
    "nosnap",
    "nosnap",
    "none",
    None,
    "SAME",
    "reply saved, then the key-material check fails: as l11",
    base_rule="none",
)
live(
    "l15-observed-string",
    {2: {"metrics": "str"}},
    C,
    "none",
    "offset",
    [0, TOL],
    "FIXED",
    "observed_unix_ms as a string: skipped",
)
live(
    "l16-observed-float",
    {2: {"metrics": "float"}},
    C,
    "none",
    "offset",
    [0, TOL],
    "FIXED",
    "as a float: skipped",
)
live(
    "l17-observed-absent",
    {2: {"metrics": "absent"}},
    C,
    "none",
    "offset",
    [0, TOL],
    "FIXED",
    "key missing: skipped",
)
live(
    "l18-observed-bool",
    {2: {"metrics": "bool"}},
    C,
    C,
    "observed",
    None,
    "GAP",
    "observed_unix_ms = true passes isinstance(int) in both lists; head falls back, base counts it as 1",
)


def rp(offsets=None, observed=None, call=None, n=N):
    """Replay endpoints: requested 1000 + 1500 i, latency 10.0, observed = requested + 5 + offset."""
    eps = []
    for i in range(n):
        req = 1000 + 1500 * i
        off = (offsets or {}).get(i, 0)
        obs = (observed or {}).get(i, req + 5 + off)
        c = {"requested_unix_ms": req, "latency_ms": 10.0}
        c.update((call or {}).get(i, {}))
        eps.append({"label": f"validator-{i}", "observed": obs, "call": c})
    return eps


SPREAD = 7500  # observed spread of rp() with no offsets (1000+5 .. 8500+5)
replay(
    "r01-warn-edge-1000",
    rp({5: 1000}),
    C,
    "none",
    "offset",
    1000,
    "FIXED",
    "skew = warn threshold (strict >)",
)
replay("r02-warn-1001", rp({5: 1001}), C, "warn", "offset", 1001, "FIXED", "")
replay(
    "r03-critical-edge-5000", rp({5: 5000}), C, "warn", "offset", 5000, "FIXED", "skew = critical threshold"
)
replay("r04-critical-5001", rp({5: 5001}), C, C, "offset", 5001, "KEPT", "")
replay("r05-split-500-500", rp({0: -500, 5: 500}), C, "none", "offset", 1000, "FIXED", "both ends count")
legacy = {i: {"requested_unix_ms": "__absent__"} for i in range(N)}
replay(
    "r06-legacy-report",
    rp(call=legacy),
    C,
    C,
    "observed",
    SPREAD,
    "GUARD",
    "older doctor report: no request times",
)
replay(
    "r07-legacy-report-close",
    rp(observed={i: 1000 + 150 * i for i in range(N)}, call=legacy),
    "none",
    "none",
    "observed",
    750,
    "GUARD",
    "older report, clocks 750 ms apart as read",
)
replay(
    "r08-one-without-request-time",
    rp(call={2: {"requested_unix_ms": "__absent__"}}),
    C,
    C,
    "observed",
    SPREAD,
    "GAP",
    "one endpoint lacks the field: all six fall back",
)
replay(
    "r09-requested-string", rp(call={2: {"requested_unix_ms": "2000"}}), C, C, "observed", SPREAD, "GUARD", ""
)
replay("r10-requested-bool", rp(call={2: {"requested_unix_ms": True}}), C, C, "observed", SPREAD, "GUARD", "")
replay(
    "r11-requested-float", rp(call={2: {"requested_unix_ms": 4000.0}}), C, C, "observed", SPREAD, "GUARD", ""
)
replay(
    "r12-latency-absent", rp(call={2: {"latency_ms": "__absent__"}}), C, C, "observed", SPREAD, "GUARD", ""
)
replay("r13-latency-string", rp(call={2: {"latency_ms": "10"}}), C, C, "observed", SPREAD, "GUARD", "")
replay("r14-latency-nan", rp(call={2: {"latency_ms": "__nan__"}}), C, C, "observed", SPREAD, "GUARD", "")
replay("r15-latency-inf", rp(call={2: {"latency_ms": "__inf__"}}), C, C, "observed", SPREAD, "GUARD", "")
replay("r16-latency-bool", rp(call={2: {"latency_ms": True}}), C, C, "observed", SPREAD, "GUARD", "")
replay(
    "r17-latency-int",
    rp(call={2: {"latency_ms": 10}}),
    C,
    "none",
    "offset",
    0,
    "GUARD",
    "int latency accepted",
)
replay(
    "r18-observed-bool",
    rp(observed={2: True}),
    C,
    C,
    "observed",
    8504,
    "GAP",
    "true counted as 1 (base: same)",
)
replay("r19-observed-string", rp(observed={2: "4005"}), C, "none", "offset", 0, "FIXED", "")
replay("r20-observed-float", rp(observed={2: 4005.0}), C, "none", "offset", 0, "FIXED", "")
replay("r21-observed-absent", rp(observed={2: "__absent__"}), C, "none", "offset", 0, "FIXED", "")
only_one = {i: "__absent__" for i in range(1, N)}
replay(
    "r22-one-clock-only",
    rp(observed=only_one),
    "none",
    "none",
    "none",
    None,
    "SAME",
    "fewer than 2 clocks: no value",
    base_rule="none",
)
replay(
    "r23-two-endpoints",
    rp({1: 6000}, n=2),
    "critical",
    C,
    "offset",
    6000,
    "KEPT",
    "smallest fleet with a value",
)
replay(
    "r24-negative-latency",
    rp(call={2: {"latency_ms": -20.0}}),
    C,
    "none",
    "offset",
    15,
    "GUARD",
    "accepted (midpoint moves 15 ms back); the doctor never writes one",
)

# ---------------------------------------------------------------- fake RPC server


def result_for(method: str, label: str) -> object:
    common = {"chain_id": "pf-test", "genesis_hash": "g0", "protocol_version": 1, "node_id": f"node-{label}"}
    if method == "status":
        return dict(
            common,
            status="running",
            block_height=7,
            block_tip_hash="tip7",
            validator_count=6,
            mempool_pending=0,
        )
    if method == "server_info":
        return dict(common, status="running", ledger_index=7, ledger_hash="tip7", validator_count=6)
    if method == "validators":
        return {"validator_count": 6, "registry_root": "root-a"}
    if method == "receipts":
        return []
    if method == "orchard_pool_report":
        return {
            "schema": "postfiat-orchard-pool-report-v1",
            "passed": True,
            "pool_id": "pool-0",
            "counters": {},
        }
    if method == "account_tx_index_status":
        return {"schema": "postfiat-account-tx-index-status-v1", "index_usable": True}
    return {}


class Server:
    def __init__(self, label: str, spec: dict) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        self.label, self.spec = label, spec
        self.samples: list[int] = []
        threading.Thread(target=self.serve, daemon=True).start()

    def answer(self, raw: bytes) -> bytes:
        request = json.loads(raw.decode("utf-8"))
        method, rid = request.get("method"), request.get("id")
        s = self.spec
        metrics = method == "metrics"
        time.sleep((s["mpre"] if metrics and "mpre" in s else s["pre"]) / 1000)
        clock = time.time_ns() // 1_000_000 + s["skew"]
        if method == "mempool_submit_signed_transfer":
            body = {
                "version": RPC_VERSION,
                "id": rid,
                "ok": False,
                "error": {"code": "rpc_method_not_allowed"},
            }
        elif metrics:
            self.samples.append(clock)
            mode = s["metrics"]
            result = {"chain_id": "pf-test", "genesis_hash": "g0", "protocol_version": 1}
            value = {"str": str(clock), "float": float(clock), "bool": True}.get(mode, clock)
            if mode != "absent":
                result["observed_unix_ms"] = value
            if mode == "secret":
                result["secret_hint"] = "x"
            body = {"version": RPC_VERSION, "id": rid, "ok": True, "result": result}
            if mode == "okfalse":
                body = {"version": RPC_VERSION, "id": rid, "ok": False, "error": {"code": "internal"}}
            if mode == "badid":
                body["id"] = "other-id"
        else:
            body = {"version": RPC_VERSION, "id": rid, "ok": True, "result": result_for(method, self.label)}
        out = json.dumps(body).encode("utf-8") + b"\n"
        time.sleep((s["mpost"] if metrics and "mpost" in s else s["post"]) / 1000)
        return out

    def serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(10)
                data = b""
                try:
                    while chunk := conn.recv(65536):
                        data += chunk
                    conn.sendall(self.answer(data))
                except (OSError, ValueError):
                    pass

    def close(self) -> None:
        self.sock.close()


def closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---------------------------------------------------------------- re-derivation


def is_int(v) -> bool:
    return type(v) is int


def derive(doctor: dict, tree: Path) -> dict:
    observed, offsets, rows = [], [], []
    for ep in doctor.get("endpoints", []):
        call = next((m for m in ep.get("methods", []) if m.get("method") == "metrics"), {})
        obs = None
        rf = call.get("response_file")
        if rf and (tree / rf).is_file():
            res = json.loads((tree / rf).read_text(encoding="utf-8")).get("result")
            obs = res.get("observed_unix_ms") if isinstance(res, dict) else None
        req, lat = call.get("requested_unix_ms"), call.get("latency_ms")
        off = None
        if isinstance(obs, int):
            observed.append(obs)
            if is_int(obs) and is_int(req) and type(lat) in (int, float) and math.isfinite(lat):
                off = round(obs - (req + lat / 2))
                offsets.append(off)
        rows.append(
            {
                "label": ep.get("summary", {}).get("label"),
                "call_ok": call.get("ok"),
                "observed": obs if not isinstance(obs, float) or math.isfinite(obs) else str(obs),
                "requested": req,
                "latency_ms": round(lat, 3)
                if type(lat) is float and math.isfinite(lat)
                else (lat if not isinstance(lat, float) else str(lat)),
                "offset": off,
            }
        )
    return {
        "observed_spread": max(observed) - min(observed) if len(observed) >= 2 else None,
        "offset_spread": max(offsets) - min(offsets) if len(offsets) >= 2 else None,
        "rows": rows,
    }


# ---------------------------------------------------------------- running


def make_trees(tree: Path, work: Path) -> None:
    for name in ("live", "replay"):
        t = work / name
        (t / "scripts").mkdir(parents=True)
        shutil.copy2(tree / MON, t / MON)
        shutil.copy2(tree / DOC if name == "live" else HERE / "replay_doctor.py", t / DOC)
        os.chmod(t / DOC, 0o755)
        (t / "target/debug").mkdir(parents=True)
        shutil.copy2(HERE / "stub_sdk.py", t / "target/debug/postfiat-rpc-sdk")
        os.chmod(t / "target/debug/postfiat-rpc-sdk", 0o755)


def run_case(case: dict, work: Path) -> dict:
    tree = work / case["kind"]
    cdir = work / "cases" / case["id"]
    cdir.mkdir(parents=True)
    logs, out = cdir / "logs", cdir / "snapshot.json"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    servers, endpoints, true_skews = [], [], []
    if case["kind"] == "live":
        for i in range(N):
            spec = {"skew": 0, "pre": 30, "post": 30, "metrics": "ok"}
            spec.update(case["eps"].get(i, {}))
            label = f"validator-{i}"
            if spec["metrics"] == "closed":
                endpoints.append(f"{label}=127.0.0.1:{closed_port()}")
                continue
            servers.append(Server(label, spec))
            endpoints.append(f"{label}=127.0.0.1:{servers[-1].port}")
            if spec["metrics"] in ("ok",):
                true_skews.append(spec["skew"])
    else:
        (cdir / "spec.json").write_text(json.dumps({"endpoints": case["eps"]}), encoding="utf-8")
        env["REPLAY_SPEC"] = str(cdir / "spec.json")
        endpoints = [f"{e['label']}=127.0.0.1:1" for e in case["eps"]]
    argv = [sys.executable, "-B", MON]
    for e in endpoints:
        argv += ["--endpoint", e]
    argv += ["--no-build", "--timeout-seconds", "8", "--log-dir", str(logs), "--output", str(out)]
    t0 = time.monotonic()
    try:
        p = subprocess.run(
            argv, cwd=tree, env=env, text=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=300
        )
        code, stderr = p.returncode, p.stderr
    except subprocess.TimeoutExpired:
        code, stderr = None, "TIMEOUT"
    secs = round(time.monotonic() - t0, 1)
    for s in servers:
        s.close()
    snap = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else None
    checks = (snap or {}).get("checks", {})
    crit, warn = checks.get("criticals") or [], checks.get("warnings") or []
    cls = (
        "nosnap"
        if snap is None
        else "critical"
        if "validator_clock_skew_critical" in crit
        else "warn"
        if "validator_clock_skew_warn" in warn
        else "none"
    )
    reported = checks.get("validator_clock_skew_ms")
    report_path = logs / "rpc-doctor.json"
    doctor = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
    d = derive(doctor, tree)
    if reported is None:
        rule = "none"
    elif reported == d["offset_spread"] and reported != d["observed_spread"]:
        rule = "offset"
    elif reported == d["observed_spread"] and reported != d["offset_spread"]:
        rule = "observed"
    elif reported == d["observed_spread"] == d["offset_spread"]:
        rule = "both"
    else:
        rule = "other"
    last = [ln for ln in stderr.splitlines() if ln.strip()][-1:] if stderr else []
    return {
        "id": case["id"],
        "kind": case["kind"],
        "label": f"{cls}|{rule}",
        "skew_ms": reported,
        "true_skew_ms": (max(true_skews) - min(true_skews)) if len(true_skews) >= 2 else None,
        "observed_spread": d["observed_spread"],
        "offset_spread": d["offset_spread"],
        "exit": code,
        "snapshot": snap is not None,
        "stderr_last": last[0][:160].replace(str(work), "<work>") if last else "",
        "doctor_endpoints": len(doctor.get("endpoints", [])),
        "server_samples": [s.samples for s in servers],
        "rows": d["rows"],
        "secs": secs,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[2] not in {"run", "wants"}:
        print(__doc__, file=sys.stderr)
        return 2
    tree, work = Path(argv[0]).resolve(), Path(argv[1]).resolve()
    if argv[2] == "wants":
        for c in CASES:
            print(
                json.dumps(
                    {k: c[k] for k in ("id", "kind", "want_base", "want_head", "range", "tag", "note")},
                    sort_keys=True,
                )
            )
        return 0
    work.mkdir(parents=True)
    make_trees(tree, work)
    only = os.environ.get("PR821_ONLY")
    kinds = os.environ.get("PR821_KINDS", "live,replay").split(",")
    for case in CASES:
        if (only and case["id"] not in only.split(",")) or case["kind"] not in kinds:
            continue
        print(json.dumps(run_case(case, work), sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
