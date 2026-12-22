"""Edge cases for postfiatl1v2 PR #840 (public payment memos left out of the RPC report sensitive scan).

Usage:
  harness.py scan <tree>            one JSON line per scan case: both entry points' real
                                    report_has_sensitive_text() loaded from <tree>
  harness.py e2e <tree> <outdir>    one JSON line per end-to-end case: the tree's real
                                    `python -m postfiat_rpc` and scripts/postfiat-rpc-account-tx
                                    run as child processes against a fake RPC node on 127.0.0.1
                                    (fixed clock, fixed port), reports kept in <outdir>
  harness.py grade <kind> <base.jsonl> <head.jsonl> <merged.jsonl> <red.jsonl>
                                    compares every row with its written want, prints one
                                    CASE line per case and "COMPARE <kind> cases=N fails=M"

Entry points: "cli" = python/postfiat_rpc/__main__.py, "acct" = scripts/postfiat-rpc-account-tx.
Trees: base = card base (main), head = PR head, merged = head merged onto main, red = head with the
two code files of the merge base (fix reverted). Stdlib only; no network beyond 127.0.0.1.
"""

from __future__ import annotations

import copy
import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ADDRESS = "pf" + "2" * 40
SENDER = "pf" + "1" * 40
PORT = 18840  # fixed so endpoint_hash is the same on every tree (each run has its own netns)
FIXED_UTC = "2026-12-22T00:00:00Z"


# ---------------------------------------------------------------- loading the tree's code


def load_entry_points(tree: Path) -> dict[str, Any]:
    sys.path.insert(0, str(tree / "python"))
    from postfiat_rpc import __main__ as cli  # noqa: PLC0415

    name = "pr840_account_tx"
    loader = importlib.machinery.SourceFileLoader(name, str(tree / "scripts" / "postfiat-rpc-account-tx"))
    spec = importlib.util.spec_from_loader(name, loader)
    acct = importlib.util.module_from_spec(spec)
    sys.modules[name] = acct  # the script's @dataclass looks its module up here
    loader.exec_module(acct)
    return {"cli": cli, "acct": acct}


# ---------------------------------------------------------------- report builders


def memo(text: str | None, *, hex_only: bool = False, **extra: str) -> dict[str, str]:
    entry = {"memo_type": "", "memo_format": "", "memo_data": (text or "").encode("utf-8").hex()}
    if text is not None and not hex_only:
        entry["memo_data_text"] = text
    entry.update(extra)
    return entry


def row(memos: Any = "absent", **extra: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "tx_id": "ab" * 24,
        "block_height": 3,
        "batch_kind": "transparent",
        "batch_id": "b3",
        "transaction_index": 0,
        "transaction_kind": "payment_v2",
        "from": SENDER,
        "to": ADDRESS,
        "amount": 10,
        "fee": 1,
        "sequence": 1,
        "accepted": True,
        "receipt_code": "accepted",
    }
    if memos != "absent":
        r["memos"] = memos
        r["memo_count"] = len(memos) if isinstance(memos, list) else 0
    r.update(extra)
    return r


def acct_report(rows: list[dict[str, Any]], *, error: Any = None, **endpoint_extra: Any) -> dict[str, Any]:
    endpoint = {
        "label": "validator-0",
        "endpoint_hash": "0" * 16,
        "address": ADDRESS,
        "ok": error is None,
        "error": error,
        "rows": rows,
    }
    endpoint.update(endpoint_extra)
    return {
        "schema": "postfiat-rpc-account-tx-pull-v1",
        "address": ADDRESS,
        "checks": {"sensitive_material_redacted": True},
        "endpoints": [endpoint],
    }


def cli_report(
    rows: list[dict[str, Any]], *, error: Any = None, method: str = "account_tx", **result_extra: Any
) -> dict[str, Any]:
    result = {"address": ADDRESS, "rows": rows}
    result.update(result_extra)
    return {
        "schema": "postfiat-rpc-query-v1",
        "method": method,
        "ok": error is None,
        "error": error,
        "checks": {},
        "result": result,
    }


def report(entry: str, rows: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    return acct_report(rows, **kw) if entry == "acct" else cli_report(rows, **kw)


IP_MEMO = "srv 10.0.0.1"
VERSION_MEMO = "order v1.4.2.0"
SECRET_MEMO = "secret santa gift"
BENIGN = "invoice 42"


def scan_cases() -> list[tuple[str, str, str, Any]]:
    """(id, entry, description, report-or-callable). Wants are in WANTS below."""
    cases: list[tuple[str, str, str, Any]] = []
    for e in ("acct", "cli"):
        cases += [
            (f"s01-{e}", e, "memo key absent, benign row", report(e, [row()])),
            (
                f"s02-{e}",
                e,
                "memo key absent, IPv4 in the error text",
                report(e, [row()], error="connect to 10.0.0.1:5005 refused"),
            ),
            (f"s03-{e}", e, "memos: null", report(e, [row(None)])),
            (f"s04-{e}", e, "memos: [] (empty list)", report(e, [row([])])),
            (f"s05-{e}", e, "one memo with empty strings", report(e, [row([memo("")])])),
            (f"s06-{e}", e, "IPv4-like memo text 'srv 10.0.0.1'", report(e, [row([memo(IP_MEMO)])])),
            (
                f"s07-{e}",
                e,
                "version-like memo text 'order v1.4.2.0'",
                report(e, [row([memo(VERSION_MEMO)])]),
            ),
            (f"s08-{e}", e, "word memo text 'secret santa gift'", report(e, [row([memo(SECRET_MEMO)])])),
            (
                f"s09-{e}",
                e,
                "IPv4 in memo_type_text and memo_format_text",
                report(
                    e, [row([memo(BENIGN, memo_type_text="10.0.0.2", memo_format_text="password/10.0.0.3")])]
                ),
            ),
            (
                f"s10-{e}",
                e,
                "hex-only memo (hex of 'srv 10.0.0.1 secret', no *_text)",
                report(e, [row([memo("srv 10.0.0.1 secret", hex_only=True)])]),
            ),
            (
                f"s11-{e}",
                e,
                "nested: memos in rows of 3 endpoints/windows + a memo object holding a nested list/dict",
                _nested(e),
            ),
            (
                f"s12-{e}",
                e,
                "error object (dict) with IPv4 outside memos + benign memo",
                report(e, [row([memo(BENIGN)])], error={"code": "io", "message": "connect 10.0.0.1 refused"}),
            ),
            (
                f"s13-{e}",
                e,
                "error-object-shaped entry INSIDE memos ({'error': '10.0.0.1 secret'})",
                report(e, [row([{"error": "10.0.0.1 secret", "code": "rpc_error"}])]),
            ),
            (f"s14-{e}", e, "large: 5000 rows x 4 memos x ~1 KiB text with IPv4", _large(e)),
            (f"s15-{e}", e, "large memos + one IPv4 in a non-memo row field (to)", _large(e, to="10.0.0.9")),
            (
                f"s16-{e}",
                e,
                "IPv4 memo + IPv4 in a non-memo row field (to)",
                report(e, [row([memo(IP_MEMO)], to="10.9.8.7")]),
            ),
            (f"s17-{e}", e, "IPv4 memo + IPv4 in an endpoint/result field", _field_ip(e)),
            (f"s18-{e}", e, "benign memo + sensitive KEY name (private_key) outside memos", _key_outside(e)),
            (
                f"s19-{e}",
                e,
                "sensitive KEY name inside a memo object ({'private_key': 'x'})",
                report(e, [row([memo(BENIGN, private_key="x")])]),
            ),
            (
                f"s20-{e}",
                e,
                "'secret' as a VALUE outside memos (error text)",
                report(e, [row([memo(BENIGN)])], error="secret file missing"),
            ),
            (f"s21-{e}", e, "key 'memos' used outside a row, holding an IPv4", _memos_key_elsewhere(e)),
            (
                f"s22-{e}",
                e,
                "loopback 127.0.0.1 memo (never sensitive)",
                report(e, [row([memo("rpc 127.0.0.1")])]),
            ),
            (
                f"s23-{e}",
                e,
                "two memos: benign + IPv4, plus a row without memos",
                report(e, [row([memo(BENIGN), memo(IP_MEMO)]), row()]),
            ),
        ]
    return cases


def _nested(e: str) -> dict[str, Any]:
    deep = memo(BENIGN)
    deep_obj: dict[str, Any] = dict(deep)
    deep_obj["extra"] = [{"note": "10.0.0.4"}, ["secret", {"x": "10.0.0.5"}]]
    rows = [row([memo(IP_MEMO)]), row([deep_obj])]
    if e == "acct":
        rep = acct_report(rows)
        for i in (1, 2):
            rep["endpoints"].append(
                {
                    "label": f"validator-{i}",
                    "ok": True,
                    "error": None,
                    "rows": [row([memo(f"host 10.1.{i}.1")])],
                }
            )
        return rep
    return cli_report(
        rows,
        windows=[{"from_height": 0, "rows": [row([memo("10.2.0.1")])]}],
        history={"rows": [row([memo(SECRET_MEMO)])]},
    )


def _large(e: str, **extra: Any) -> dict[str, Any]:
    text = ("payment ref 10.20.30.40 secret " * 34)[:1000]
    rows = [row([memo(text), memo(text), memo(text), memo(text)]) for _ in range(5000)]
    if extra:
        rows[2500].update(extra)
    return report(e, rows)


def _field_ip(e: str) -> dict[str, Any]:
    if e == "acct":
        return acct_report([row([memo(IP_MEMO)])], label="10.0.0.7")
    return cli_report([row([memo(IP_MEMO)])], node="10.0.0.7")


def _key_outside(e: str) -> dict[str, Any]:
    rep = report(e, [row([memo(BENIGN)])])
    target = rep["endpoints"][0] if e == "acct" else rep["result"]
    target["private_key"] = "redacted"
    return rep


def _memos_key_elsewhere(e: str) -> dict[str, Any]:
    rep = report(e, [row()])
    target = rep["endpoints"][0] if e == "acct" else rep
    target["memos"] = "fetched from 10.0.0.6"
    return rep


def run_scan(tree: Path) -> None:
    mods = load_entry_points(tree)
    for cid, entry, desc, rep in scan_cases():
        fn = mods[entry].report_has_sensitive_text
        before = json.dumps(rep, sort_keys=True)
        memo_ids = _memo_object_ids(rep)
        t0 = time.perf_counter()
        try:
            value: Any = fn(rep)
        except Exception as error:  # recorded, graded against the want
            value = f"raised {type(error).__name__}: {error}"
        secs = time.perf_counter() - t0
        after = json.dumps(rep, sort_keys=True)
        print(
            json.dumps(
                {
                    "kind": "scan",
                    "id": cid,
                    "entry": entry,
                    "desc": desc,
                    "sensitive": value,
                    "input_unchanged": before == after,
                    "memo_objects_same": memo_ids == _memo_object_ids(rep),
                    "input_bytes": len(before),
                    "secs": round(secs, 3),
                },
                sort_keys=True,
            ),
            flush=True,
        )


def _memo_object_ids(value: Any) -> list[int]:
    found: list[int] = []

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            for k, c in v.items():
                if k == "memos":
                    found.append(id(c))
                walk(c)
        elif isinstance(v, list):
            for c in v:
                walk(c)

    walk(value)
    return found


# ---------------------------------------------------------------- end to end (fake node)

RPC_VERSION = "postfiat-local-rpc-v1"


class FakeNode:
    """Newline-JSON RPC node on 127.0.0.1:PORT answering status, account_tx and tx."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[str] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", PORT))
        self.sock.listen(16)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                data = b""
                while not data.endswith(b"\n"):
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                req = json.loads(data)
                self.calls.append(req["method"])
                result = self._result(req["method"], req.get("params", {}))
                resp = {"version": RPC_VERSION, "id": req["id"], "ok": True, "result": result}
                conn.sendall(json.dumps(resp).encode("utf-8") + b"\n")

    def _result(self, method: str, params: dict[str, Any]) -> Any:
        if method == "status":
            return {
                "status": "running",
                "block_height": 5,
                "chain_id": "pr840-fake",
                "node_id": "fake-0",
                "protocol_version": 1,
            }
        if method == "account_tx":
            rows = copy.deepcopy(self.rows)
            return {
                "address": params["address"],
                "from_height": params.get("from_height"),
                "to_height": params.get("to_height"),
                "scan_limit": params["limit"],
                "row_count": len(rows),
                "truncated": False,
                "index_used": True,
                "scanned_block_count": 0,
                "archive_lookup_count": 0,
                "rows": rows,
            }
        if method == "tx":
            return {
                "tx_id": params["tx_id"],
                "status": "finalized",
                "block_height": 3,
                "transaction_rows": copy.deepcopy(self.rows),
            }
        raise ValueError(method)

    def close(self) -> None:
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes the accept() of the serving thread
        except OSError:
            pass
        self.sock.close()
        self.thread.join(timeout=5)


# The child process: the tree's real main() with utc_iso/utc_stamp fixed, so two trees' reports
# can be byte-compared.  Run as: python -c CHILD <tree> <cli|acct> <argv...>
CHILD = (
    r"""
import importlib.machinery, importlib.util, sys
from pathlib import Path
tree, entry, argv = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
sys.path.insert(0, str(tree / "python"))
if entry == "cli":
    from postfiat_rpc import __main__ as mod
else:
    loader = importlib.machinery.SourceFileLoader("acct", str(tree / "scripts" / "postfiat-rpc-account-tx"))
    spec = importlib.util.spec_from_loader("acct", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["acct"] = mod
    loader.exec_module(mod)
mod.utc_iso = lambda: "%s"
mod.utc_stamp = lambda: "20261222T000000Z"
sys.exit(mod.main(argv))
"""
    % FIXED_UTC
)

E2E_DATA = {  # distinct tx_id/index per row: the client keeps one row per identity
    "ip": [row([memo(IP_MEMO)]), row([memo(VERSION_MEMO)], tx_id="cd" * 24, transaction_index=1)],
    "secret": [row([memo(SECRET_MEMO)])],
    "benign": [row([memo(BENIGN), memo("", hex_only=True)])],
    "nomemo": [row(), row(None, tx_id="cd" * 24, transaction_index=1)],
}
E2E_RUNS = [  # (id, entry, method, data)
    ("e01", "acct", "-", "ip"),
    ("e02", "acct", "-", "secret"),
    ("e03", "acct", "-", "benign"),
    ("e04", "acct", "-", "nomemo"),
    ("e05", "cli", "account_tx", "ip"),
    ("e06", "cli", "account_tx", "secret"),
    ("e07", "cli", "account_tx", "benign"),
    ("e08", "cli", "account_tx", "nomemo"),
    ("e09", "cli", "account_tx_history", "ip"),
    ("e10", "cli", "account_tx_history", "secret"),
    ("e11", "cli", "account_tx_history", "benign"),
    ("e12", "cli", "account_tx_history", "nomemo"),
    ("e13", "cli", "tx", "ip"),
    ("e14", "cli", "tx", "secret"),
    ("e15", "cli", "tx", "benign"),
    ("e16", "cli", "tx", "nomemo"),
]


def report_memos(rep: dict[str, Any]) -> list[Any]:
    """Every `memos` value of every row of a written report, in order."""
    if "endpoints" in rep:
        rows = [r for e in rep["endpoints"] for r in (e.get("rows") or [])]
    else:
        res = rep.get("result") or {}
        rows = res.get("rows") or res.get("transaction_rows") or []
    return [r.get("memos", "absent") for r in rows]


def run_e2e(tree: Path, outdir: Path) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", TZ="UTC")
    for cid, entry, method, data in E2E_RUNS:
        node = FakeNode(E2E_DATA[data])
        out = outdir / f"{cid}.json"
        argv = ["--endpoint", f"validator-0=127.0.0.1:{PORT}", "--address", ADDRESS, "--output", str(out)]
        if entry == "cli":
            argv += ["--method", method]
            if method == "tx":
                argv = [a for a in argv if a not in ("--address", ADDRESS)] + ["--tx-id", "ab" * 24]
        try:
            proc = subprocess.run(
                [sys.executable, "-B", "-c", CHILD, str(tree), entry, *argv],
                cwd=tree,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
        finally:
            node.close()
        rep = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
        checks = rep.get("checks", {})
        server_memos = [r.get("memos", "absent") for r in E2E_DATA[data]]
        if entry == "cli" and method != "tx":
            # the client keeps str->str memo entries only, and None for a null list
            server_memos = [
                m
                if m == "absent"
                else (None if m is None else [{k: v for k, v in x.items() if isinstance(v, str)} for x in m])
                for m in server_memos
            ]
            server_memos = [None if m == "absent" else m for m in server_memos]
        elif entry == "acct":
            server_memos = [None if m == "absent" else m for m in server_memos]
        got_memos = report_memos(rep)
        print(
            json.dumps(
                {
                    "kind": "e2e",
                    "id": cid,
                    "entry": entry,
                    "method": method,
                    "data": data,
                    "exit": proc.returncode,
                    "stdout_passed": proc.stdout.strip().splitlines()[-1:] if proc.stdout else [],
                    "passed": rep.get("passed"),
                    "sensitive_material_redacted": rep.get(
                        "sensitive_material_redacted", checks.get("sensitive_material_redacted")
                    ),
                    "blocked_reason": rep.get("blocked_reason"),
                    "error": rep.get("error"),
                    "memos_in_report": got_memos,
                    "memos_equal_node": got_memos == server_memos,
                    "node_calls": node.calls,
                    "stderr_tail": proc.stderr.strip().splitlines()[-2:],
                    "report_sha256": _sha(out),
                },
                sort_keys=True,
            ),
            flush=True,
        )


def _sha(path: Path) -> str | None:
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


# ---------------------------------------------------------------- wants and grading

T, F = True, False
# scan wants: (base, head). merged must equal head, red must equal base.
SCAN_WANTS: dict[str, tuple[Any, Any, str]] = {
    "s01-acct": (F, F, "SAME"),
    "s01-cli": (F, F, "SAME"),
    "s02-acct": (T, T, "KEPT"),
    "s02-cli": (T, T, "KEPT"),
    "s03-acct": (F, F, "SAME"),
    "s03-cli": (F, F, "SAME"),
    "s04-acct": (F, F, "SAME"),
    "s04-cli": (F, F, "SAME"),
    "s05-acct": (F, F, "SAME"),
    "s05-cli": (F, F, "SAME"),
    "s06-acct": (T, F, "FIXED"),
    "s06-cli": (T, F, "FIXED"),
    "s07-acct": (T, F, "FIXED"),
    "s07-cli": (T, F, "FIXED"),
    # account-tx never scanned VALUES for words (key names only), so this memo passed on base too
    "s08-acct": (F, F, "SAME"),
    "s08-cli": (T, F, "FIXED"),
    "s09-acct": (T, F, "FIXED"),
    "s09-cli": (T, F, "FIXED"),
    "s10-acct": (F, F, "SAME"),
    "s10-cli": (F, F, "SAME"),
    "s11-acct": (T, F, "FIXED"),
    "s11-cli": (T, F, "FIXED"),
    "s12-acct": (T, T, "KEPT"),
    "s12-cli": (T, T, "KEPT"),
    "s13-acct": (T, F, "FIXED"),
    "s13-cli": (T, F, "FIXED"),
    "s14-acct": (T, F, "FIXED"),
    "s14-cli": (T, F, "FIXED"),
    "s15-acct": (T, T, "KEPT"),
    "s15-cli": (T, T, "KEPT"),
    "s16-acct": (T, T, "KEPT"),
    "s16-cli": (T, T, "KEPT"),
    "s17-acct": (T, T, "KEPT"),
    "s17-cli": (T, T, "KEPT"),
    "s18-acct": (T, T, "KEPT"),
    "s18-cli": (T, T, "KEPT"),
    # key names inside memos: account-tx walks the UNSTRIPPED report for key names, the CLI does not
    "s19-acct": (T, T, "KEPT"),
    "s19-cli": (T, F, "NOTE"),
    "s20-acct": (F, F, "SAME"),
    "s20-cli": (T, T, "KEPT"),
    # the strip is by key name at any depth, not only inside rows
    "s21-acct": (T, F, "NOTE"),
    "s21-cli": (T, F, "NOTE"),
    "s22-acct": (F, F, "SAME"),
    "s22-cli": (F, F, "SAME"),
    "s23-acct": (T, F, "FIXED"),
    "s23-cli": (T, F, "FIXED"),
}
# e2e wants: (base passed, head passed, tag); every run must also keep the node's memos unchanged.
E2E_WANTS: dict[str, tuple[Any, Any, str]] = {
    "e01": (F, T, "FIXED"),
    "e02": (T, T, "SAME"),
    "e03": (T, T, "SAME"),
    "e04": (T, T, "SAME"),
    "e05": (F, T, "FIXED"),
    "e06": (F, T, "FIXED"),
    "e07": (T, T, "SAME"),
    "e08": (T, T, "SAME"),
    "e09": (F, T, "FIXED"),
    "e10": (F, T, "FIXED"),
    "e11": (T, T, "SAME"),
    "e12": (T, T, "SAME"),
    "e13": (F, T, "FIXED"),
    "e14": (F, T, "FIXED"),
    "e15": (T, T, "SAME"),
    "e16": (T, T, "SAME"),
}


VERDICT_PATHS = {
    "passed",
    "sensitive_material_redacted",
    "checks.sensitive_material_redacted",
    "blocked_reason",
    "error",
}


def diff_paths(a: Path, b: Path) -> list[str]:
    """Dotted JSON paths whose values differ between two written reports."""
    out: list[str] = []

    def walk(x: Any, y: Any, path: str) -> None:
        if isinstance(x, dict) and isinstance(y, dict):
            for k in sorted(set(x) | set(y)):
                walk(x.get(k, "<absent>"), y.get(k, "<absent>"), f"{path}.{k}" if path else k)
        elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
            for i, (xi, yi) in enumerate(zip(x, y, strict=True)):
                walk(xi, yi, f"{path}[{i}]")
        elif x != y:
            out.append(path)

    if not (a.exists() and b.exists()):
        return ["<missing report>"]
    walk(json.loads(a.read_text(encoding="utf-8")), json.loads(b.read_text(encoding="utf-8")), "")
    return out


def grade(kind: str, files: list[str]) -> int:
    trees = ["base", "head", "merged", "red"]
    # e2e reports live next to each jsonl: <tree>.e2e.jsonl -> out-<tree>/
    outdirs = {t: str(Path(f).parent / f"out-{t}") for t, f in zip(trees, files, strict=True)}
    rows = {
        t: {r["id"]: r for r in map(json.loads, Path(f).read_text(encoding="utf-8").splitlines())}
        for t, f in zip(trees, files, strict=True)
    }
    wants = SCAN_WANTS if kind == "scan" else E2E_WANTS
    fails = 0
    tags: dict[str, int] = {}
    for cid, (want_base, want_head, tag) in wants.items():
        want = {"base": want_base, "head": want_head, "merged": want_head, "red": want_base}
        field = "sensitive" if kind == "scan" else "passed"
        got = {t: rows[t].get(cid, {}).get(field, "missing") for t in trees}
        bad = [t for t in trees if got[t] != want[t]]
        extra = []
        for t in trees:
            r = rows[t].get(cid, {})
            if kind == "scan" and not (r.get("input_unchanged") and r.get("memo_objects_same")):
                bad.append(f"{t}:input-mutated")
            if kind == "e2e":
                if not r.get("memos_equal_node"):
                    bad.append(f"{t}:memos-changed")
                if r.get("exit") != (0 if want[t] else 1):
                    bad.append(f"{t}:exit={r.get('exit')}")
                # byte compare against base: identical report bytes when the verdict is the same,
                # else the only differing JSON paths are the verdict fields
                if t != "base":
                    same_sha = r.get("report_sha256") == rows["base"].get(cid, {}).get("report_sha256")
                    if want[t] == want["base"] and not same_sha:
                        bad.append(f"{t}:bytes-differ")
                    if want[t] != want["base"]:
                        paths = diff_paths(
                            Path(outdirs[t]) / f"{cid}.json", Path(outdirs["base"]) / f"{cid}.json"
                        )
                        if not paths or not set(paths) <= VERDICT_PATHS:
                            bad.append(f"{t}:diff={paths}")
        b, h = rows["base"].get(cid, {}), rows["head"].get(cid, {})
        if kind == "scan":
            extra.append("secs base=%s head=%s" % (b.get("secs"), h.get("secs")))
        else:
            extra.append("exit base=%s head=%s" % (b.get("exit"), h.get("exit")))
            if want_base == want_head:
                extra.append(
                    "bytes=%s"
                    % (
                        "identical(4)"
                        if len({rows[t].get(cid, {}).get("report_sha256") for t in trees}) == 1
                        else "DIFFER"
                    )
                )
            else:
                extra.append(
                    "diff_vs_base="
                    + ",".join(
                        diff_paths(
                            Path(outdirs["head"]) / f"{cid}.json", Path(outdirs["base"]) / f"{cid}.json"
                        )
                    )
                )
        tags[tag] = tags.get(tag, 0) + 1
        fails += bool(bad)
        print(
            "CASE %-9s %-5s %-6s base=%-5s head=%-5s merged=%-5s red=%-5s %s %s"
            % (
                cid,
                "ok" if not bad else "FAIL",
                tag,
                got["base"],
                got["head"],
                got["merged"],
                got["red"],
                " ".join(extra),
                ("BAD " + ",".join(bad)) if bad else "",
            )
        )
    missing = [t for t in trees if set(rows[t]) != set(wants)]
    if missing:
        print("CASE set mismatch in:", ",".join(missing))
        fails += 1
    print("TAGS " + " ".join(f"{k}={v}" for k, v in sorted(tags.items())))
    print(f"COMPARE {kind} cases={len(wants)} fails={fails}")
    return 1 if fails else 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["scan"] and len(argv) == 2:
        run_scan(Path(argv[1]).resolve())
        return 0
    if argv[:1] == ["e2e"] and len(argv) == 3:
        run_e2e(Path(argv[1]).resolve(), Path(argv[2]).resolve())
        return 0
    if argv[:1] == ["grade"] and len(argv) == 6 and argv[1] in ("scan", "e2e"):
        return grade(argv[1], argv[2:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
