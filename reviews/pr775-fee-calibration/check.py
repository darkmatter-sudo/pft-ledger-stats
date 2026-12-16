#!/usr/bin/env python3
"""Offline, stdlib-only re-derivation of the postfiatl1v2 PR #775 fee calibration (fee-schedule-v1).

Usage: check.py <tree>
  <tree>  directory holding the PR files at their repository paths (a checkout or a `git archive`).

Reads only committed files: the provisional benchmark JSONL (13 fixtures), the #767 / #756 JSONL
anchors, measure.rs, the measurement report, the specification, the Rust constants and fee code,
and the Lean schedule. Nothing is built, run or timed.

Output, one line per check:
  STRUCT  <fixture> <what> ok|FAIL                 JSONL shape, counts, sortedness
  DEF     <what> <file:line> ok|FAIL                percentile definition
  PCT     <fixture> <field> ... MATCH|MISMATCH       52 recomputed p50/p95 values
  FLOOR   <fixture> <column> ... MATCH|MISMATCH      fee floors / units from the Section 4.2 formulas
  CLAIM   <id> <file:line> stated=.. derived=.. MATCH|MISMATCH|NOT-DERIVABLE
  CONST   <name> spec=..@L rust=..@L lean=..@L MATCH|MISMATCH
  STATEB  <family> spec=..@L rust=..@L lean=..@L MATCH|MISMATCH
Ends with "RESULT checks=N match=M mismatch=X not_derivable=K struct_fail=F"; exit 0 only if X = F = 0.
"""
import json
import math
import re
import sys
from pathlib import Path

JSONL = "benchmarks/fee-sizing/provisional-shapes-20261215.jsonl"
J767 = "benchmarks/fee-sizing/processor-time-20261215.jsonl"
J756 = "benchmarks/fee-sizing/baseline-20261215.jsonl"
MEAS = "benchmarks/fee-sizing/measure.rs"
DOC = "docs/status/fee-schedule-v1-provisional-measurements-20261215.md"
SPEC = "docs/specs/fee-schedule-v1.md"
RCONST = "crates/types/src/core_chain.rs"
RFEE = "crates/execution/src/fee_schedule_v1.rs"
LTYPES = "formal/lean/fee-schedule-v1/FeeScheduleV1/Types.lean"
LSCHED = "formal/lean/fee-schedule-v1/FeeScheduleV1/Schedule.lean"
LSAFE = "formal/lean/fee-schedule-v1/FeeScheduleV1/Safety.lean"

# JSONL family -> (measurement-report row label, metrics). Vote / action / proof counts are the ones the
# report labels and Safety.lean v1_calibrated_fixtures (L377-393) use; payloads come from the JSONL.
FIXTURES = [
    ("transparent", "Plain transfer", dict(fam="transparentTransfer")),
    ("fastpay_certificate", "Legacy cert 5/6", dict(fam="fastPayCert", votes=5, ins=1, outs=1, pruned=True)),
    ("fastpay_unwrap", "Legacy unwrap 5/6", dict(fam="fastPayUnwrap", votes=5, ins=1, pruned=True)),
    ("fastpay_certificate_compact_5", "Active cert 5/6", dict(fam="fastPayCert", votes=5, ins=1, outs=1, pruned=True)),
    ("fastpay_unwrap_compact_5", "Active unwrap 5/6", dict(fam="fastPayUnwrap", votes=5, ins=1, pruned=True)),
    ("fastpay_certificate_compact_17", "Active cert 17/25", dict(fam="fastPayCert", votes=17, ins=1, outs=1, pruned=True)),
    ("fastpay_unwrap_compact_17", "Active unwrap 17/25", dict(fam="fastPayUnwrap", votes=17, ins=1, pruned=True)),
    ("orchard_1", "Native 1", dict(fam="orchardNative", acts=1, proofs=1)),
    ("orchard", "Native 2", dict(fam="orchardNative", acts=2, proofs=1)),
    ("orchard_8", "Native 8", dict(fam="orchardNative", acts=8, proofs=1)),
    ("pq_binius_payment", "PQ internal", dict(fam="pqBiniusShielded", proofs=1)),
    ("asset_orchard_primary_issue", "Private issue", dict(fam="assetOrchardPrivatePrimary", proofs=2)),
    ("asset_orchard_primary_redeem", "Private redeem", dict(fam="assetOrchardPrivatePrimary", proofs=2)),
]
KEYS = {"cpu_p50_ms", "cpu_p95_ms", "cpu_sorted_ns", "current_min_fee_atoms", "family", "p50_ms", "p95_ms",
        "payload_bytes", "samples", "sorted_ns", "state_delta_bytes", "warmup"}
# The original 15 December proposal differs from v1 only in these fields (report L58 "16 atoms per vote
# in place of 10", L75 new 14,000 bundle minimum, L96-97 "up from 76,000 and 2,000" for the pair).
ORIGINAL = {"fastPayVoteVerifyFee": 10, "orchardBundleProofMinFee": 0, "assetOrchardProofFee": 38000}

stats = {"checks": 0, "match": 0, "mismatch": 0, "nd": 0, "fail": 0}
TREE = None
_lines = {}


def lines(rel):
    if rel not in _lines:
        _lines[rel] = (TREE / rel).read_text(encoding="utf-8").split("\n")
    return _lines[rel]


def find(rel, needle, start=1):
    """1-based number of the first line at or after `start` containing `needle`, else None."""
    for i, line in enumerate(lines(rel)[start - 1:], start):
        if needle in line:
            return i
    return None


def text_at(rel, ln, n=3):
    """Lines ln..ln+n-1 joined by spaces (report prose wraps at ~75 columns)."""
    return " ".join(x.strip() for x in lines(rel)[ln - 1:ln - 1 + n])


def emit(kind, text, ok):
    stats["checks"] += 1
    if kind in ("STRUCT", "DEF"):
        verdict = "ok" if ok else "FAIL"
        stats["match" if ok else "fail"] += 1
    elif ok is None:
        verdict = "NOT-DERIVABLE"
        stats["nd"] += 1
    else:
        verdict = "MATCH" if ok else "MISMATCH"
        stats["match" if ok else "mismatch"] += 1
    print(f"{kind:<6} {text} {verdict}")


def num(s):
    """'11,022' / '+49,436' / '1,481.52' / '`4_500`' -> int or float."""
    s = s.strip().strip("`*").replace(",", "").replace("_", "").replace("×", "").strip()
    return float(s) if "." in s else int(s)


def near(stated, derived, places):
    return abs(stated - derived) <= 0.5 * 10 ** -places + 1e-9


def ceil_div(n, q):
    return 0 if n == 0 or q == 0 else (n + q - 1) // q


# ---------------------------------------------------------------- Lean model (Schedule.lean L22-88, L114-122)
def parse_lean_params():
    start = find(LTYPES, "def v1Params : FeeParams")
    params, where = {}, {}
    for i in range(start + 1, start + 40):
        m = re.match(r"\s*[{,]\s*(\w+) := (\d+)\s*$", lines(LTYPES)[i - 1])
        if m:
            params[m.group(1)], where[m.group(1)] = int(m.group(2)), i
        elif "}" in lines(LTYPES)[i - 1] or lines(LTYPES)[i - 1].strip() == "":
            break
    return params, where


def parse_lean_state_bytes():
    start = find(LSCHED, "def canonicalStateBytes")
    out = {}
    for i in range(start + 1, start + 25):
        line = lines(LSCHED)[i - 1]
        m = re.match(r"\s*\| \.(\w+) => (.*)$", line)
        if not m:
            if line.strip() == "" or line.startswith("def") or line.startswith("/--"):
                break
            continue
        rhs = m.group(2)
        n = re.findall(r"\d+", rhs)
        out[m.group(1)] = (int(n[0]) if "if" not in rhs else 256, i, rhs.strip())
    return out


def state_bytes(m, sb):
    fam = m["fam"]
    base = sb[fam][0]
    if fam == "transparentTransfer":
        return 256 if m.get("new") else 0
    if fam == "orchardNative":
        return base * max(1, m.get("acts", 0))
    if fam in ("sp1Groth16Asset",):
        return base * max(1, m.get("proofs", 0))
    return base


def minimum_fee(p, m, sb):
    b = ceil_div(m["payload"], p["payloadByteQuantum"])
    s = ceil_div(state_bytes(m, sb), p["stateByteQuantum"])
    fam = m["fam"]
    votes, ins, outs = m.get("votes", 0), m.get("ins", 0), m.get("outs", 0)
    if fam == "transparentTransfer":
        return max(p["baseTxFee"], b + p["mlDsa65VerifyFee"] + s), [b, s]
    if fam in ("fastPayCert", "fastPayUnwrap"):
        fp_state = p["fastPayPrunableStateFee"] if m.get("pruned") else s
        new = max(outs - ins, 0) if fam == "fastPayCert" else 0
        terms = [p["fastPayBaseFee"], b, p["fastPayVoteVerifyFee"] * votes, p["fastPayInputFee"] * ins]
        if new:
            terms.append(p["fastPayNewObjectFee"] * new)
        terms.append(fp_state)
        return sum(terms), terms
    if fam == "orchardNative":
        proof = max(p["orchardActionProofFee"] * m["acts"], p["orchardBundleProofMinFee"])
        return b + proof + s, [b, proof, s]
    if fam == "assetOrchardPrivatePrimary":
        proof = p["assetOrchardProofFee"] * max(2, m.get("proofs", 0))
        return b + proof + s, [b, proof, s]
    if fam == "pqBiniusShielded":
        proof = ceil_div(p["pqBiniusProofFee"] * max(10000, 10000), 10000)
        return proof + b + s, [b, proof, s]
    raise ValueError(fam)


def proof_units(p, m):
    fam = m["fam"]
    if fam == "orchardNative":
        return max(p["orchardActionProofUnits"] * m["acts"], p["orchardBundleProofMinUnits"])
    if fam == "assetOrchardPrivatePrimary":
        return p["assetOrchardProofUnits"] * max(2, m.get("proofs", 0))
    if fam == "pqBiniusShielded":
        return p["pqBiniusProofUnits"] * max(1, m.get("proofs", 0))
    return 0


# ---------------------------------------------------------------- sections
def load_jsonl(rel):
    rows = {}
    for i, line in enumerate(lines(rel), 1):
        if line.strip():
            r = json.loads(line)
            rows[r["family"]] = (r, i)
    return rows


def section_struct(rows):
    print("## A. JSONL structure (%s)" % JSONL)
    emit("STRUCT", "all %d rows: 13 rows, 13 distinct families" % len(rows), len(rows) == 13 and
         len(lines(JSONL)) - (1 if lines(JSONL)[-1] == "" else 0) == 13)
    emit("STRUCT", "fixture set = report/spec fixture set", set(rows) == {f for f, _, _ in FIXTURES})
    total = 0
    for fam, (r, ln) in sorted(rows.items(), key=lambda kv: kv[1][1]):
        tag = f"{fam} {JSONL.rsplit('/', 1)[1]}:{ln}"
        emit("STRUCT", f"{tag} keys = 12 expected keys", set(r) == KEYS)
        emit("STRUCT", f"{tag} warmup=3 samples=40", r.get("warmup") == 3 and r.get("samples") == 40)
        for key in ("sorted_ns", "cpu_sorted_ns"):
            a = r.get(key, [])
            ok_n = len(a) == r.get("samples") and all(isinstance(x, int) and x > 0 for x in a)
            emit("STRUCT", f"{tag} {key}: {len(a)} positive integers = samples", ok_n)
            bad = [i for i in range(1, len(a)) if a[i] < a[i - 1]]
            emit("STRUCT", f"{tag} {key} non-decreasing (first break at index {bad[0] if bad else '-'})", not bad)
        total += len(r.get("sorted_ns", []))
    return total


def section_def():
    print("## B. percentile definition")
    ok = True
    ln_s = find(MEAS, "const SAMPLES: usize =")
    samples = int(re.search(r"= (\d+);", lines(MEAS)[ln_s - 1]).group(1)) if ln_s else None
    emit("DEF", f"SAMPLES = {samples} ({MEAS}:{ln_s})", samples == 40)
    ln_f = find(MEAS, "let ms = |ns: &[u128], percent: usize|")
    formula = "ns[(percent * SAMPLES).div_ceil(100) - 1] as f64 / 1e6"
    good = bool(ln_f) and formula in lines(MEAS)[ln_f - 1]
    emit("DEF", f"nearest-rank index ceil(percent*SAMPLES/100)-1, value ns/1e6 ({MEAS}:{ln_f})", good)
    ok &= good and samples == 40
    ranks = {p: math.ceil(p * (samples or 40) / 100) for p in (50, 95)}
    for rel, needle in ((DOC, "Ranks 20 and 38 are sorted independently"), (SPEC, "p50 = sample 20, p95 = sample 38")):
        ln = find(rel, needle)
        emit("DEF", f"stated ranks 20/38 = derived {ranks[50]}/{ranks[95]} ({rel}:{ln})",
             bool(ln) and ranks == {50: 20, 95: 38})
    for p in (50, 95):  # the sorted index the checker uses comes from the cited formula, not a constant
        ln_p = find(MEAS, f'ms(&samples, {p})')
        emit("DEF", f"p{p} uses ms(&samples, {p}) and ms(&cpu_samples, {p}) ({MEAS}:{ln_p}, "
             f"{find(MEAS, f'ms(&cpu_samples, {p})')})", bool(ln_p) and bool(find(MEAS, f"ms(&cpu_samples, {p})")))
    return {p: ceil_div(p * (samples or 40), 100) - 1 if ok else None for p in (50, 95)}


def section_pct(rows, idx):
    print("## C. recomputed percentiles (52 values)")
    for fam, _, _ in FIXTURES:
        r, ln = rows[fam]
        for arr, field in (("sorted_ns", "p50_ms"), ("sorted_ns", "p95_ms"),
                           ("cpu_sorted_ns", "cpu_p50_ms"), ("cpu_sorted_ns", "cpu_p95_ms")):
            p = 50 if "50" in field else 95
            i = idx[p]
            a = r[arr]
            if i is None or i >= len(a):
                emit("PCT", f"{fam} {field} index unavailable", False)
                continue
            derived = a[i] / 1e6
            emit("PCT", f"{fam} {field} {arr}[{i}]={a[i]} -> {derived!r} reported={r[field]!r} (jsonl:{ln})",
                 derived == r[field])


def doc_table():
    """Measurement report table rows keyed by label -> (cells, line)."""
    start = find(DOC, "| Fixture | Payload B |")
    out = {}
    for i in range(start + 2, start + 40):
        line = lines(DOC)[i - 1]
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        out[cells[0]] = (cells, i)
    return out


def section_floors(rows, p, sb):
    print("## D. measurement-report table vs JSONL and the Section 4.2 formulas (%s)" % DOC)
    table = doc_table()
    emit("STRUCT", f"report table has 13 fixture rows ({DOC}:{find(DOC, '| Fixture | Payload B |')})",
         set(table) == {lab for _, lab, _ in FIXTURES})
    porig = dict(p, **ORIGINAL)
    results = {}
    for fam, label, met in FIXTURES:
        r, _ = rows[fam]
        if label not in table:
            emit("FLOOR", f"{fam} row '{label}' missing", False)
            continue
        c, ln = table[label]
        at = f"{DOC}:{ln}"
        m = dict(met, payload=r["payload_bytes"])
        v1, terms = minimum_fee(p, m, sb)
        orig, _ = minimum_fee(porig, m, sb)
        results[fam] = (v1, terms, proof_units(p, m), m, orig)
        emit("FLOOR", f"{fam} payload stated={c[1]} jsonl={r['payload_bytes']} ({at})", num(c[1]) == r["payload_bytes"])
        emit("FLOOR", f"{fam} stateDelta stated={c[2]} jsonl={r['state_delta_bytes']} ({at})",
             num(c[2]) == r["state_delta_bytes"])
        for col, (a, b) in ((3, ("cpu_p50_ms", "cpu_p95_ms")), (4, ("p50_ms", "p95_ms"))):
            s50, s95 = (num(x) for x in c[col].split("/"))
            emit("FLOOR", f"{fam} {a}/{b} stated={c[col]} jsonl={r[a]}/{r[b]} ({at})",
                 near(s50, r[a], 6) and near(s95, r[b], 6))
        emit("FLOOR", f"{fam} baseline floor stated={c[5]} jsonl current_min_fee_atoms={r['current_min_fee_atoms']} ({at})",
             num(c[5]) == r["current_min_fee_atoms"])
        emit("FLOOR", f"{fam} original proposal stated={c[6]} derived={orig} (v1 with {ORIGINAL}) ({at})",
             num(c[6]) == orig)
        emit("FLOOR", f"{fam} calibrated v1 stated={c[7]} derived={v1} = {' + '.join(map(str, terms))} ({at})",
             num(c[7]) == v1)
    return results


def section_spec_tables(rows, p, sb, res):
    print("## E. specification floor tables (%s)" % SPEC)
    # follow-up fixture table (Section 4.3, "Follow-up fixtures")
    shape = {"Active FastPay cert, 5 votes": ["fastpay_certificate_compact_5"],
             "Active FastPay unwrap, 5 votes": ["fastpay_unwrap_compact_5"],
             "FastPay cert, 17 votes": ["fastpay_certificate_compact_17"],
             "FastPay unwrap, 17 votes": ["fastpay_unwrap_compact_17"],
             "Native Orchard, 1 action": ["orchard_1"], "Native Orchard, 2 actions": ["orchard"],
             "Native Orchard, 8 actions": ["orchard_8"],
             "Private primary issue or redeem": ["asset_orchard_primary_issue", "asset_orchard_primary_redeem"],
             "Internal PQ Binius": ["pq_binius_payment"]}
    start = find(SPEC, "| Shape | Calculation in atoms | Floor | Units |")
    seen = set()
    for i in range(start + 2, start + 20):
        line = lines(SPEC)[i - 1]
        if not line.startswith("|"):
            break
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        seen.add(c[0])
        terms = [num(t) for t in c[1].strip("`").split("+")]
        for fam in shape.get(c[0], []):
            v1, dterms, units, _, _ = res[fam]
            emit("FLOOR", f"spec '{c[0]}' [{fam}] terms {terms} sum={sum(terms)} floor={c[2]} units={c[3]} "
                 f"derived {dterms} = {v1}, units {units} ({SPEC}:{i})",
                 terms == dterms and sum(terms) == num(c[2]) == v1 and num(c[3]) == units)
    emit("STRUCT", f"spec follow-up table lists all 9 shapes ({SPEC}:{start})", seen == set(shape))
    # canonical Section 4.3 rows whose payload is also a provisional JSONL fixture
    canon = [("| Plain payment | `22` |", "transparent", False, 1),
             ("| FastPay cert, 5 votes (unpruned / pruned)", "fastpay_certificate", True, 2),
             ("| FastPay unwrap, 5 votes (unpruned / pruned)", "fastpay_unwrap", True, 2),
             ("| Orchard native, 2 actions |", "orchard", False, 1)]
    for needle, fam, both, n in canon:
        ln = find(SPEC, needle)
        if not ln:
            emit("FLOOR", f"spec 4.3 row '{needle}' missing", False)
            continue
        c = [x.strip() for x in lines(SPEC)[ln - 1].strip().strip("|").split("|")]
        stated = [num(x) for x in c[3].strip("*").split("/")]
        r, _ = rows[fam]
        m = dict(FIXTURES[[f for f, _, _ in FIXTURES].index(fam)][2], payload=r["payload_bytes"])
        derived = []
        if both:
            derived.append(minimum_fee(p, dict(m, pruned=False), sb)[0])
        derived.append(minimum_fee(p, m, sb)[0])
        emit("FLOOR", f"spec 4.3 {fam} v1 floor stated={stated} derived={derived} (payload {r['payload_bytes']}) "
             f"({SPEC}:{ln})", stated == derived)
        fee22 = [num(x) for x in c[5].split("/")]
        emit("FLOOR", f"spec 4.3 {fam} Fee/22 stated={fee22} derived={[round(d / 22, 4) for d in derived]} ({SPEC}:{ln})",
             len(fee22) == len(derived) and all(near(s, d / 22, 2) for s, d in zip(fee22, derived)))


def section_lean_rust_fixtures(rows):
    print("## F. Lean / Rust fixture payloads and floors vs JSONL")
    by_payload = {r["payload_bytes"]: fam for fam, (r, _) in rows.items()}
    # Safety.lean bench* rows that reuse a provisional payload
    for name, fam in (("benchPlain", "transparent"), ("benchFastPayCertPruned", "fastpay_certificate"),
                      ("benchFastPayUnwrapPruned", "fastpay_unwrap"), ("benchOrchardNative", "orchard")):
        ln = find(LSAFE, f"def {name} : TxMetrics")
        args = lines(LSAFE)[ln].split() if ln else []
        payload = int(args[3]) if len(args) > 3 else None
        emit("FLOOR", f"Lean {name} payload={payload} jsonl {fam}={rows[fam][0]['payload_bytes']} ({LSAFE}:{ln + 1 if ln else '-'})",
             payload == rows[fam][0]["payload_bytes"])
    ln0 = find(LSAFE, "theorem v1_calibrated_fixtures")
    want = {66973: "fastpay_certificate_compact_5", 61836: "fastpay_unwrap_compact_5",
            178635: "fastpay_certificate_compact_17", 173498: "fastpay_unwrap_compact_17", 12452: "orchard_1",
            57791: "orchard_8", 35167: "asset_orchard_primary_issue", 35159: "asset_orchard_primary_redeem",
            199455: "pq_binius_payment"}
    for i in range(ln0 + 1, ln0 + 12):
        for n in re.findall(r"payloadBytes := (\d+)|mkBench \.\w+ \.\w+ (\d+)", lines(LSAFE)[i - 1]):
            v = int(n[0] or n[1])
            emit("FLOOR", f"Lean v1_calibrated_fixtures payload {v} -> jsonl fixture {by_payload.get(v, 'NONE')} "
                 f"(expected {want.get(v, '?')}) ({LSAFE}:{i})", by_payload.get(v) == want.get(v) is not None)
    ln1 = find(RFEE, "fn calibrated_fixture_floors()")
    for i in range(ln1 + 1, ln1 + 40):
        m = re.match(r"\s*\((\w+), ([\d_]+), ", lines(RFEE)[i - 1])
        if m and not m.group(1).isdigit():
            v = num(m.group(2))
            if v:
                emit("FLOOR", f"Rust calibrated_fixture_floors payload {v} -> jsonl fixture {by_payload.get(v, 'NONE')} "
                     f"({RFEE}:{i})", v in by_payload)
        m2 = re.match(r"\s*\((\d+), ([\d_]+), ([\d_]+), ([\d_]+)\),", lines(RFEE)[i - 1])
        if m2 and num(m2.group(2)):
            v = num(m2.group(2))
            emit("FLOOR", f"Rust orchard fixture actions={m2.group(1)} payload {v} -> jsonl fixture "
                 f"{by_payload.get(v, 'NONE')} ({RFEE}:{i})", by_payload.get(v) in ("orchard_1", "orchard", "orchard_8"))


def section_consts(p, pw, sb):
    print("## G. constants: specification vs Rust vs Lean vs measurement report")
    rust = {}
    for i, line in enumerate(lines(RCONST), 1):
        m = re.match(r"pub const FEE_V1_(\w+): u64 = ([\d_]+);", line)
        if m:
            rust[m.group(1)] = (num(m.group(2)), i)
    seen = 0
    for sec in ("### 3.2 Fee Formula Constants", "### 3.3 Block Budget Constants"):
        s = find(SPEC, sec)
        for i in range(s + 1, s + 40):
            line = lines(SPEC)[i - 1]
            if line.startswith("### ") or line.startswith("**Proof units"):
                break
            m = re.match(r"\| `(\w+)` \| `(\w+)` \| `([\d_]+)`", line)
            if not m:
                continue
            name, field, val = m.group(1), m.group(2), num(m.group(3))
            rv, rl = rust.get(name, (None, None))
            lv, ll = p.get(field), pw.get(field)
            seen += 1
            emit("CONST", f"{name} spec={val}@{SPEC}:{i} rust={rv}@{RCONST}:{rl} lean {field}={lv}@{LTYPES}:{ll}",
                 val == rv == lv)
    emit("STRUCT", f"spec tables list all {len(rust)} Rust FEE_V1_ constants (listed {seen})", seen == len(rust) == len(p))
    # canonical state bytes, Section 3.4 vs Schedule.lean vs Rust canonical_state_bytes
    rs = {}
    s = find(RFEE, "pub fn canonical_state_bytes")
    for i in range(s + 1, s + 30):
        line = lines(RFEE)[i - 1]
        m = re.match(r"\s*([A-Z][\w| ]*?) => (.*)$", line)
        if m:
            body = m.group(2) if "{" not in m.group(2) else " ".join(lines(RFEE)[i:i + 5])
            nums = [num(x) for x in re.findall(r"\b\d[\d_]*\b", body)]
            val = 256 if m.group(1) == "TransparentTransfer" else nums[-1]
            for v in m.group(1).split("|"):
                v = v.strip()
                rs[v[0].lower() + v[1:]] = (val, i)
        if line.strip() == "})":
            break
    s = find(SPEC, "### 3.4 Canonical State Bytes Table")
    for i in range(s + 1, s + 30):
        m = re.match(r"\| `(\w+)` \| [^|]+\| `([\d_]+)`[^|]*\| ([^|]+)\|", lines(SPEC)[i - 1])
        if not m:
            continue
        fam, val, quanta = m.group(1), num(m.group(2)), m.group(3).strip()
        lv = sb.get(fam, (None, None))
        rv = rs.get(fam, (None, None))
        q_ok = True
        qm = re.match(r"^(\d+)", quanta)
        if qm and "per" not in quanta and "or" not in quanta:
            q_ok = int(qm.group(1)) == ceil_div(val, 256)
        elif qm and "per" in quanta:
            q_ok = int(qm.group(1)) == val // 256
        emit("STATEB", f"{fam} spec={val} quanta='{quanta}'@{SPEC}:{i} rust={rv[0]}@{RFEE}:{rv[1]} "
             f"lean={lv[0]}@{LSCHED}:{lv[1]}", val == rv[0] == lv[0] and q_ok)
    # constants restated in the measurement report and spec prose
    prose = [(DOC, "FastPay now", r"FastPay now charges (\d+) atoms per vote", [p["fastPayVoteVerifyFee"]]),
             (DOC, "Native Orchard charges the greater of",
              r"greater of ([\d,]+) atoms per action and ([\d,]+) per bundle, and the greater of (\d+) units per action and (\d+) per bundle",
              [p["orchardActionProofFee"], p["orchardBundleProofMinFee"], p["orchardActionProofUnits"], p["orchardBundleProofMinUnits"]]),
             (DOC, "AssetOrchard charges", r"charges ([\d,]+) atoms and ([\d,]+) units per proof, or ([\d,]+) and ([\d,]+) for private",
              [p["assetOrchardProofFee"], p["assetOrchardProofUnits"], 2 * p["assetOrchardProofFee"], 2 * p["assetOrchardProofUnits"]]),
             (DOC, "Binius retains", r"retains ([\d,]+) atoms and (\d+) units", [p["pqBiniusProofFee"], p["pqBiniusProofUnits"]]),
             (DOC, "v1 uses **", r"\*\*(\d+) atoms per vote\*\*", [p["fastPayVoteVerifyFee"]]),
             (DOC, "v1 applies a minimum of", r"\*\*([\d,]+) proof atoms and (\d+) units per bundle\*\*",
              [p["orchardBundleProofMinFee"], p["orchardBundleProofMinUnits"]]),
             (DOC, "retaining 6,000", r"retaining ([\d,]+) atoms and (\d+) units per action",
              [p["orchardActionProofFee"], p["orchardActionProofUnits"]]),
             (DOC, "The schedule keeps", r"\*\*([\d,]+) atoms and (\d+) units\*\*", [p["pqBiniusProofFee"], p["pqBiniusProofUnits"]]),
             (DOC, "v1 sets a private-primary minimum", r"\*\*([\d,]+) proof atoms and ([\d,]+) units\*\*",
              [2 * p["assetOrchardProofFee"], 2 * p["assetOrchardProofUnits"]]),
             (DOC, "The same 42,000", r"same ([\d,]+) atoms and ([\d,]+) units", [p["assetOrchardProofFee"], p["assetOrchardProofUnits"]])]
    for rel, anchor, rx, want in prose:
        ln = find(rel, anchor)
        m = re.search(rx, text_at(rel, ln)) if ln else None
        if not m:
            emit("CONST", f"prose '{anchor}' not found/parsed ({rel}:{ln})", False)
            continue
        got = [num(g) for g in m.groups()]
        emit("CONST", f"prose {rel}:{ln} '{anchor}' stated={got} lean v1Params-derived={want}", got == want)


def claim(cid, rel, anchor, rx, derive, places=None, how=""):
    """Find `anchor` in `rel`, parse the stated numbers with `rx`, compare with derive() (list)."""
    ln = find(rel, anchor)
    m = re.search(rx, text_at(rel, ln)) if ln else None
    if not m:
        emit("CLAIM", f"{cid} {rel}:{ln} anchor/regex not found: '{anchor}'", False)
        return
    stated = [num(g) for g in m.groups()]
    derived = derive()
    if derived is None:
        emit("CLAIM", f"{cid} {rel}:{ln} stated={stated} derived=- # {how}", None)
        return
    if places is None:
        ok = stated == derived
        shown = derived
    else:
        ok = len(stated) == len(derived) and all(near(s, d, places) for s, d in zip(stated, derived))
        shown = [round(d, places + 2) for d in derived]
    emit("CLAIM", f"{cid} {rel}:{ln} stated={stated} derived={shown} # {how}", ok)


def section_claims(rows, p, sb, res, a767, a756):
    print("## H. derived claims in the report and specification")
    R = {f: r for f, (r, _) in rows.items()}
    cpu = lambda f, q=50: R[f][f"cpu_p{q}_ms"]  # noqa: E731
    sd = lambda f: R[f]["state_delta_bytes"]  # noqa: E731
    pl = lambda f: R[f]["payload_bytes"]  # noqa: E731
    plain50, plain95 = cpu("transparent"), cpu("transparent", 95)
    res_orig = {f: v[4] for f, v in res.items()}
    # anchors used by the text, traced to the #767 JSONL in the repository
    claim("H01", DOC, "Holding the other terms fixed", r"#767's ([\d.]+) ms anchor",
          lambda: [round(a767["transparent"]["cpu_p50_ms"], 3)], 3, "#767 plain CPU p50 (processor-time JSONL) to 3 dp")
    claim("H02", DOC, "two-action p95 costs about", r"#767's ([\d.]+) ms plain p95",
          lambda: [round(a767["transparent"]["cpu_p95_ms"], 3)], 3, "#767 plain CPU p95 to 3 dp")
    claim("H03", DOC, "all four measured families (", r"\((\d+) fixtures, (\d+) timed samples\)",
          lambda: [len(R), sum(len(r["sorted_ns"]) for r in R.values())], None, "rows and timed samples in the JSONL")
    claim("H04", SPEC, "cover all four previously provisional families", r"with (\d+) fixtures and (\d+) timed samples",
          lambda: [len(R), sum(len(r["sorted_ns"]) for r in R.values())], None, "same, spec 3.3")
    claim("H05", DOC, "deltas far exceed the fixed unpruned allowances", r"allowances of ([\d,]+) and ([\d,]+) B",
          lambda: [sb["fastPayCert"][0], sb["fastPayUnwrap"][0]] if sd("fastpay_certificate_compact_17") > sb["fastPayCert"][0]
          and sd("fastpay_unwrap_compact_17") > sb["fastPayUnwrap"][0] else [-1, -1], None,
          "17-vote state deltas 179,494 / 168,931 exceed the Lean canonical bytes")
    claim("H06", DOC, "Adding 12 active votes costs", r"costs ([\d,]+) B \(([\d.]+) KiB\)",
          lambda: [sd("fastpay_certificate_compact_17") - sd("fastpay_certificate_compact_5"),
                   (sd("fastpay_certificate_compact_17") - sd("fastpay_certificate_compact_5")) / 1024]
          if sd("fastpay_certificate_compact_17") - sd("fastpay_certificate_compact_5")
          == sd("fastpay_unwrap_compact_17") - sd("fastpay_unwrap_compact_5") else [-1, -1], 2,
          "state delta 17 - 5 active, equal for cert and unwrap (payload delta is equal too)")
    claim("H07", DOC, "Against the legacy control the increases are", r"are ([\d,]+) and ([\d,]+) B",
          lambda: [pl("fastpay_certificate_compact_17") - pl("fastpay_certificate"),
                   pl("fastpay_unwrap_compact_17") - pl("fastpay_unwrap")], None,
          "PAYLOAD delta 17-vote active - legacy; the state-delta reading gives 130,058 / 127,331")
    vfee = p["fastPayVoteVerifyFee"]
    po = dict(p, **ORIGINAL)

    def fp(fam, votes, pruned, params):
        return minimum_fee(params, dict(FIXTURES[[f for f, _, _ in FIXTURES].index(fam)][2], payload=pl(fam),
                                        votes=votes, pruned=pruned), sb)[0]
    claim("H08", DOC, "pruned floors were", r"were (\d+) and (\d+) versus (\d+)–(\d+) and (\d+)–(\d+)",
          lambda: [fp("fastpay_certificate_compact_17", 17, True, po), fp("fastpay_unwrap_compact_17", 17, True, po),
                   fp("fastpay_certificate", 17, True, po) + 55 * 1024 // 512, fp("fastpay_certificate", 17, True, po) + 105 * 1024 // 512,
                   fp("fastpay_unwrap", 17, True, po) + 55 * 1024 // 512, fp("fastpay_unwrap", 17, True, po) + 105 * 1024 // 512],
          None, "original 10/vote 17-vote pruned floors; 55-105 KiB estimate added to the legacy byte fee")
    claim("H09", DOC, "floors rose from", r"from (\d+) and (\d+) to (\d+) and (\d+)",
          lambda: [fp("fastpay_certificate_compact_17", 17, False, po), fp("fastpay_unwrap_compact_17", 17, False, po),
                   fp("fastpay_certificate_compact_17", 17, False, p), fp("fastpay_unwrap_compact_17", 17, False, p)],
          None, "17-vote unpruned floors (canonical state fee) at 10 then 16 atoms per vote")
    claim("H10", DOC, "The original pruned floors bought", r"bought ([\d.]+)× and ([\d.]+)× plain at (\d+) atoms",
          lambda: [fp("fastpay_certificate_compact_17", 17, True, po) / 22, fp("fastpay_unwrap_compact_17", 17, True, po) / 22, 22],
          2, "original floor / 22")
    claim("H11", DOC, "CPU p50 is", r"CPU p50 is ([\d.]+)× and ([\d.]+)× plain",
          lambda: [cpu("fastpay_certificate_compact_17") / plain50, cpu("fastpay_unwrap_compact_17") / plain50], 2,
          "17-vote CPU p50 / follow-up plain CPU p50")

    def min_vote(fam, anchor_ms):
        rest = fp(fam, 0, True, p)
        need = cpu(fam) / anchor_ms * 22
        return math.ceil((need - rest) / 17)
    claim("H12", DOC, "Holding the other terms fixed requires",
          r"requires ≥(\d+) and ≥(\d+) atoms per vote here, or ≥(\d+) and ≥(\d+) using",
          lambda: [min_vote("fastpay_certificate_compact_17", plain50), min_vote("fastpay_unwrap_compact_17", plain50),
                   min_vote("fastpay_certificate_compact_17", 0.223), min_vote("fastpay_unwrap_compact_17", 0.223)], None,
          "ceil((CPU p50 / anchor * 22 - other pruned terms) / 17): plain here, then #767 0.223 ms")
    claim("H14", DOC, "in place of 10 (", r"in place of (\d+) \((\d+) and (\d+) atoms\)",
          lambda: [ORIGINAL["fastPayVoteVerifyFee"], res["fastpay_certificate_compact_17"][0], res["fastpay_unwrap_compact_17"][0]],
          None, "v1 17-vote pruned floors")
    claim("H15", DOC, "Compact tag-9 reveals round-trip at", r"at ([\d,]+) / ([\d,]+) B", lambda: None,
          how="reveal sizes are not in any committed JSONL")
    claim("H16", DOC, "existing 131,072 B JSON check rejects both", r"existing ([\d,]+) B JSON check",
          lambda: [131072] if pl("fastpay_certificate_compact_17") > 131072 and pl("fastpay_unwrap_compact_17") > 131072 else [-1],
          None, "both 17-vote certificate payloads (178,635 / 173,498 B) exceed 131,072 B; the limit itself is from Task Node")
    claim("H17", DOC, "Median CPU per action at 1 / 2 / 8", r"1 / 2 / 8 is ([\d.]+) / ([\d.]+) / ([\d.]+) ms",
          lambda: [cpu("orchard_1"), cpu("orchard") / 2, cpu("orchard_8") / 8], 3, "cpu_p50 / actions")
    claim("H18", DOC, "At p95 it is", r"At p95 it is ([\d.]+) / ([\d.]+) / ([\d.]+) ms",
          lambda: [cpu("orchard_1", 95), cpu("orchard", 95) / 2, cpu("orchard_8", 95) / 8], 3, "cpu_p95 / actions")
    claim("H19", DOC, "Eight passes the", r"the ([\d.]+) / ([\d.]+) ms limits",
          lambda: [a767["orchard"]["cpu_p50_ms"] / 2, a767["orchard"]["cpu_p95_ms"] / 2]
          if cpu("orchard_8") / 8 <= a767["orchard"]["cpu_p50_ms"] / 2 and cpu("orchard_8", 95) / 8 <= a767["orchard"]["cpu_p95_ms"] / 2
          else [-1, -1], 3, "#767 2-action CPU p50/p95 per action; 8-action per-action values are below both")
    claim("H20", DOC, "Median CPU per 1,000 payload bytes", r"falls from ([\d.]+) to ([\d.]+) to ([\d.]+) ms",
          lambda: [cpu("orchard_1") / pl("orchard_1") * 1000, cpu("orchard") / pl("orchard") * 1000,
                   cpu("orchard_8") / pl("orchard_8") * 1000], 3, "CPU p50 / payload bytes * 1000 at 1 / 2 / 8 actions")
    claim("H22", DOC, "two-action p95 costs about", r"about ([\d,]+) atoms",
          lambda: [round(cpu("orchard", 95) / 0.234 * 22)], None, "144.310237 / 0.234 * 22, rounded")
    claim("H23", DOC, "Scaling 125 units by", r"by ([\d.]+) / ([\d.]+) gives ([\d.]+) units",
          lambda: [cpu("orchard"), a767["orchard"]["cpu_p50_ms"] / 2, p["orchardActionProofUnits"] * cpu("orchard") / (a767["orchard"]["cpu_p50_ms"] / 2)],
          1, "125 * 2-action CPU p50 / #767 per-action p50")
    claim("H24", DOC, "eight two-action bundles consuming", r"consuming ([\d,]+) units",
          lambda: [8 * proof_units(p, dict(fam="orchardNative", acts=2))], None, "8 * max(125*2, 325)")
    claim("H25", DOC, "The schedule keeps", r"p95 at ([\d.]+) ms against (\d+) ms", lambda: [cpu("pq_binius_payment", 95), 45]
          if cpu("pq_binius_payment", 95) < 45 else [-1, -1], 3, "PQ CPU p95 below the 45 ms allowance")
    claim("H26", DOC, "The state delta includes", r"(\d+) B in the head and a separate \[([\d,]+) B pair page",
          lambda: [sd("pq_binius_payment") - 5598, 5598], None, "head + pair page = PQ state delta 5,697 (page size itself from the report)")
    claim("H27", DOC, "Rounding this sample", r"gives ([\d,]+) B", lambda: [ceil_div(sd("pq_binius_payment"), 256) * 256], None,
          "PQ state delta rounded up to a 256 B quantum")
    claim("H28", DOC, "Issue passes at", r"at ([\d.]+) ms median CPU", lambda: [cpu("asset_orchard_primary_issue")], 3, "")
    claim("H29", DOC, "Redeem takes", r"takes ([\d.]+) ms against ([\d.]+) ms \(\+([\d.]+)%\)\. Both deltas fit ([\d,]+) B",
          lambda: [cpu("asset_orchard_primary_redeem"), 2 * a767["asset_orchard_egress"]["cpu_p50_ms"],
                   (cpu("asset_orchard_primary_redeem") / (2 * a767["asset_orchard_egress"]["cpu_p50_ms"]) - 1) * 100,
                   sb["assetOrchardPrivatePrimary"][0] if max(sd("asset_orchard_primary_issue"), sd("asset_orchard_primary_redeem"))
                   <= sb["assetOrchardPrivatePrimary"][0] else -1],
          2, "redeem CPU p50; 2 x #767 egress CPU p50; excess %; both deltas <= 4,096")
    claim("H31", DOC, "At p95, redeem costs",
          r"redeem costs ([\d,]+) atoms relative to plain here or ([\d,]+) at #767's anchor, above ([\d,]+)\.",
          lambda: [math.ceil(cpu("asset_orchard_primary_redeem", 95) / plain95 * 22),
                   math.ceil(cpu("asset_orchard_primary_redeem", 95) / 0.234 * 22), res_orig["asset_orchard_primary_redeem"]],
          None, "ceil(redeem CPU p95 / plain CPU p95 * 22) here and at 0.234 ms; 76,085 = original-proposal floor")
    claim("H33", DOC, "for the pair, up from", r"up from ([\d,]+) and ([\d,]+)\.",
          lambda: [2 * ORIGINAL["assetOrchardProofFee"], 2 * 1000], None, "original 38,000 atoms and 1,000 units per proof (assumed, not in code)")
    claim("H34", DOC, "the median unit estimate", r"estimate \(([\d,]+)\)",
          lambda: [math.ceil(2000 * cpu("asset_orchard_primary_redeem") / (2 * a767["asset_orchard_egress"]["cpu_p50_ms"]))],
          None, "2,000 original units * redeem p50 / (2 x #767 egress p50), rounded up")
    # specification 3.3 calibration table and native/private derivations
    claim("H35", SPEC, "| FastPay compact certificate and unwrap, 17/25 |", r"\| ([\d.]+) / ([\d.]+) and ([\d.]+) / ([\d.]+) \|",
          lambda: [cpu("fastpay_certificate_compact_17"), cpu("fastpay_certificate_compact_17", 95),
                   cpu("fastpay_unwrap_compact_17"), cpu("fastpay_unwrap_compact_17", 95)], 3, "JSONL CPU p50/p95")
    claim("H36", SPEC, "| Native Orchard, 1 / 2 / 8 actions |", r"\| ([\d.]+) / ([\d.]+), ([\d.]+) / ([\d.]+), ([\d.]+) / ([\d.]+) \|",
          lambda: [cpu("orchard_1"), cpu("orchard_1", 95), cpu("orchard"), cpu("orchard", 95), cpu("orchard_8"), cpu("orchard_8", 95)],
          3, "JSONL CPU p50/p95")
    claim("H37", SPEC, "| Native Orchard, 1 / 2 / 8 actions |", r"at 8 actions are `([\d,]+)` atoms and `([\d,]+)` units",
          lambda: [8 * p["orchardActionProofFee"], 8 * p["orchardActionProofUnits"]], None, "8 x per-action terms")
    claim("H38", SPEC, "| AssetOrchard private primary issue and redeem |", r"\| ([\d.]+) / ([\d.]+) and ([\d.]+) / ([\d.]+) \|",
          lambda: [cpu("asset_orchard_primary_issue"), cpu("asset_orchard_primary_issue", 95),
                   cpu("asset_orchard_primary_redeem"), cpu("asset_orchard_primary_redeem", 95)], 3, "JSONL CPU p50/p95")
    claim("H39", SPEC, "| Internal PQ Binius |", r"\| ([\d.]+) / ([\d.]+) \|", lambda: [cpu("pq_binius_payment"), cpu("pq_binius_payment", 95)],
          3, "JSONL CPU p50/p95")
    claim("H40", SPEC, "For the native 1- and 2-action controls", r"plain p50 of ([\d.]+) ms",
          lambda: [plain50], 6, "follow-up plain CPU p50")
    claim("H41", SPEC, "For the native 1- and 2-action controls", r"are `(\d+) × 22 = ([\d,]+)` and `(\d+) × 22 = ([\d,]+)` atoms",
          lambda: [math.ceil(cpu("orchard_1", 95) / plain50), 22 * math.ceil(cpu("orchard_1", 95) / plain50),
                   math.ceil(cpu("orchard", 95) / plain50), 22 * math.ceil(cpu("orchard", 95) / plain50)], None,
          "ceil(CPU p95 / plain CPU p50) x 22")
    claim("H42", SPEC, "For the native 1- and 2-action controls", r"Both fit under ([\d,]+)\.",
          lambda: [p["orchardBundleProofMinFee"]] if 22 * math.ceil(cpu("orchard", 95) / plain50) <= p["orchardBundleProofMinFee"] else [-1],
          None, "both targets <= bundle minimum")
    claim("H43", SPEC, "For the native 1- and 2-action controls", r"plain p95 of ([\d.]+) ms gives `([\d,]+) × 22 = ([\d,]+)`",
          lambda: [0.234, math.ceil(cpu("asset_orchard_primary_redeem", 95) / 0.234),
                   22 * math.ceil(cpu("asset_orchard_primary_redeem", 95) / 0.234)], 3, "ceil(redeem CPU p95 / 0.234) x 22")
    claim("H44", SPEC, "For the native 1- and 2-action controls", r"The pair pays ([\d,]+) proof atoms",
          lambda: [2 * p["assetOrchardProofFee"]] if 22 * math.ceil(cpu("asset_orchard_primary_redeem", 95) / 0.234) <= 2 * p["assetOrchardProofFee"]
          else [-1], None, "82,390 <= 2 x 42,000")
    claim("H45", LSAFE, "m.family = .orchardNative → m.orchardActionCount ≥ 1 →", r"≥ (\d+) \* 22",
          lambda: [math.ceil(cpu("orchard", 95) / plain50)], None, "Lean coverage bound = spec 2-action ratio")
    claim("H46", LSAFE, "m.family = .assetOrchardPrivatePrimary →", r"≥ (\d+) \* 22",
          lambda: [math.ceil(cpu("asset_orchard_primary_redeem", 95) / 0.234)], None, "Lean coverage bound = spec redeem ratio")
    claim("H47", LSAFE, "m.family = .pqBiniusShielded →", r"≥ (\d+) \* 22",
          lambda: [round(45 / 0.223)], None, "45 ms allowance / 0.223 ms (spec L129 '202x plain')")
    claim("H48", SPEC, "| `PQ_BINIUS_PROOF_FEE_ATOMS` |", r"retains `(\d+) × 22 = ([\d,]+)` coverage",
          lambda: [round(45 / 0.223), 22 * round(45 / 0.223)] if 22 * round(45 / 0.223) <= p["pqBiniusProofFee"] else [-1, -1],
          None, "202 x 22 <= 4,500")
    claim("H49", SPEC, "Moving from 5 to 17 active votes adds", r"adds `([\d,]+) B` and `(\d+)` vote atoms",
          lambda: [sd("fastpay_certificate_compact_17") - sd("fastpay_certificate_compact_5"), 12 * vfee], None, "")
    claim("H50", SPEC, "Without pruning the 17-vote floors are", r"floors are `(\d+)` and `(\d+)` atoms",
          lambda: [fp("fastpay_certificate_compact_17", 17, False, p), fp("fastpay_unwrap_compact_17", 17, False, p)], None, "")
    claim("H51", SPEC, "Dual-proof egress remains unmeasured", r"costs `([\d,]+) \+ byte_fee` atoms and `([\d,]+)` units",
          lambda: [2 * p["assetOrchardProofFee"] + ceil_div(sb["assetOrchardPrivateEgress"][0], 256), 2 * p["assetOrchardProofUnits"]],
          None, "2 x 42,000 + state 256/256")
    # Sections 2.1 and 4.3 ratio columns come from the #767 / #756 JSONL already on main. The "CPU ratio p50"
    # columns divide by the raw #767 plain CPU p50 (0.223034 ms); the "p95 / plain p95" columns divide by the
    # printed 0.234 ms, not the raw 0.234282 ms (raw values shown for comparison).
    raw50, raw95 = a767["transparent"]["cpu_p50_ms"], a767["transparent"]["cpu_p95_ms"]
    t0 = find(SPEC, "| Family (`jsonl` key) | Payload (B) |")
    for i in range(t0 + 2, t0 + 16):
        line = lines(SPEC)[i - 1]
        m = re.search(r"\(`(\w+)`\)", line)
        if not line.startswith("|") or not m:
            break
        fam = m.group(1)
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        a, b = a767.get(fam), a756.get(fam)
        if a is None or b is None:
            emit("CLAIM", f"S21-{fam} {SPEC}:{i} family missing from #767/#756 JSONL", False)
            continue
        at = f"{SPEC}:{i}"
        emit("CLAIM", f"S21-{fam} payload/stateDelta/current stated={c[1]}/{c[2]}/{c[3]} #767="
             f"{a['payload_bytes']}/{a['state_delta_bytes']}/{a['current_min_fee_atoms']} ({at})",
             [num(c[1]), num(c[2]), num(c[3])] == [a["payload_bytes"], a["state_delta_bytes"], a["current_min_fee_atoms"]])
        emit("CLAIM", f"S21-{fam} clock p50 stated={c[4]} #756 p50_ms={b['p50_ms']} ({at})", near(num(c[4]), b["p50_ms"], 3))
        s50, s95 = (num(x) for x in c[5].split("/"))
        emit("CLAIM", f"S21-{fam} CPU p50/p95 stated={c[5]} #767={a['cpu_p50_ms']}/{a['cpu_p95_ms']} ({at})",
             near(s50, a["cpu_p50_ms"], 3) and near(s95, a["cpu_p95_ms"], 3))
        r8, r1 = (num(x) for x in c[6].split("/"))
        d8 = a["cpu_p50_ms"] / raw50
        emit("CLAIM", f"S21-{fam} CPU ratio 8w stated={r8} derived={d8:.4f} (p50 / raw {raw50}) ({at})", near(r8, d8, 2))
        emit("CLAIM", f"S21-{fam} CPU ratio 1w stated={r1} derived=- # no single-thread samples are committed ({at})", None)
        d95, d95raw = a["cpu_p95_ms"] / 0.234, a["cpu_p95_ms"] / raw95
        emit("CLAIM", f"S21-{fam} p95/plain p95 stated={num(c[7])} derived={d95:.4f} (/0.234; raw /{raw95} = {d95raw:.4f}) ({at})",
             near(num(c[7]), d95, 2))
        ln43 = None
        for j in range(find(SPEC, "### 4.3 Minimum Floors"), find(SPEC, "**Notes on the table.**")):
            if fam43.get(fam) and lines(SPEC)[j - 1].startswith(fam43[fam]):
                ln43 = j
        if ln43:
            c43 = [x.strip() for x in lines(SPEC)[ln43 - 1].strip().strip("|").split("|")]
            emit("CLAIM", f"S43-{fam} current={c43[2]} ratio p50={c43[6]} p95={c43[7]} vs section 2.1 row "
                 f"{c[3]}/{c[6].split('/')[0].strip()}/{c[7]} ({SPEC}:{ln43})",
                 num(c43[2]) == num(c[3]) and (c43[6] == c[6].split("/")[0].strip()) and c43[7] == c[7])


fam43 = {"transparent": "| Plain payment |", "everyday": "| Everyday payment |", "root_payment": "| Root payment |",
         "fastpay_certificate": "| FastPay cert, 5 votes", "fastpay_unwrap": "| FastPay unwrap, 5 votes",
         "fastswap": "| FastSwap settlement", "nav_reserve": "| NAVCoin reserve submit", "nav_mint": "| NAVCoin mint |",
         "orchard": "| Orchard native, 2 actions |", "asset_orchard_swap": "| AssetOrchard swap |",
         "asset_orchard_egress": "| AssetOrchard private egress |", "nft_mint": "| NFT mint |",
         "nft_offer": "| NFT offer accept |", "governance": "| Governance quorum batch |"}


def main():
    global TREE
    if len(sys.argv) != 2:
        print(__doc__.strip().split("\n")[2], file=sys.stderr)
        return 2
    TREE = Path(sys.argv[1])
    for rel in (JSONL, J767, J756, MEAS, DOC, SPEC, RCONST, RFEE, LTYPES, LSCHED, LSAFE):
        if not (TREE / rel).is_file():
            print(f"missing input: {rel}", file=sys.stderr)
            return 2
    rows = load_jsonl(JSONL)
    a767 = {f: r for f, (r, _) in load_jsonl(J767).items()}
    a756 = {f: r for f, (r, _) in load_jsonl(J756).items()}
    p, pw = parse_lean_params()
    sb = parse_lean_state_bytes()
    section_struct(rows)
    idx = section_def()
    section_pct(rows, idx)
    res = section_floors(rows, p, sb)
    section_spec_tables(rows, p, sb, res)
    section_lean_rust_fixtures(rows)
    section_consts(p, pw, sb)
    section_claims(rows, p, sb, res, a767, a756)
    s = stats
    print(f"RESULT checks={s['checks']} match={s['match']} mismatch={s['mismatch']} "
          f"not_derivable={s['nd']} struct_fail={s['fail']}")
    return 0 if s["mismatch"] == 0 and s["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
