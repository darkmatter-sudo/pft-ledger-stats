#!/usr/bin/env python3
"""Read every block of a finished validator-profile rehearsal through one tree's Python readers.

    readers_pr884.py read <tree> <postfiat-node binary> <node data dir> <label>   -> JSON lines on stdout
    readers_pr884.py compare <main.jsonl> <pr.jsonl>                            -> per-height table

`read` imports postfiat_rpc and scripts/validator-uptime-observer.py from <tree> (run it once with the base tree on
PYTHONPATH and once with the head tree) and answers every client call offline with
`<binary> rpc --data-dir <dir> --request-file <file>` against the stopped rehearsal node (no network, no keys).
For each height 1..tip it records the certificate form, the registry vote scheme and epoch, the SDK reader
(accepting_voters, with the header where the tree's signature takes it), the uptime observer's
all_certificate_voters, and once pq_wallet.snapshot at the private pool's finalized point.
`compare` prints the table and "READERS_RESULT heights=N pr_ok=A main_ok=B pr_errors=C"; exit 0 only if every
height is read by the PR tree with at least the block's quorum and the PR snapshot succeeds.
"""
import importlib.machinery
import importlib.util
import inspect
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def outcome(fn):
    try:
        value = fn()
        return {"ok": True, "count": len(value), "voters": sorted(value)}
    except Exception as e:  # reported verbatim in the table
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}


def read(tree, binary, data_dir, label):
    tree = Path(tree).resolve()
    from postfiat_rpc.client import PostFiatRpcClient
    from postfiat_rpc import compact_votes, pq_wallet
    assert Path(compact_votes.__file__).resolve().is_relative_to(tree), "PYTHONPATH must point at <tree>/python"

    class Offline(PostFiatRpcClient):
        def _send(self, request):
            with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
                json.dump(request, f)
                f.flush()
                r = subprocess.run([binary, "rpc", "--data-dir", data_dir, "--request-file", f.name],
                                   capture_output=True, text=True, timeout=120)
            try:
                return json.loads(r.stdout)
            except ValueError:
                raise RuntimeError(f"rpc rc={r.returncode}: {r.stderr[:200]}")

    client = Offline("127.0.0.1:9")
    path = tree / "scripts/validator-uptime-observer.py"
    loader = importlib.machinery.SourceFileLoader(f"observer_{label}", str(path))
    observer = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(observer)
    takes_header = "header" in inspect.signature(compact_votes.accepting_voters).parameters
    status = client.status()
    tip = status["block_height"]
    print(json.dumps({"label": label, "tree_has_block_voters": hasattr(compact_votes, "block_voters"),
                      "accepting_voters_takes_header": takes_header, "tip": tip,
                      "compact_vote_activation_height": status.get("compact_vote_activation_height")}))
    for height in range(1, tip + 1):
        [block] = client.blocks(from_height=height, limit=1)
        header = block["header"]
        cert = header["certificate"]
        registry = client.validators(height)
        form = "precommit" if "precommit" in cert else "vote_set" if "vote_set" in cert else "votes"
        args = (client, height, cert, header) if takes_header else (client, height, cert)
        sdk = outcome(lambda: compact_votes.accepting_voters(*args))
        compact = compact_votes.compact_at(status, height)
        obs = outcome(lambda: observer.all_certificate_voters(header, registry if compact else None))
        print(json.dumps({"height": height, "form": form, "scheme": registry.get("vote_scheme"),
                          "epoch": registry.get("epoch"), "quorum": cert.get("quorum"),
                          "validators": len(cert.get("validators", [])), "sdk": sdk, "observer": obs}))
    try:
        token, point = pq_wallet.snapshot(client)
        snap = {"ok": True, "height": point["height"], "pairs": point["pairs"], "assets": len(point["assets"])}
    except Exception as e:
        snap = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    print(json.dumps({"snapshot": snap}))


def cell(o):
    return f"{o['count']} voters" if o["ok"] else o["error"]


def compare(main_file, pr_file):
    main = [json.loads(line) for line in Path(main_file).read_text().splitlines()]
    pr = [json.loads(line) for line in Path(pr_file).read_text().splitlines()]
    print(f"main: {json.dumps(main[0])}")
    print(f"pr:   {json.dumps(pr[0])}")
    print("| height | certificate | vote scheme | epoch | quorum/n | main SDK reader | PR SDK reader "
          "| main observer | PR observer | PR voters == PR observer |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    rows_m = [r for r in main if "height" in r]
    rows_p = [r for r in pr if "height" in r]
    pr_ok = main_ok = pr_err = 0
    for m, p in zip(rows_m, rows_p, strict=True):
        assert m["height"] == p["height"] and m["form"] == p["form"] and m["scheme"] == p["scheme"]
        good = p["sdk"]["ok"] and p["sdk"]["count"] >= p["quorum"] and p["observer"]["ok"] \
            and set(p["sdk"]["voters"]) <= set(p["observer"]["voters"])
        pr_ok += good
        pr_err += not p["sdk"]["ok"]
        main_ok += m["sdk"]["ok"]
        same = "yes" if p["sdk"]["ok"] and p["observer"]["ok"] and p["sdk"]["voters"] == p["observer"]["voters"] \
            else "superset" if good else "NO"
        print(f"| {p['height']} | {p['form']} | {p['scheme']} | {p['epoch']} | {p['quorum']}/{p['validators']} "
              f"| {cell(m['sdk'])} | {cell(p['sdk'])} | {cell(m['observer'])} | {cell(p['observer'])} | {same} |")
    snap_m, snap_p = main[-1]["snapshot"], pr[-1]["snapshot"]
    print(f"pq_wallet.snapshot main: {json.dumps(snap_m)}")
    print(f"pq_wallet.snapshot PR:   {json.dumps(snap_p)}")
    print(f"READERS_RESULT heights={len(rows_p)} pr_ok={pr_ok} main_ok={main_ok} pr_errors={pr_err} "
          f"snapshot_main={'ok' if snap_m['ok'] else 'error'} snapshot_pr={'ok' if snap_p['ok'] else 'error'}")
    sys.exit(0 if rows_p and pr_ok == len(rows_p) and snap_p["ok"] else 1)


if __name__ == "__main__":
    if sys.argv[1:2] == ["read"] and len(sys.argv) == 6:
        read(*sys.argv[2:])
    elif sys.argv[1:2] == ["compare"] and len(sys.argv) == 4:
        compare(*sys.argv[2:])
    else:
        sys.exit(__doc__)
