"""Drive collect() of benchmarks/live-network/run (postfiatl1v2 PR #771 review) through the PR's own
test fixture (ReaderTests in test_run.py), one tree at a time. Offline: subprocess.run and time are
patched by the fixture, no ssh, RPC or network is used.

Usage: python3 -I harness.py <tree> matrix|edges
  <tree> is an extracted postfiatl1v2 tree; test_run.py there loads the run script next to it.
  matrix: 120 cases (1 or 2 replicas x 5 states, validators up or all down, --max-replica-lag unset or 5)
  edges:  named edge cases run through the CLI main(); every stdout line is printed as-is
Prints one JSON line per case.
"""

import contextlib
import io
import itertools
import json
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

STATES = ("ready", "lagging", "nulllag", "down", "othergen")


def load(tree):
    mod = runpy.run_path(str(Path(tree) / "benchmarks/live-network/test_run.py"))
    return mod, mod["LAG_FIELD"]


def fixture(mod):
    case = mod["ReaderTests"]("test_status_and_replicas")
    case.setUp()
    return case


def set_state(case, lag_field, index, state):
    if state == "down":
        case.statuses[index] = None
        return
    status = case.statuses[index]
    status["node_role"] = "rpc_follower"
    if state == "ready":
        status.update({"replica_ready": True, lag_field: 0})
    elif state == "lagging":
        status.update({"replica_ready": False, lag_field: 7})
    elif state == "nulllag":
        status.update({"replica_ready": False, lag_field: None})
    elif state == "othergen":
        status.update({"replica_ready": True, lag_field: 0, "genesis_hash": "f" * 96})
    else:
        raise ValueError(state)


def run_case(case):
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            rows = case.collect()
        return rows, None, err.getvalue()
    except Exception as error:  # recorded, never hidden: the comparer counts these
        return None, f"{type(error).__name__}: {error}", err.getvalue()


def matrix(tree):
    mod, lag_field = load(tree)
    combos = [c for n in (1, 2) for c in itertools.product(STATES, repeat=n)]
    n = 0
    for validators in ("up", "down"):
        for max_lag in (None, 5):
            for combo in combos:
                case = fixture(mod)
                case.config["replicas"] = [mod["node"](6 + i) for i in range(len(combo))]
                for i, state in enumerate(combo):
                    set_state(case, lag_field, 6 + i, state)
                if validators == "down":
                    for i in range(6):
                        case.statuses[i] = None
                case.args.max_replica_lag = max_lag
                rows, exc, err = run_case(case)
                n += 1
                print(
                    json.dumps(
                        {
                            "case": n,
                            "replicas": list(combo),
                            "validators": validators,
                            "max_replica_lag": max_lag,
                            "exception": exc,
                            "rows": list(rows.values()) if rows else None,
                            "replica_lag": (rows or {}).get("replica-lag"),
                            "stderr": err.splitlines(),
                        },
                        sort_keys=True,
                    )
                )


EDGES = {
    # name: (replicas key value or MISSING, states, --max-replica-lag argv)
    "empty-replicas-list": ([], [], ["--max-replica-lag", "5"]),
    "missing-replicas-key": (None, [], ["--max-replica-lag", "5"]),
    "lag0-ready": ([6], ["ready"], ["--max-replica-lag", "5"]),
    "lag0-ready-max0": ([6], ["ready"], ["--max-replica-lag", "0"]),
    "lagging-max0": ([6], ["lagging"], ["--max-replica-lag", "0"]),
    "nulllag-unready-max0": ([6], ["nulllag"], ["--max-replica-lag", "0"]),
    "down-max0": ([6], ["down"], ["--max-replica-lag", "0"]),
    "nulllag-plus-ready-true": ([6], ["nulllag-ready"], ["--max-replica-lag", "5"]),
    "nulllag-plus-ready-true-nomax": ([6], ["nulllag-ready"], []),
    "ready-plus-nulllag-ready-true-max0": ([6, 7], ["ready", "nulllag-ready"], ["--max-replica-lag", "0"]),
}


def edges(tree):
    mod, lag_field = load(tree)
    for name, (replicas, states, extra) in EDGES.items():
        case = fixture(mod)
        if replicas is not None:
            case.config["replicas"] = [mod["node"](i) for i in replicas]
        for index, state in zip(replicas or [], states, strict=True):
            if state == "nulllag-ready":
                case.statuses[index].update(
                    {"node_role": "rpc_follower", "replica_ready": True, lag_field: None}
                )
            else:
                set_state(case, lag_field, index, state)
        argv = ["run", *case.argv, *extra]
        out, err = io.StringIO(), io.StringIO()
        exc = None
        try:
            with (
                patch("sys.argv", argv),
                patch("sys.stdin", io.StringIO(json.dumps(case.config))),
                patch("subprocess.run", case.fake_run),
                patch("time.time_ns", return_value=200000000000),
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(err),
            ):
                mod["READER"]["main"]()
        except BaseException as error:  # SystemExit from argparse included
            exc = f"{type(error).__name__}: {error}"
        print(
            json.dumps(
                {
                    "edge": name,
                    "argv_extra": extra,
                    "exception": exc,
                    "stdout_lines": out.getvalue().splitlines(),
                    "stderr": err.getvalue().splitlines(),
                },
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    tree, mode = sys.argv[1], sys.argv[2]
    {"matrix": matrix, "edges": edges}[mode](tree)
