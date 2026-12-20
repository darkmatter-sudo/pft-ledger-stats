#!/usr/bin/env python3
"""Replay stand-in for scripts/testnet-rpc-doctor (harness.py copies it into a tree as that path).

Used only for the replay cases: report fields that the real doctor cannot be made to write (exact
offsets for the alert thresholds, malformed request times or latencies, reports without request
times). testnet-monitor-snapshot starts it as a real child process with the doctor's own argv; it
reads the JSON spec in $REPLAY_SPEC and writes, like the real doctor (testnet-rpc-doctor L452-L486
and L768-L795 at the PR head):
  <log-dir>/<label>/metrics.response.json   {"version", "id", "ok": true, "result": {"observed_unix_ms"}}
  <output>                                  the report: one endpoint per spec entry whose only method
                                            is the metrics call, with the fields the spec gives
Spec: {"endpoints": [{"label": L, "observed": V, "call": {field: value, ...}}, ...]}
  observed  the node clock in the answer; "__absent__" leaves the key out
  call      merged into {"method": "metrics", "ok": true, "response_file": ...}; "__absent__" drops a
            field, "__nan__" / "__inf__" become float NaN / Infinity (json writes them as NaN/Infinity)
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RPC_VERSION = "postfiat-local-rpc-v1"
SPECIAL = {"__nan__": float("nan"), "__inf__": float("inf")}


def flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def main(argv: list[str]) -> int:
    spec = json.loads(Path(os.environ["REPLAY_SPEC"]).read_text(encoding="utf-8"))
    output, log_dir = Path(flag(argv, "--output")), Path(flag(argv, "--log-dir"))
    endpoints = []
    for entry in spec["endpoints"]:
        label = entry["label"]
        edir = log_dir / label
        edir.mkdir(parents=True, exist_ok=True)
        result = {}
        if entry["observed"] != "__absent__":
            result["observed_unix_ms"] = entry["observed"]
        response = {"version": RPC_VERSION, "id": f"rpc-doctor-{label}-metrics", "ok": True, "result": result}
        rpath = edir / "metrics.response.json"
        rpath.write_text(json.dumps(response) + "\n", encoding="utf-8")
        call = {"method": "metrics", "ok": True, "response_file": rel(rpath)}
        for key, value in entry.get("call", {}).items():
            if value == "__absent__":
                call.pop(key, None)
            else:
                call[key] = SPECIAL.get(value, value) if isinstance(value, str) else value
        endpoints.append(
            {
                "summary": {
                    "label": label,
                    "ok": True,
                    "node_status": "running",
                    "chain_id": "pf-test",
                    "block_height": 7,
                    "validator_count": 6,
                },
                "methods": [call],
                "write_probe": {"ok": True, "posture": "read_only"},
            }
        )
    report = {
        "schema": "postfiat-testnet-rpc-doctor-v1",
        "endpoints": endpoints,
        "checks": {"doctor_ok": True, "chain_consistent": True, "registry_root_consistent": True},
        "doctor_ok": True,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"testnet_rpc_doctor={rel(output)}")
    print("testnet_rpc_doctor_status=passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
