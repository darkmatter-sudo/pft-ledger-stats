#!/usr/bin/env python3
"""Quote postfiatl1v2 code at a pinned commit for the three PR #917 premises.

Each fact locates its code by pattern (never by a hard-coded line number),
prints the lines with file:line, and classifies the premise FOUND / NOT FOUND
from required patterns. Usage: facts_main.py --repo CLONE --rev SHA
"""

import argparse
import re
import subprocess
import sys


def show(repo, rev, path):
    return subprocess.run(
        ["git", "-C", repo, "show", f"{rev}:{path}"], check=True, capture_output=True, text=True
    ).stdout.splitlines()


def block(lines, start_pat, after=0):
    """(first, last) 1-based lines of the brace block opened at start_pat."""
    for i, line in enumerate(lines):
        if re.search(start_pat, line):
            depth, opened = 0, False
            for j in range(i, len(lines)):
                depth += lines[j].count("{") - lines[j].count("}")
                opened = opened or "{" in lines[j]
                if opened and depth <= 0:
                    return i + 1, j + 1 + after
            return i + 1, len(lines)
    raise SystemExit(f"pattern not found: {start_pat}")


def grep(lines, pat, lo=1, hi=None):
    hi = hi or len(lines)
    return [n for n in range(lo, hi + 1) if re.search(pat, lines[n - 1])]


def quote(path, lines, nums, out):
    for n in nums:
        out.append(f"  {path}:{n}: {lines[n - 1].rstrip()}")


def premise(name, found, why, out):
    out.append(f"PREMISE {name}: {'FOUND' if found else 'NOT FOUND'} - {why}")


def test_lines(lines):
    """1-based line numbers inside #[cfg(test)] modules (interleaved or trailing).

    A #[cfg(test)] on a single fn or use is not a module and is not excluded."""
    out = set()
    for n in grep(lines, r"^\s*#\[cfg\(test\)\]"):
        j = n
        while j < len(lines) and re.match(r"^\s*#\[|^\s*$", lines[j]):
            j += 1
        if j < len(lines) and re.match(r"^\s*(pub(\([a-z]+\))? )?mod ", lines[j]):
            if lines[j].rstrip().endswith(";"):
                out.update(range(n, j + 2))
            else:
                first, last = block(lines[j:], r".")
                out.update(range(n, j + last + 1))
    return out


def code_grep(lines, pat, lo=1, hi=None):
    tests = test_lines(lines)
    return [n for n in grep(lines, pat, lo, hi) if n not in tests]


def facts(repo, rev):
    out = [f"REV {rev}"]

    # 1. Catch-up gated on the source tip's validator count.
    p = "crates/node/src/rpc_cli.rs"
    L = show(repo, rev, p)
    a, b = block(L, r"^fn validate_rpc_catch_up_domain\(")
    out.append(f"FACT 1a {p}:{a}-{b} validate_rpc_catch_up_domain")
    quote(p, L, range(a, b + 1), out)
    gate = grep(L, r"local\.validator_count != source\.validator_count", a, b)
    calls = code_grep(L, r"validate_rpc_catch_up_domain\(&local")
    out.append(f"FACT 1a callers (non-test) {p}: {','.join(map(str, calls))}")
    quote(p, L, calls, out)
    p2 = "crates/node/src/validator_catch_up.rs"
    C = show(repo, rev, p2)
    a2, b2 = block(C, r"^struct TransportCatchUpTip")
    out.append(f"FACT 1b {p2}:{a2}-{b2} TransportCatchUpTip (transport tip record)")
    quote(p2, C, range(a2, b2 + 1), out)
    tip_count = grep(C, r"validator_count", a2, b2)
    tmpl = grep(C, r"let mut status = source\.local_template\.clone\(\);")
    tmpl_src = grep(C, r"let local_template = status\(NodeOptions")
    out.append(f"FACT 1b {p2}: transport 'status' answer starts from the local template")
    quote(p2, C, tmpl + tmpl_src, out)
    premise(
        "catch-up peer-tip validator-count gating",
        bool(gate),
        f"{p}:{gate[0] if gate else '-'} rejects a source whose tip validator_count differs "
        f"(non-profile chains, or same height on profile chains); the transport tip record "
        f"carries {'a' if tip_count else 'no'} validator_count field, so transport-sourced "
        f"status reuses the local count ({p2}:{tmpl[0] if tmpl else '-'})",
        out,
    )

    # 2. topology_file read once at validator-loop startup.
    p = "crates/node/src/validator_loop.rs"
    V = show(repo, rev, p)
    reads = code_grep(V, r"read_topology_file\(")
    a, b = block(V, r"^pub\(crate\) fn run_validator_loop\(")
    starts = grep(V, r"PeerWorkers::start\(", a, b)
    peers = grep(V, r"let peers = active_transport_targets\(", a, b)
    passes = grep(V, r"drain_certified_send_pass\(", a, b)
    out.append(f"FACT 2 {p}: read_topology_file in non-test code at {','.join(map(str, reads))}; "
               f"run_validator_loop spans {a}-{b}")
    quote(p, V, reads + peers + starts, out)
    out.append(f"FACT 2 {p}: background certified-send maintenance passes the PATH, not the parsed topology")
    quote(p, V, [n for n in range(passes[0] - 2, passes[0] + 4)] if passes else [], out)
    q = "crates/node/src/certified_delivery_quorum.rs"
    Q = show(repo, rev, q)
    qreads = code_grep(Q, r"read_topology_file\(")
    da, db = block(Q, r"^pub\(super\) fn drain_certified_send_pass\(")
    ra, rb = block(Q, r"^fn read_certified_send_obligations\(")
    chain = (code_grep(Q, r"read_certified_send_obligations\(", da, db)
             + code_grep(Q, r"if !outbox_dir\.exists\(\)|read_topology_file\(", ra, rb))
    out.append(f"FACT 2 {q}: drain_certified_send_pass {da}-{db} -> read_certified_send_obligations "
               f"{ra}-{rb} -> read_topology_file (skipped when the outbox dir is absent); "
               f"all non-test reads: {','.join(map(str, qreads))}")
    quote(q, Q, [da] + chain, out)
    premise(
        "topology_file startup-only reading (validator loop / PeerWorkers)",
        len(reads) == 1 and bool(starts) and reads[0] < starts[0] and a <= reads[0] <= b,
        f"one read at {p}:{reads[0] if reads else '-'} inside run_validator_loop feeds "
        f"PeerWorkers::start at {p}:{starts[0] if starts else '-'}; exception: background "
        f"certified-send maintenance re-reads the file on each pass while its outbox dir exists "
        f"({q}:{','.join(map(str, [da] + chain))})",
        out,
    )

    # 3. Listener allow-list built only at startup.
    p = "crates/node/src/transport_runtime.rs"
    T = show(repo, rev, p)
    a, b = block(T, r"^pub\(super\) fn transport_validator_serve_inner\(")
    treads = grep(T, r"let topology = read_topology_file\(&topology_file\)\?;", a, b)
    allow = grep(T, r"let mut validators_by_address = BTreeMap::new\(\);|for peer in &topology\.peers|once per pass", a, b)
    out.append(f"FACT 3 {p}:{a}-{b} transport_validator_serve_inner (one serve pass)")
    quote(p, T, treads + allow, out)
    a3, b3 = block(V, r"^fn run_coordinated_loop_and_serve<")
    loop = grep(V, r"let serve_result = loop \{|let result = run_serve_pass\(", a3, b3)
    per_pass = grep(V, r"const DEFAULT_NODE_SERVE_CONNECTIONS_PER_PASS")
    out.append(f"FACT 3 {p.replace('transport_runtime', 'validator_loop')}: serve passes repeat on the same listener")
    quote("crates/node/src/validator_loop.rs", V, [per_pass[0] - 2, per_pass[0] - 1, per_pass[0]] + loop, out)
    premise(
        "listener allow-list startup-only construction",
        not (treads and loop),
        f"the serve pass re-reads topology_file ({p}:{treads[0] if treads else '-'}) and rebuilds "
        f"the per-peer address table from topology.peers at the start of EVERY pass; passes repeat "
        f"in a loop (crates/node/src/validator_loop.rs:{loop[0] if loop else '-'}) after "
        f"DEFAULT_NODE_SERVE_CONNECTIONS_PER_PASS connections (validator_loop.rs:{per_pass[0] if per_pass else '-'}), "
        f"so it is per-pass, not startup-only",
        out,
    )
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--rev", required=True)
    a = ap.parse_args(argv)
    rev = subprocess.run(["git", "-C", a.repo, "rev-parse", "--verify", a.rev + "^{commit}"],
                         check=True, capture_output=True, text=True).stdout.strip()
    print("\n".join(facts(a.repo, rev)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
