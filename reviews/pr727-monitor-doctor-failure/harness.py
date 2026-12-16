#!/usr/bin/env python3
"""Real-child-process harness for scripts/testnet-monitor-snapshot (postfiatl1v2 PR #727).

Usage: harness.py <tree> <work dir> run     -> one JSON line per case on stdout
       harness.py <tree> <work dir> wants   -> the written expectation of every case (no run)

<tree> holds scripts/testnet-monitor-snapshot, scripts/testnet-rpc-doctor and
docs/runbooks/incident-response.md from one git tree (base, head or head merged onto main).
For every case the monitor runs as a real `python3 scripts/testnet-monitor-snapshot ...` child,
which starts its doctor as a real grandchild, in one of three copies of the tree under <work>:
  fake   scripts/testnet-rpc-doctor = fake_doctor.py, driven by a per-case JSON spec
  real   the tree's REAL testnet-rpc-doctor + target/debug/postfiat-rpc-sdk = stub_sdk.py, talking
         TCP to fake RPC servers on 127.0.0.1 run by this harness (healthy, lagging, empty reply...)
  nosdk  the REAL doctor with no SDK binary (its own "binary missing" exit, no report)
Per case it records the exit code, exception class (last traceback line), whether a snapshot was
written and its status / doctor_ok / criticals, every spooled alert, the snapshot's alert_event link
and an envelope contract check against the tree's docs/runbooks/incident-response.md table.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
MON = "scripts/testnet-monitor-snapshot"
DOC = "scripts/testnet-rpc-doctor"
RUNBOOK = "docs/runbooks/incident-response.md"
RPC_VERSION = "postfiat-local-rpc-v1"

# ---------------------------------------------------------------- doctor reports (fake cases)


def ep(label: str, ok: bool, height: int | None = 7) -> dict:
    summary = {"label": label, "ok": ok, "node_status": "running", "chain_id": "pf-test"}
    if height is not None:
        summary["block_height"] = height
    return {"summary": summary, "methods": []}


def report(doctor_ok, **checks) -> dict:
    base = {
        "all_endpoints_ok": True,
        "chain_consistent": True,
        "registry_root_consistent": True,
        "height_lag_within_threshold": True,
    }
    if doctor_ok is not ...:
        base["doctor_ok"] = doctor_ok
    base.update(checks)
    body = {
        "schema": "postfiat-testnet-rpc-doctor-v1",
        "checks": base,
        "endpoints": [ep("validator-0", True), ep("validator-1", True)],
    }
    if doctor_ok is not ...:
        body["doctor_ok"] = doctor_ok
    return body


OK = report(True)
DOWN = report(False, all_endpoints_ok=False)
DOWN["endpoints"][1] = ep("validator-1", False, None)
CHAIN = report(False, chain_consistent=False)
REG = report(False, registry_root_consistent=False)
LAG = report(False, height_lag_within_threshold=False)
LAG["endpoints"][1] = ep("validator-1", True, 99)
NO_KEY = report(..., all_endpoints_ok=False)
STR_OK = report("true")
EMPTY_EP = dict(report(False, all_endpoints_ok=False), endpoints=[])
FAILED_TEXT = "testnet_rpc_doctor=logs/rpc-doctor.json\ntestnet_rpc_doctor_status=failed\n"
USAGE = "postfiat-rpc-sdk binary missing: target/debug/postfiat-rpc-sdk\n"
ARGPARSE = "usage: testnet-rpc-doctor [-h]\ntestnet-rpc-doctor: error: unrecognized arguments: --x\n"

# want strings: "<how it ended>|snap=<status or ->|rdf=<y/n>|spool=<n>"
#   how it ended: exitN (no traceback) or the exception class of the traceback's last line
ALERT = "exit1|snap=critical|rdf=y|spool=1"
RT = "RuntimeError|snap=-|rdf=n|spool=0"

# id, kind, spec, setup, want_base, want_head, note
# setup keys: stale (json|"dir"|"symlink"), spool ("none"|"existing"|"symlink"), seq (second spec)
F = []


def fcase(cid, spec, want_base, want_head, note="", **setup):
    F.append(
        {
            "id": cid,
            "kind": "fake",
            "spec": spec,
            "setup": setup,
            "want_base": want_base,
            "want_head": want_head,
            "note": note,
        }
    )


# doctor wrote its report and exited 1 (the bug PR #727 fixes): base traceback, head critical + alert
fcase("f01-down-exit1", {"report": {"json": DOWN}, "exit": 1, "stdout": FAILED_TEXT}, RT, ALERT)
fcase("f02-down-exit1-quiet", {"report": {"json": DOWN}, "exit": 1}, RT, ALERT)
fcase(
    "f03-chain-exit1",
    {"report": {"json": CHAIN}, "exit": 1},
    RT,
    "exit1|snap=critical|rdf=y|spool=1",
    "also chain_inconsistent",
)
fcase(
    "f04-registry-exit1", {"report": {"json": REG}, "exit": 1}, RT, ALERT, "also registry_root_inconsistent"
)
fcase("f05-lag-exit1", {"report": {"json": LAG}, "exit": 1}, RT, ALERT)
fcase("f06-no-endpoints-exit1", {"report": {"json": EMPTY_EP}, "exit": 1}, RT, ALERT)
fcase(
    "f07-no-doctor_ok-key-exit1",
    {"report": {"json": NO_KEY}, "exit": 1},
    RT,
    ALERT,
    "absent doctor_ok -> rpc_doctor_failed (is not True)",
)
fcase(
    "f08-string-true-exit1", {"report": {"json": STR_OK}, "exit": 1}, RT, ALERT, '"true" string is not True'
)
fcase("f09-down-exit2", {"report": {"json": DOWN}, "exit": 2}, RT, ALERT)
fcase("f10-down-exit255", {"report": {"json": DOWN}, "exit": 255}, RT, ALERT)
fcase(
    "f11-down-sigkill", {"report": {"json": DOWN}, "exit": "kill"}, RT, ALERT, "killed after a complete write"
)
fcase("f12-down-stderr-1MiB", {"report": {"json": DOWN}, "exit": 1, "stderr": "e" * 1048576}, RT, ALERT)
# report says ok but the process failed: head trusts the report
fcase(
    "f13-ok-report-exit1",
    {"report": {"json": OK}, "exit": 1},
    RT,
    "exit1|snap=critical|rdf=n|spool=1",
    "OTHER: non-zero doctor exit with doctor_ok true is not alerted as rpc_doctor_failed",
)
fcase(
    "f14-ok-report-sigkill",
    {"report": {"json": OK}, "exit": "kill"},
    RT,
    "exit1|snap=critical|rdf=n|spool=1",
    "OTHER: same, doctor killed by a signal after writing a passing report",
)
# doctor exit 0 paths: unchanged
fcase(
    "f15-ok-exit0",
    {"report": {"json": OK}, "exit": 0},
    "exit1|snap=critical|rdf=n|spool=1",
    "exit1|snap=critical|rdf=n|spool=1",
    "control: fake reports carry no method data, so other criticals fire",
)
fcase(
    "f16-down-exit0",
    {"report": {"json": DOWN}, "exit": 0},
    ALERT,
    ALERT,
    "control: doctor_ok false with exit 0 already alerted at base",
)
fcase(
    "f17-no-report-exit0",
    {"report": None, "exit": 0},
    "FileNotFoundError|snap=-|rdf=n|spool=0",
    "FileNotFoundError|snap=-|rdf=n|spool=0",
)
# no report written: still raises (the PR's second test)
fcase("f18-no-report-exit1-sdk-missing", {"report": None, "exit": 1, "stderr": USAGE}, RT, RT)
fcase("f19-no-report-exit2-argparse", {"report": None, "exit": 2, "stderr": ARGPARSE}, RT, RT)
fcase("f20-no-report-sigkill", {"report": None, "exit": "kill"}, RT, RT)
# unreadable report with a non-zero exit: head now reads it and fails differently
fcase(
    "f21-invalid-json-exit1",
    {"report": {"raw": '{"doctor_ok": fal'}, "exit": 1},
    RT,
    "JSONDecodeError|snap=-|rdf=n|spool=0",
    "OTHER: truncated report -> JSONDecodeError instead of RuntimeError; no snapshot, no alert either way",
)
fcase(
    "f22-empty-file-exit1",
    {"report": {"raw": ""}, "exit": 1},
    RT,
    "JSONDecodeError|snap=-|rdf=n|spool=0",
    "OTHER: as f21",
)
fcase(
    "f23-json-list-exit1",
    {"report": {"json": []}, "exit": 1},
    RT,
    "AttributeError|snap=-|rdf=n|spool=0",
    "OTHER: non-object report -> AttributeError",
)
fcase(
    "f24-json-null-exit1",
    {"report": {"json": None}, "exit": 1},
    RT,
    "AttributeError|snap=-|rdf=n|spool=0",
    "OTHER: as f23",
)
fcase(
    "f25-report-is-dir-exit1",
    {"report": {"dir": True}, "exit": 1},
    RT,
    RT,
    "is_file() false for a directory -> re-raise",
)
# stale report at <log-dir>/rpc-doctor.json from an earlier run
fcase(
    "f26-stale-ok-no-report-exit1",
    {"report": None, "exit": 1, "stderr": USAGE},
    RT,
    RT,
    "stale passing report never read",
    stale=OK,
)
fcase(
    "f27-stale-ok-no-report-exit0",
    {"report": None, "exit": 0},
    "exit1|snap=critical|rdf=n|spool=1",
    "FileNotFoundError|snap=-|rdf=n|spool=0",
    "FIXED too: base read the stale report as this run's",
    stale=OK,
)
fcase(
    "f28-stale-ok-down-exit1", {"report": {"json": DOWN}, "exit": 1}, RT, ALERT, "fresh report wins", stale=OK
)
fcase(
    "f29-stale-down-ok-exit0",
    {"report": {"json": OK}, "exit": 0},
    "exit1|snap=critical|rdf=n|spool=1",
    "exit1|snap=critical|rdf=n|spool=1",
    "control: fresh passing report wins",
    stale=DOWN,
)
fcase(
    "f30-stale-symlink-no-report-exit1",
    {"report": None, "exit": 1},
    RT,
    RT,
    "head unlinks the link, not its target",
    stale="symlink",
)
fcase(
    "f31-stale-dir-no-report-exit1",
    {"report": None, "exit": 1},
    RT,
    "IsADirectoryError|snap=-|rdf=n|spool=0",
    "OTHER: a directory at the report path now fails in unlink() before the doctor runs",
    stale="dir",
)
# alert spool variants
fcase(
    "f32-down-exit1-no-spool-flag",
    {"report": {"json": DOWN}, "exit": 1},
    RT,
    "exit1|snap=critical|rdf=y|spool=0",
    "no --alert-spool-dir",
    spool="none",
)
fcase(
    "f33-down-exit1-spool-existing",
    {"report": {"json": DOWN}, "exit": 1},
    RT,
    ALERT,
    "existing private spool with one older event",
    spool="existing",
)
fcase(
    "f34-down-exit1-spool-symlink",
    {"report": {"json": DOWN}, "exit": 1},
    RT,
    "RuntimeError|snap=-|rdf=n|spool=0",
    "spool symlink refused (existing guard) before the snapshot is written",
    spool="symlink",
)
# two runs sharing one --log-dir
fcase(
    "f35-seq-down-then-no-report",
    {"report": {"json": DOWN}, "exit": 1},
    RT,
    "RuntimeError|snap=-|rdf=n|spool=1",
    "2nd run: doctor writes nothing, exit 1; head deletes run 1's report and raises (spool = run 1's alert)",
    seq={"report": None, "exit": 1, "stderr": USAGE},
)
fcase(
    "f36-seq-down-then-ok",
    {"report": {"json": DOWN}, "exit": 1},
    "exit1|snap=critical|rdf=n|spool=1",
    "exit1|snap=critical|rdf=n|spool=2",
    "2nd run passes; spool counts both runs",
    seq={"report": {"json": OK}, "exit": 0},
)
fcase(
    "f37-seq-ok-then-down",
    {"report": {"json": OK}, "exit": 0},
    "RuntimeError|snap=-|rdf=n|spool=1",
    "exit1|snap=critical|rdf=y|spool=2",
    "2nd run fails with a report",
    seq={"report": {"json": DOWN}, "exit": 1},
)

# ---------------------------------------------------------------- real doctor cases
# servers: H = healthy height 7, L = healthy height 12 (lag), C = other chain_id, R = other registry
# root, W = write probe accepted, E = accept + close with no bytes, X = HTTP 502 text, A = JSON array,
# N = ok:false for every method, S = secret-named key in every result, - = closed port

R = []


def rcase(cid, servers, want_base, want_head, note="", tree="real", **setup):
    R.append(
        {
            "id": cid,
            "kind": tree,
            "servers": servers,
            "setup": setup,
            "want_base": want_base,
            "want_head": want_head,
            "note": note,
        }
    )


rcase(
    "r01-healthy-healthy",
    "HH",
    "exit1|snap=critical|rdf=n|spool=1",
    "exit1|snap=critical|rdf=n|spool=1",
    "control: doctor exits 0; stub metrics are thin, so other criticals fire",
)
rcase("r02-healthy-closed", "H-", RT, ALERT, "the PR's case B: one endpoint where nothing listens")
rcase("r03-closed-closed", "--", RT, ALERT)
rcase("r04-healthy-lagging", "HL", RT, ALERT)
rcase("r05-healthy-otherchain", "HC", RT, ALERT)
rcase("r06-healthy-otherroot", "HR", RT, ALERT)
rcase("r07-healthy-writecapable", "HW", RT, ALERT)
rcase("r08-healthy-okfalse", "HN", RT, ALERT)
rcase("r09-healthy-secretkey", "HS", RT, ALERT)
rcase(
    "r10-healthy-emptyreply",
    "HE",
    RT,
    "JSONDecodeError|snap=-|rdf=n|spool=0",
    "GAP: doctor saved a 0-byte response file; endpoint_monitor load_json() raises, no snapshot/alert",
)
rcase(
    "r11-healthy-http502",
    "HX",
    RT,
    "JSONDecodeError|snap=-|rdf=n|spool=0",
    "GAP: as r10 with a non-JSON reply",
)
rcase(
    "r12-healthy-jsonarray",
    "HA",
    RT,
    "AttributeError|snap=-|rdf=n|spool=0",
    "GAP: JSON array reply; method_result() calls .get on a list",
)
rcase("r13-no-sdk", "HH", RT, RT, "real doctor SystemExit before any report", tree="nosdk")
rcase("r14-stale-ok-no-sdk", "HH", RT, RT, "stale passing report not read", tree="nosdk", stale=OK)
rcase("r15-duplicate-label", "HH", RT, RT, "real doctor 'duplicate endpoint label' SystemExit", dup=True)

CASES = F + R

# ---------------------------------------------------------------- fake RPC server


def rpc_result(mode: str, method: str, label: str) -> object:
    height = 12 if mode == "L" else 7
    chain = "pf-other" if mode == "C" else "pf-test"
    root = "root-b" if mode == "R" else "root-a"
    common = {"chain_id": chain, "genesis_hash": "g0", "protocol_version": 1, "node_id": f"node-{label}"}
    if method == "status":
        return dict(
            common,
            status="running",
            block_height=height,
            block_tip_hash=f"tip{height}",
            validator_count=1,
            mempool_pending=0,
        )
    if method == "server_info":
        return dict(
            common, status="running", ledger_index=height, ledger_hash=f"tip{height}", validator_count=1
        )
    if method == "validators":
        return {"validator_count": 1, "registry_root": root}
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


def answer(mode: str, label: str, raw: bytes) -> bytes:
    if mode == "E":
        return b""
    if mode == "X":
        return b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n"
    if mode == "A":
        return b"[]\n"
    request = json.loads(raw.decode("utf-8"))
    method, rid = request.get("method"), request.get("id")
    if method == "mempool_submit_signed_transfer":
        code = "invalid_transaction" if mode == "W" else "rpc_method_not_allowed"
        body = {"version": RPC_VERSION, "id": rid, "ok": False, "error": {"code": code}}
    elif mode == "N":
        body = {"version": RPC_VERSION, "id": rid, "ok": False, "error": {"code": "internal"}}
    else:
        result = rpc_result(mode, method, label)
        if mode == "S" and isinstance(result, dict):
            result = dict(result, secret_hint="x")
        body = {"version": RPC_VERSION, "id": rid, "ok": True, "result": result}
    return json.dumps(body).encode("utf-8") + b"\n"


class Server:
    def __init__(self, mode: str, label: str) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        self.mode, self.label = mode, label
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(5)
                data = b""
                try:
                    while chunk := conn.recv(65536):
                        data += chunk
                    conn.sendall(answer(self.mode, self.label, data))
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


# ---------------------------------------------------------------- running


def make_trees(tree: Path, work: Path) -> None:
    for name in ("fake", "real", "nosdk"):
        t = work / name
        (t / "scripts").mkdir(parents=True)
        shutil.copy2(tree / MON, t / MON)
        (t / "docs/runbooks").mkdir(parents=True)
        shutil.copy2(tree / RUNBOOK, t / RUNBOOK)
        if name == "fake":
            shutil.copy2(HERE / "fake_doctor.py", t / DOC)
        else:
            shutil.copy2(tree / DOC, t / DOC)
        os.chmod(t / DOC, 0o755)
        if name == "real":
            (t / "target/debug").mkdir(parents=True)
            shutil.copy2(HERE / "stub_sdk.py", t / "target/debug/postfiat-rpc-sdk")
            os.chmod(t / "target/debug/postfiat-rpc-sdk", 0o755)


def exception_name(stderr: str) -> str | None:
    if "Traceback (most recent call last)" not in stderr:
        return None
    names = re.findall(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit)): ", stderr, re.M)
    names += re.findall(r"^([A-Za-z_][\w.]*(?:Error|Exception))$", stderr, re.M)
    return names[-1].split(".")[-1] if names else "unknown"


def runbook_policy(tree: Path) -> dict:
    """The runbook's own table rows: | critical | SEV-1 | 5 min | 10 min | 30 min |"""
    policy = {}
    for line in (tree / RUNBOOK).read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\| (critical|warning) \| (SEV-\d) \| (\d+) min \| (\d+) min \| (\d+) min \|$", line)
        if m:
            policy[m.group(1)] = {
                "severity": m.group(2),
                "acknowledge_within_minutes": int(m.group(3)),
                "incident_commander_within_minutes": int(m.group(4)),
                "public_update_within_minutes": int(m.group(5)),
            }
    return policy


def contract(event_path: Path, snap: dict | None, policy: dict, tree: Path) -> list[str]:
    problems = []
    event = json.loads(event_path.read_text(encoding="utf-8"))
    if event.get("schema") != "postfiat.monitor-alert.v1":
        problems.append("schema")
    identity = {k: event.get(k) for k in ("generated_utc", "severity", "warnings", "criticals")}
    eid = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if event.get("event_id") != eid or event_path.name != f"{eid}.json":
        problems.append("event_id")
    want = policy.get(event.get("severity"))
    inc = event.get("incident", {})
    if not want or any(inc.get(k) != v for k, v in want.items()):
        problems.append("incident_vs_runbook_table")
    if inc.get("runbook") != RUNBOOK or not (tree / RUNBOOK).is_file():
        problems.append("runbook_link")
    if (
        stat.S_IMODE(event_path.stat().st_mode) != 0o600
        or stat.S_IMODE(event_path.parent.stat().st_mode) != 0o700
    ):
        problems.append("modes")
    if snap is not None:
        checks = snap.get("checks", {})
        if (
            event.get("severity"),
            event.get("criticals"),
            event.get("warnings"),
            event.get("generated_utc"),
        ) != (
            checks.get("status"),
            checks.get("criticals"),
            checks.get("warnings"),
            snap.get("generated_utc"),
        ):
            problems.append("event_vs_snapshot")
        if event.get("source_schema") != snap.get("schema"):
            problems.append("source_schema")
    return problems


def run_case(case: dict, work: Path, policy: dict) -> dict:
    tree = work / case["kind"]
    cdir = work / "cases" / case["id"]
    cdir.mkdir(parents=True)
    logs, alerts, out = cdir / "logs", cdir / "alerts", cdir / "snapshot.json"
    setup = case["setup"]
    stale = setup.get("stale")
    report_path = logs / "rpc-doctor.json"
    target = cdir / "external-report.json"
    if stale is not None:
        logs.mkdir()
        if stale == "dir":
            report_path.mkdir()
        elif stale == "symlink":
            target.write_text(json.dumps(OK), encoding="utf-8")
            report_path.symlink_to(target)
        else:
            report_path.write_text(json.dumps(stale), encoding="utf-8")
    spool = setup.get("spool")
    if spool == "existing":
        alerts.mkdir(mode=0o700)
        (alerts / "older-event.json").write_text("{}\n", encoding="utf-8")
    elif spool == "symlink":
        (cdir / "real-spool").mkdir(mode=0o700)
        alerts.symlink_to(cdir / "real-spool")
    servers = []
    endpoints = []
    if case["kind"] != "fake":
        for i, mode in enumerate(case["servers"]):
            label = f"validator-{i}"
            if mode == "-":
                endpoints.append(f"{label}=127.0.0.1:{closed_port()}")
            else:
                servers.append(Server(mode, label))
                endpoints.append(f"{label}=127.0.0.1:{servers[-1].port}")
        if setup.get("dup"):
            endpoints[1] = endpoints[1].replace("validator-1", "validator-0")
    else:
        endpoints = ["validator-0=127.0.0.1:1", "validator-1=127.0.0.1:2"]
    argv = [sys.executable, "-B", MON]
    for e in endpoints:
        argv += ["--endpoint", e]
    argv += ["--no-build", "--timeout-seconds", "2", "--log-dir", str(logs)]
    if spool != "none":
        argv += ["--alert-spool-dir", str(alerts)]
    env = dict(os.environ, FAKE_DOCTOR_CALLS=str(cdir / "calls.jsonl"), PYTHONDONTWRITEBYTECODE="1")
    specs = [case.get("spec")] + ([setup["seq"]] if "seq" in setup else [])
    runs = []
    for n, spec in enumerate(specs):
        # each run of a sequence writes its own snapshot; the case is graded on the last run's
        out = cdir / ("snapshot.json" if n == len(specs) - 1 else f"snapshot-run{n + 1}.json")
        if spec is not None:
            (cdir / f"spec{n}.json").write_text(json.dumps(spec), encoding="utf-8")
            env["FAKE_DOCTOR_SPEC"] = str(cdir / f"spec{n}.json")
        try:
            p = subprocess.run(
                argv + ["--output", str(out)],
                cwd=tree,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                timeout=120,
            )
            runs.append((p.returncode, p.stdout, p.stderr))
        except subprocess.TimeoutExpired:
            runs.append((None, "", "TIMEOUT"))
    for s in servers:
        s.close()
    code, stdout, stderr = runs[-1]
    exc = exception_name(stderr)
    snap = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else None
    checks = (snap or {}).get("checks", {})
    spooled = (
        sorted(
            p
            for p in (cdir / ("real-spool" if spool == "symlink" else "alerts")).glob("*.json")
            if p.name != "older-event.json"
        )
        if (alerts.exists() or spool == "symlink")
        else []
    )
    rdf = "rpc_doctor_failed" in checks.get("criticals", [])
    status = checks.get("status", "-") if snap else "-"
    label = f"{exc or 'exit' + str(code)}|snap={status}|rdf={'y' if rdf else 'n'}|spool={len(spooled)}"
    link, linked = None, None
    if snap is not None and "alert_event" in snap:
        linked = Path(snap["alert_event"]).resolve()
        link = "ok" if linked in {p.resolve() for p in spooled} else "broken"
    frames = re.findall(r'File "[^"]*/scripts/testnet-monitor-snapshot", line (\d+), in (\S+)', stderr)
    calls = (
        (cdir / "calls.jsonl").read_text(encoding="utf-8").count("\n")
        if (cdir / "calls.jsonl").exists()
        else None
    )
    last = [ln for ln in stderr.splitlines() if ln.strip()][-1:] if stderr else []
    result = {
        "id": case["id"],
        "label": label,
        "exit": code,
        "exception": exc,
        "stderr_last": (last[0][:160].replace(str(work), "<work>") if last else ""),
        "snapshot": snap is not None,
        "status": checks.get("status") if snap else None,
        "doctor_ok": snap.get("doctor_ok") if snap else None,
        "criticals": checks.get("criticals") if snap else None,
        "warnings": checks.get("warnings") if snap else None,
        "online": checks.get("online_endpoint_count") if snap else None,
        "spooled": len(spooled),
        "alert_link": link,
        "contract": {
            p.name[:12]: contract(p, snap if p.resolve() == linked else None, policy, tree) for p in spooled
        },
        "crash_at": f"{MON}:{frames[-1][0]} {frames[-1][1]}" if frames else None,
        "fake_doctor_calls": calls,
        "runs": [r[0] for r in runs],
    }
    if stale == "symlink":
        result["symlink_target_intact"] = target.is_file()
    if stale is not None and snap is not None:
        result["snapshot_doctor_ok_from_stale"] = (
            snap.get("doctor_ok") is True and case.get("spec", {}).get("report") is None
        )
    return result


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[2] not in {"run", "wants"}:
        print(__doc__, file=sys.stderr)
        return 2
    tree, work = Path(argv[0]).resolve(), Path(argv[1]).resolve()
    if argv[2] == "wants":
        for c in CASES:
            print(
                json.dumps(
                    {k: c[k] for k in ("id", "kind", "want_base", "want_head", "note")}, sort_keys=True
                )
            )
        return 0
    work.mkdir(parents=True)
    make_trees(tree, work)
    policy = runbook_policy(tree)
    if set(policy) != {"critical", "warning"}:
        print(f"runbook table not found in {RUNBOOK}", file=sys.stderr)
        return 1
    for case in CASES:
        print(json.dumps(run_case(case, work, policy), sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
