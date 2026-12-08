#!/usr/bin/env python3
"""Build txsig/REPORT.md from one window run directory (no typed numbers: everything is read from
summary.json, ledgers.csv, controls.txt and SHA256SUMS of that run)."""

import argparse
import csv
import json
import os


def table(counter, head):
    rows = [f"| {head} | count |", "|---|---:|"]
    rows += [f"| {k} | {v} |" for k, v in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(rows) if counter else f"| {head} | count |\n|---|---:|\n| (none) | 0 |"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="txsig/data/window-N")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    run = a.run.rstrip("/")
    name = os.path.basename(run)
    with open(os.path.join(run, "summary.json")) as fh:
        s = json.load(fh)
    with open(os.path.join(run, "ledgers.csv")) as fh:
        led = {int(r["ledger_index"]): r for r in csv.DictReader(fh)}
    with open(os.path.join(run, "controls.txt")) as fh:
        ctl = fh.read().splitlines()
    with open(os.path.join(run, "SHA256SUMS")) as fh:
        sums = fh.read().strip()
    fails = s["fail"] + len(s["set_mismatch_ledgers"])
    controls = [x for x in ctl if x.startswith("CONTROL ")]
    out = [
        "# txsig: transaction signature, authorization and tx-ID verification",
        "",
        f"Run `{name}` over **{s['ledgers']} consecutive validated ledgers** "
        f"{s['first']}–{s['last']} of the Post Fiat testnet, read from our own node.",
        "",
        f"- First ledger {s['first']}: hash `{led[s['first']]['ledger_hash']}`",
        f"- Last ledger {s['last']}: hash `{led[s['last']]['ledger_hash']}`",
        f"- Consecutive: {s['consecutive']}; ledgers with transactions: {s['ledgers_with_txs']}; "
        f"reported-vs-recomputed tx-ID set mismatches: {len(s['set_mismatch_ledgers'])}",
        f"- RPC calls: {s.get('rpc_calls', 'n/a')}, retries: {s.get('rpc_retries', 'n/a')}",
        f"- Parent-state objects our node could not serve (`internal` = pruned state node) and read "
        f"from the public RPC at the same parent ledger hash: {s['state_fallback_entries']} "
        f"(ledgers: {', '.join(map(str, s['state_fallback_ledgers'])) or 'none'}; "
        f"public calls: {s.get('fallback_rpc_calls', 0)})",
        f"- `RequireFullyCanonicalSig` enabled at the parent ledger (recorded Amendments object): "
        f"{s['canonical_required_ledgers']} of {s['ledgers']} ledgers",
        "",
        "## Totals",
        "",
        "| measure | value |",
        "|---|---:|",
        f"| transactions | {s['txs']} |",
        f"| passed (signature + authorization + tx ID) | {s['pass']} |",
        f"| failed | {s['fail']} |",
        f"| signatures verified (single = 1, multi = one per signer) | {s['signatures_verified']} |",
        f"| secp256k1 signatures with low S | {s['secp256k1_low_s']} |",
        f"| non-canonical (high-S) secp256k1 signatures | {s['noncanonical_high_s']} |",
        f"| **fails** | **{fails}** |",
        "",
        "### By signing class",
        "",
        table(s["by_class"], "class"),
        "",
        "### By key type",
        "",
        table(s["by_key_type"], "key type"),
        "",
        "### Authorization (parent-ledger state)",
        "",
        table(s["by_auth"], "authorized by"),
        "",
        table(s["by_auth_state"], "state read from"),
        "",
        "### Transaction types",
        "",
        table(s["by_tx_type"], "type"),
        "",
        "## Failures",
        "",
    ]
    if s["failures"] or s["set_mismatch_ledgers"]:
        out += ["| ledger | hash | reasons |", "|---:|---|---|"]
        out += [f"| {f['ledger_index']} | `{f['hash']}` | {f['reasons']} |" for f in s["failures"]]
        out += [f"| {i} | (ledger) | tx_set mismatch |" for i in s["set_mismatch_ledgers"]]
    else:
        out.append("None: every transaction in the window passed every check (fails=0).")
    out += [
        "",
        "## Negative controls",
        "",
        "Real recorded transactions/state mutated one way at a time, plus postfiatd-signed "
        "transactions that its own authorization would refuse (standalone fixtures). Each must fail "
        "with exactly the expected reasons.",
        "",
        "| control | expected | got | result |",
        "|---|---|---|---|",
    ]
    for c in controls:
        parts = c.split(" ")
        res = parts[-1]
        exp = next(p for p in parts if p.startswith("expected="))[9:]
        got = next(p for p in parts if p.startswith("got="))[4:]
        cname = c[len("CONTROL ") : c.index(" expected=")]
        out.append(f"| {cname} | {exp} | {got} | {res} |")
    out += ["", f"`{[x for x in ctl if x.startswith('CONTROLS ')][-1]}`", ""]
    out += [
        "## Files of this run",
        "",
        f"`txsig/data/{name}/SHA256SUMS`:",
        "",
        "```",
        sums,
        "```",
        "",
    ]
    with open(a.out, "w") as fh:
        fh.write("\n".join(out))
    print(f"wrote {a.out}: txs={s['txs']} fails={fails} controls={len(controls)}")


if __name__ == "__main__":
    main()
