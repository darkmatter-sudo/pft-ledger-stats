#!/usr/bin/env python3
"""Real-child-process harness for PR #777 (nav-proof-watch exit_capacity.py usdc_issuer_freeze gate).

Every case starts `python exit_capacity.py` from the tree under test as a real child process,
pointed at fake routes and Ethereum JSON-RPC endpoints served by this process on 127.0.0.1.
The fake RPC answers each eth_call by role (balanceOf, totalObligations, vault paused(),
isBlacklisted, USDC paused()) and logs every call, so the label shows which calls ran, in
which order, and whether isBlacklisted's argument is the vault (lower-case, 32-byte padded).

Usage:
  harness.py run <tree root>        one JSON record per case on stdout
  harness.py wants                  the written expectation per case for base and head
  harness.py compare <wants> <base.jsonl> <head.jsonl> <merged.jsonl>
                                    CMP lines; merged must equal the head wants; exit 1 on any mismatch
Label = rc=<exit> failed=<gates> refused=<gates> err=<read_failed|-> calls=<roles> freeze=<bl,up|absent> out=<same|differs|->
Stdlib only, no network beyond 127.0.0.1. Each child gets a 30 s wall-clock limit.
"""
import json
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VAULT = "0xe7a432a28b20621a70e845c7f202004cf98e7a2c"
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
OTHER_USDC = "0x1c7d4b196cb0c7b01d743fbc6116a902379c7238"
SEL = {"0x70a08231": "bal", "0xfbe1f9eb": "tob", "0xfe575a87": "isbl", "0x5c975abb": "paused"}
HEALTHY = {"bal": ("word", 76_067_140), "tob": ("word", 76_067_140), "vpause": ("word", 0),
           "isbl": ("word", 0), "upause": ("word", 0)}
W0 = "0x" + "0" * 64


def word(v):
    return "0x" + format(v, "064x")


# id, description, spec. spec keys: eth {role: answer}, routes open|closed|http500|badschema,
# lane live|missing|notlive, config {...}, out True, ethdown True
CASES = [
    ("a01-healthy", "all reads healthy, lane live", {}),
    ("a02-bl1", "isBlacklisted(vault) = true", {"eth": {"isbl": ("word", 1)}}),
    ("a03-up1", "USDC paused() = true", {"eth": {"upause": ("word", 1)}}),
    ("a04-bl1-up1", "both freeze reads true", {"eth": {"isbl": ("word", 1), "upause": ("word", 1)}}),
    ("a05-bl-empty", "isBlacklisted answers 0x (no such function)", {"eth": {"isbl": ("raw", "0x")}}),
    ("a06-bl-31bytes", "isBlacklisted answers 31 bytes", {"eth": {"isbl": ("raw", "0x" + "0" * 62)}}),
    ("a07-bl-2", "isBlacklisted word holds 2", {"eth": {"isbl": ("word", 2)}}),
    ("a08-bl-2words", "isBlacklisted answers two words (second = 1)",
     {"eth": {"isbl": ("raw", "0x" + "0" * 127 + "1")}}),
    ("a09-bl-revert", "isBlacklisted JSON-RPC error (execution reverted)",
     {"eth": {"isbl": ("rpcerr", "execution reverted")}}),
    ("a10-bl-null", "isBlacklisted result null", {"eth": {"isbl": ("json", {"jsonrpc": "2.0", "id": 1, "result": None})}}),
    ("a11-bl-number", "isBlacklisted result is a JSON number", {"eth": {"isbl": ("json", {"jsonrpc": "2.0", "id": 1, "result": 1})}}),
    ("a12-bl-0X", "isBlacklisted result with upper-case 0X prefix", {"eth": {"isbl": ("raw", "0X" + "0" * 63 + "1")}}),
    ("a13-bl-max", "isBlacklisted word = 2**256-1", {"eth": {"isbl": ("raw", "0x" + "f" * 64)}}),
    ("a14-bl-dirty", "isBlacklisted word with dirty high byte and low bit 1",
     {"eth": {"isbl": ("raw", "0x1" + "0" * 62 + "1")}}),
    ("a15-bl-space", "isBlacklisted 63 hex digits + trailing space (66 chars)",
     {"eth": {"isbl": ("raw", "0x" + "0" * 63 + " ")}}),
    ("a16-bl-underscore", "isBlacklisted 0x + 61 zeros + _01 (66 chars)",
     {"eth": {"isbl": ("raw", "0x" + "0" * 61 + "_01")}}),
    ("a17-bl-nonhex", "isBlacklisted 64 non-hex chars", {"eth": {"isbl": ("raw", "0x" + "g" * 64)}}),
    ("a18-bl-http500", "isBlacklisted call gets HTTP 500", {"eth": {"isbl": ("http", 500)}}),
    ("a19-bl-notjson", "isBlacklisted call gets a non-JSON body", {"eth": {"isbl": ("body", "not json")}}),
    ("a20-bl-result-and-error", "isBlacklisted answer has result 0 and error",
     {"eth": {"isbl": ("json", {"jsonrpc": "2.0", "id": 1, "result": W0, "error": {"code": -32000, "message": "x"}})}}),
    ("a21-bl1-wrong-id", "isBlacklisted = true with JSON-RPC id 99",
     {"eth": {"isbl": ("json", {"jsonrpc": "2.0", "id": 99, "result": word(1)})}}),
    ("b01-up-empty", "USDC paused() answers 0x", {"eth": {"upause": ("raw", "0x")}}),
    ("b02-up-2", "USDC paused() word holds 2", {"eth": {"upause": ("word", 2)}}),
    ("b03-up-revert", "USDC paused() JSON-RPC error", {"eth": {"upause": ("rpcerr", "execution reverted")}}),
    ("b04-up-31bytes", "USDC paused() answers 31 bytes", {"eth": {"upause": ("raw", "0x" + "0" * 62)}}),
    ("b05-up-2words", "USDC paused() answers two words (second = 1)",
     {"eth": {"upause": ("raw", "0x" + "0" * 127 + "1")}}),
    ("b06-up-null", "USDC paused() result null", {"eth": {"upause": ("json", {"jsonrpc": "2.0", "id": 1, "result": None})}}),
    ("b07-up-http500", "USDC paused() call gets HTTP 500", {"eth": {"upause": ("http", 500)}}),
    ("c01-bl1-lane-missing", "blacklisted + no lane file", {"eth": {"isbl": ("word", 1)}, "lane": "missing"}),
    ("c02-lane-missing", "healthy + no lane file", {"lane": "missing"}),
    ("c03-bl1-vault-paused", "blacklisted + vault paused", {"eth": {"isbl": ("word", 1), "vpause": ("word", 1)}}),
    ("c04-bl1-routes-closed", "blacklisted + no sell lane", {"eth": {"isbl": ("word", 1)}, "routes": "closed"}),
    ("c05-bl1-lane-notlive", "blacklisted + lane not live", {"eth": {"isbl": ("word", 1)}, "lane": "notlive"}),
    ("c06-up1-uncovered", "USDC paused + obligations above balance",
     {"eth": {"upause": ("word", 1), "tob": ("word", 80_000_000)}}),
    ("c07-lane-notlive", "healthy + lane not live", {"lane": "notlive"}),
    ("c08-bl-empty-routes-closed", "isBlacklisted 0x + no sell lane", {"eth": {"isbl": ("raw", "0x")}, "routes": "closed"}),
    ("c09-bl-empty-lane-missing", "isBlacklisted 0x + no lane file", {"eth": {"isbl": ("raw", "0x")}, "lane": "missing"}),
    ("c10-config-usdc-bl1", "--config usdc_token override, blacklisted there",
     {"eth": {"isbl": ("word", 1)}, "config": {"usdc_token": OTHER_USDC}}),
    ("c11-config-vault-mixedcase", "--config pfusdc_vault in mixed case, healthy",
     {"config": {"pfusdc_vault": "0xE7A432A28B20621A70E845C7F202004CF98E7A2C"}}),
    ("c12-up1-lane-missing", "USDC paused + no lane file", {"eth": {"upause": ("word", 1)}, "lane": "missing"}),
    ("d01-bal-revert", "balanceOf JSON-RPC error (first call)", {"eth": {"bal": ("rpcerr", "boom")}}),
    ("d02-tob-empty", "totalObligations answers 0x", {"eth": {"tob": ("raw", "0x")}}),
    ("d03-vpause-revert", "vault paused() JSON-RPC error", {"eth": {"vpause": ("rpcerr", "boom")}}),
    ("d04-vpause-2", "vault paused() word holds 2 (read_uint, pre-existing)", {"eth": {"vpause": ("word", 2)}}),
    ("d05-routes-500", "routes endpoint HTTP 500", {"routes": "http500"}),
    ("d06-routes-badschema", "routes answer with another schema", {"routes": "badschema"}),
    ("d07-eth-down", "Ethereum RPC port closed", {"ethdown": True}),
    ("d08-out-healthy", "--out file, healthy", {"out": True}),
    ("d09-out-bl1", "--out file, blacklisted", {"eth": {"isbl": ("word", 1)}, "out": True}),
    ("d10-up-notjson", "USDC paused() call gets a non-JSON body", {"eth": {"upause": ("body", "<html>")}}),
    ("d11-vpause-empty", "vault paused() answers 0x", {"eth": {"vpause": ("raw", "0x")}}),
]

HEAD_ORDER = ["bal", "tob", "vpause", "isbl(vault)", "upause"]
BASE_ORDER = HEAD_ORDER[:3]
FZ = "usdc_issuer_freeze"


def W(rc, failed="", refused="", n=None, freeze=None, out="-", base=False):
    order = BASE_ORDER if base else HEAD_ORDER
    n = len(order) if n is None else n
    if freeze is None:
        freeze = "absent" if base or rc == 4 else "0,0"
    return (f"rc={rc} failed={failed or '-'} refused={refused or '-'} err={'read_failed' if rc == 4 else '-'} "
            f"calls={','.join(order[:n]) or '-'} freeze={freeze} out={out}")


def B(rc, failed="", refused="", n=None, out="-"):
    return W(rc, failed, refused, n, out=out, base=True)


L = "usdc_exit_lane"
WANTS = {
    "a01-healthy": (W(0), B(0)),
    "a02-bl1": (W(2, FZ, freeze="1,0"), B(0)),
    "a03-up1": (W(2, FZ, freeze="0,1"), B(0)),
    "a04-bl1-up1": (W(2, FZ, freeze="1,1"), B(0)),
    **{k: (W(4, n=4), B(0)) for k in ["a05-bl-empty", "a06-bl-31bytes", "a07-bl-2", "a08-bl-2words",
                                       "a09-bl-revert", "a10-bl-null", "a11-bl-number", "a12-bl-0X",
                                       "a13-bl-max", "a14-bl-dirty", "a17-bl-nonhex", "a18-bl-http500",
                                       "a19-bl-notjson", "a20-bl-result-and-error"]},
    # GAP cases: int(x, 16) strips whitespace and accepts '_' between digits, so these malformed
    # 66-char answers are read as a boolean instead of exiting 4 (recorded as-is, see README).
    "a15-bl-space": (W(0, freeze="0,0"), B(0)),
    "a16-bl-underscore": (W(2, FZ, freeze="1,0"), B(0)),
    "a21-bl1-wrong-id": (W(2, FZ, freeze="1,0"), B(0)),
    **{k: (W(4), B(0)) for k in ["b01-up-empty", "b02-up-2", "b03-up-revert", "b04-up-31bytes",
                                  "b05-up-2words", "b06-up-null", "b07-up-http500", "d10-up-notjson"]},
    "c01-bl1-lane-missing": (W(2, FZ, L, freeze="1,0"), B(3, "", L)),
    "c02-lane-missing": (W(3, "", L), B(3, "", L)),
    "c03-bl1-vault-paused": (W(2, "vault_usdc_coverage," + FZ, freeze="1,0"), B(2, "vault_usdc_coverage")),
    "c04-bl1-routes-closed": (W(2, "route_redemption_lane," + FZ, freeze="1,0"), B(2, "route_redemption_lane")),
    "c05-bl1-lane-notlive": (W(2, L + "," + FZ, freeze="1,0"), B(2, L)),
    "c06-up1-uncovered": (W(2, "vault_usdc_coverage," + FZ, freeze="0,1"), B(2, "vault_usdc_coverage")),
    "c07-lane-notlive": (W(2, L), B(2, L)),
    "c08-bl-empty-routes-closed": (W(4, n=4), B(2, "route_redemption_lane")),
    "c09-bl-empty-lane-missing": (W(4, n=4), B(3, "", L)),
    "c10-config-usdc-bl1": (W(2, FZ, freeze="1,0"), B(0)),
    "c11-config-vault-mixedcase": (W(0), B(0)),
    "c12-up1-lane-missing": (W(2, FZ, L, freeze="0,1"), B(3, "", L)),
    "d01-bal-revert": (W(4, n=1), B(4, n=1)),
    "d02-tob-empty": (W(4, n=2), B(4, n=2)),
    "d03-vpause-revert": (W(4, n=3), B(4, n=3)),
    "d04-vpause-2": (W(0), B(0)),
    "d05-routes-500": (W(4, n=0), B(4, n=0)),
    "d06-routes-badschema": (W(4, n=0), B(4, n=0)),
    "d07-eth-down": (W(4, n=0), B(4, n=0)),
    "d08-out-healthy": (W(0, out="same"), B(0, out="same")),
    "d09-out-bl1": (W(2, FZ, freeze="1,0", out="same"), B(0, out="same")),
    "d11-vpause-empty": (W(4, n=3), B(4, n=3)),
}


class State:
    case = {}
    calls = []
    vault = VAULT
    usdc = USDC
    routes = None


def answer(spec):
    kind, val = spec
    if kind == "word":
        return 200, json.dumps({"jsonrpc": "2.0", "id": 1, "result": word(val)})
    if kind == "raw":
        return 200, json.dumps({"jsonrpc": "2.0", "id": 1, "result": val})
    if kind == "rpcerr":
        return 200, json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": 3, "message": val}})
    if kind == "json":
        return 200, json.dumps(val)
    if kind == "http":
        return val, "{}"
    return 200, val  # body


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        mode = State.case.get("routes", "open")
        if mode == "http500":
            return self.send(500, "{}")
        payload = json.loads(json.dumps(State.routes))
        if mode == "badschema":
            payload["schema"] = "postfiat.navcoin.routes.v0"
        for route in payload["routes"]:
            route["state"] = {"buy": True, "sell": mode != "closed", "state": "Open"}
            supply = (route.get("source") or {}).get("supply") or {}
            supply["settlement_reserve_atoms"] = "50000000"
        self.send(200, json.dumps(payload))

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        p = req["params"][0]
        to, data = p["to"], p["data"]
        sel = SEL.get(data[:10], "unknown")
        if sel == "paused":
            sel = ("vpause" if to.lower() == State.vault.lower()
                   else "upause" if to.lower() == State.usdc.lower() else "paused(other)")
        elif sel == "isbl":
            want = "0xfe575a87" + "0" * 24 + State.vault.lower()[2:]
            sel = ("isbl(vault)" if data == want else "isbl(vault,nonlower)" if data.lower() == want
                   else "isbl(other)")
            if to.lower() != State.usdc.lower():
                sel += "@not-usdc"
        elif sel == "bal" and to.lower() != State.usdc.lower():
            sel += "@not-usdc"
        elif sel == "tob" and to.lower() != State.vault.lower():
            sel += "@not-vault"
        State.calls.append(sel)
        role = sel.split("(")[0].split("@")[0] if sel.startswith("isbl") else sel
        spec = State.case.get("eth", {}).get(role, HEALTHY.get(role))
        if spec is None:
            return self.send(200, json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "unknown"}}))
        self.send(*answer(spec))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def label(rc, out, err, calls, outfile_same):
    failed = refused = "-"
    freeze = "absent"
    for line in out.splitlines():
        if line.startswith("VERDICT: buyer exit NOT VERIFIED; failed gates: "):
            rest = line.split("failed gates: ", 1)[1]
            failed = rest.split(";")[0].replace(", ", ",")
            if "operator input also missing for: " in rest:
                refused = rest.split("operator input also missing for: ", 1)[1].replace(", ", ",")
        elif line.startswith("VERDICT: REFUSED"):
            refused = line.split("missing for: ", 1)[1].split(";")[0].replace(", ", ",")
    if "\nVERDICT" in out:
        verdict = json.loads(out[:out.rindex("\nVERDICT")])
        g = verdict["gates"].get(FZ)
        if g:
            m = g["measured"]
            freeze = f"{int(m['vault_blacklisted'])},{int(m['usdc_paused'])}"
            if m["usdc_token"] != State.usdc or m["pfusdc_vault"] != State.vault:
                freeze += ",addr-mismatch"
    e = "read_failed" if "ERROR: read failed" in err else "-"
    return (f"rc={rc} failed={failed} refused={refused} err={e} calls={','.join(calls) or '-'} "
            f"freeze={freeze} out={outfile_same}")


def run(tree):
    tool = Path(tree).resolve() / "tools" / "nav-proof-watch"
    State.routes = json.loads((tool / "fixtures" / "routes-live-20261110T1950Z.json").read_text(encoding="utf-8"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for cid, desc, spec in CASES:
            State.case, State.calls = spec, []
            cfg = spec.get("config", {})
            State.vault = cfg.get("pfusdc_vault", VAULT)
            State.usdc = cfg.get("usdc_token", USDC)
            eth = f"http://127.0.0.1:{free_port() if spec.get('ethdown') else port}/eth"
            argv = [sys.executable, "-B", "-E", "-s", "exit_capacity.py",
                    "--routes-url", f"http://127.0.0.1:{port}/routes", "--eth-rpc", eth]
            lane = spec.get("lane", "live")
            if lane != "missing":
                lp = tmp / f"{cid}.lane.json"
                lp.write_text(json.dumps({"live_value_enabled": lane == "live", "operator_test_only": False,
                                          "observed_at_unix_ms": 1794340224000, "source": "harness synthetic"}))
                argv += ["--usdc-lane-status", str(lp)]
            if cfg:
                cp = tmp / f"{cid}.config.json"
                cp.write_text(json.dumps(cfg))
                argv += ["--config", str(cp)]
            op = tmp / f"{cid}.out.json"
            if spec.get("out"):
                argv += ["--out", str(op)]
            try:
                p = subprocess.run(argv, cwd=tool, capture_output=True, text=True, timeout=30)
                rc, out, err = p.returncode, p.stdout, p.stderr
            except subprocess.TimeoutExpired:
                rc, out, err = "timeout", "", ""
            same = "-"
            if spec.get("out"):
                try:
                    same = "same" if json.loads(op.read_text()) == json.loads(out[:out.rindex("\nVERDICT")]) else "differs"
                except (OSError, ValueError):
                    same = "missing"
            verdict_line = next((l for l in out.splitlines() if l.startswith("VERDICT")), "")
            print(json.dumps({"id": cid, "desc": desc, "label": label(rc, out, err, State.calls, same),
                              "verdict_line": verdict_line, "stderr": err.strip()[:300]}, sort_keys=True),
                  flush=True)
    srv.shutdown()


def compare(wants_path, base_path, head_path, merged_path):
    wants = {r["id"]: r for r in map(json.loads, open(wants_path, encoding="utf-8"))}
    got = {}
    for tree, path in (("base", base_path), ("head", head_path), ("merged", merged_path)):
        got[tree] = {r["id"]: r["label"] for r in map(json.loads, open(path, encoding="utf-8"))}
    fails = 0
    for cid, w in wants.items():
        for tree in ("base", "head", "merged"):
            want = w["base" if tree == "base" else "head"]
            have = got[tree].get(cid)
            ok = have == want
            fails += not ok
            print(f"CMP {'ok  ' if ok else 'FAIL'} {tree:6} {cid} | {have}" + ("" if ok else f" | WANT {want}"))
    extra = set().union(*[set(g) for g in got.values()]) - set(wants)
    fails += len(extra)
    print(f"COMPARE cases={len(wants)} trees=3 mismatches={fails}")
    return 1 if fails else 0


def main(argv):
    if argv[:1] == ["run"] and len(argv) == 2:
        run(argv[1])
        return 0
    if argv == ["wants"]:
        assert [c[0] for c in CASES] == list(WANTS) or set(c[0] for c in CASES) == set(WANTS), "wants/cases differ"
        for cid, desc, _ in CASES:
            h, b = WANTS[cid]
            print(json.dumps({"id": cid, "desc": desc, "head": h, "base": b}, sort_keys=True))
        return 0
    if argv[:1] == ["compare"] and len(argv) == 5:
        return compare(*argv[1:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
