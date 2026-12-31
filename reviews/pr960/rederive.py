#!/usr/bin/env python3
"""Re-derive every number in PR #960's evidence document tables and verdicts, plus PR #962's BEFORE
column, from the 17 committed benchmark JSON files (stdlib only).

Usage:
  rederive.py claims   <json dir> <evidence doc> <pr962 body> <out.tsv>  # one row per number, classified
  rederive.py controls <json dir> <evidence doc> <pr962 body>            # mutated JSON / doc copies must flip

Classes (per number, at the precision the document prints):
  MATCH        the JSON value formatted at the document's decimals equals the printed number
  ROUNDING     differs from that by at most one unit in the last printed digit (truncation, half-up vs
               half-even); never for integer counts
  MISMATCH     anything further away; the note says what the printed number does equal, when a candidate fits
  NOT-IN-DATA  no field of the 17 JSON files carries the number (constants, durations, expectations)
Derivation rules (fixed in the README): honest validators = all 6, or validator-0..4 when fault_mode != None
(columns and claims that say "honest"; Max RSS uses all 6); bytes: MB = 1e6, KB = 1e3, MiB = 2^20, RSS
KiB/1024 = "MB" as the tables print it; slowdown = (x - x_off) / x_off * 100 against off_<rate>tps; table
Cobalt TCP and committed wire = honest means; CPU and total TCP = honest min-max; Listed/Ratified = honest
min. Every row carries the document line and the JSON path(s) it was derived from.
`claims` prints the counts per class and source and ends with "RESULT fails=N" (harness failures only:
parse errors, anchors or numbers not found on their line). A MISMATCH is a finding about the PR, not a
harness failure.
"""

import copy
import json
import os
import re
import statistics
import sys
import zlib

MB, KB, MIB = 1e6, 1e3, 2**20
NUM = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?")


def load_dir(path):
    out = {}
    for name in sorted(os.listdir(path)):
        if name.endswith(".json"):
            with open(os.path.join(path, name), encoding="utf-8") as fh:
                out[name[: -len(".json")]] = json.load(fh)
    return out


def honest(d):
    return d["validators"] if d["fault_mode"] == "None" else d["validators"][:5]


def hpath(d):
    return ".validators[*]" if d["fault_mode"] == "None" else ".validators[0..4]"


def vals(d, key, div=1.0):
    return [v[key] / div for v in honest(d)]


def load1(s):
    return float(s.split()[0])


def mean(xs):
    return statistics.fmean(xs)


def slow(D, s, dist, q):
    d = D[s]
    off = D[f"off_{d['rate_tps']}tps"]
    return (d[dist][q] - off[dist][q]) / off[dist][q] * 100


def decimals(txt):
    t = txt.replace(",", "")
    return len(t.split(".")[1]) if "." in t else 0


def classify(doc_txt, exact):
    if exact is None:
        return "NOT-IN-DATA", "-"
    dec = decimals(doc_txt)
    doc = float(doc_txt.replace(",", ""))
    shown = f"{exact:.{dec}f}"
    if float(shown) == doc:
        return "MATCH", shown
    integer_count = dec == 0 and float(exact).is_integer()
    if abs(exact - doc) <= 10**-dec + 1e-9 and not integer_count:
        return "ROUNDING", shown
    return "MISMATCH", shown


def nums(cell):
    return NUM.findall(cell.replace("`", "").replace("*", ""))


# ---- table column specs: column index -> list of (item, fn(D, scenario) -> value, json path template) ----
def matrix_spec():
    def p(key):
        return lambda D, s: D[s][key]

    def dist(k, q):
        return lambda D, s: D[s][k][q]

    def rng(key, div, f):
        return lambda D, s: f(vals(D[s], key, div))

    return {
        1: [
            ("loadavg_before_1m", lambda D, s: load1(D[s]["loadavg_before"]), ".loadavg_before[0]"),
            ("loadavg_after_1m", lambda D, s: load1(D[s]["loadavg_after"]), ".loadavg_after[0]"),
        ],
        2: [
            ("offered", p("offered"), ".offered"),
            ("accepted", p("accepted"), ".accepted"),
            ("refused", p("refused"), ".refused"),
            ("finalized", p("finalized"), ".finalized"),
            ("achieved_final_tps", p("achieved_final_tps"), ".achieved_final_tps"),
        ],
        3: [("blocks", p("blocks_produced"), ".blocks_produced")],
        4: [
            ("block_interval_p50", dist("block_interval", "p50_ms"), ".block_interval.p50_ms"),
            ("block_interval_p95", dist("block_interval", "p95_ms"), ".block_interval.p95_ms"),
        ],
        5: [
            ("finality_p50", dist("payment_finality", "p50_ms"), ".payment_finality.p50_ms"),
            ("finality_p95", dist("payment_finality", "p95_ms"), ".payment_finality.p95_ms"),
        ],
        6: [
            (
                "slowdown_p50_pct",
                lambda D, s: slow(D, s, "payment_finality", "p50_ms"),
                ".payment_finality.p50_ms vs off",
            ),
            (
                "slowdown_p95_pct",
                lambda D, s: slow(D, s, "payment_finality", "p95_ms"),
                ".payment_finality.p95_ms vs off",
            ),
        ],
        7: [
            ("total_cpu_min_s", rng("total_cpu_ms", 1000, min), "{h}.total_cpu_ms min"),
            ("total_cpu_max_s", rng("total_cpu_ms", 1000, max), "{h}.total_cpu_ms max"),
            ("cobalt_cpu_min_s", rng("cobalt_cpu_ms", 1000, min), "{h}.cobalt_cpu_ms min"),
            ("cobalt_cpu_max_s", rng("cobalt_cpu_ms", 1000, max), "{h}.cobalt_cpu_ms max"),
        ],
        8: [
            ("tcp_total_min_MB", rng("tcp_bytes_sent_total", MB, min), "{h}.tcp_bytes_sent_total min /1e6"),
            ("tcp_total_max_MB", rng("tcp_bytes_sent_total", MB, max), "{h}.tcp_bytes_sent_total max /1e6"),
            (
                "tcp_cobalt_mean_MB",
                rng("tcp_bytes_sent_cobalt", MB, mean),
                "{h}.tcp_bytes_sent_cobalt mean /1e6",
            ),
            (
                "wire_mean_KB",
                rng("cobalt_committed_wire_bytes", KB, mean),
                "{h}.cobalt_committed_wire_bytes mean /1e3",
            ),
        ],
        9: [
            (
                "max_rss_MB",
                lambda D, s: max(v["rss_kb_total"] / 1024 for v in D[s]["validators"]),
                ".validators[*].rss_kb_total max /1024",
            )
        ],
        10: [
            ("listed", rng("cobalt_amendments_listed", 1, min), "{h}.cobalt_amendments_listed min"),
            ("ratified", rng("cobalt_ratified_slots", 1, min), "{h}.cobalt_ratified_slots min"),
        ],
    }


def pervalidator_spec():
    def f(key, div):
        return lambda v: v[key] / div

    return {
        2: [("chain_cpu_s", f("chain_cpu_ms", 1000), ".chain_cpu_ms /1000")],
        3: [("cobalt_cpu_s", f("cobalt_cpu_ms", 1000), ".cobalt_cpu_ms /1000")],
        4: [("total_cpu_s", f("total_cpu_ms", 1000), ".total_cpu_ms /1000")],
        5: [("chain_tcp_MB", f("tcp_bytes_sent_chain", MB), ".tcp_bytes_sent_chain /1e6")],
        6: [("cobalt_tcp_MB", f("tcp_bytes_sent_cobalt", MB), ".tcp_bytes_sent_cobalt /1e6")],
        7: [("wire_KB", f("cobalt_committed_wire_bytes", KB), ".cobalt_committed_wire_bytes /1e3")],
        8: [("cobalt_blocks", f("cobalt_blocks_committed", 1), ".cobalt_blocks_committed")],
        9: [
            ("listed", f("cobalt_amendments_listed", 1), ".cobalt_amendments_listed"),
            ("ratified", f("cobalt_ratified_slots", 1), ".cobalt_ratified_slots"),
        ],
        10: [("snapshot_KiB", f("cobalt_snapshot_bytes", 1024), ".cobalt_snapshot_bytes /1024")],
        11: [("rss_MB", f("rss_kb_total", 1024), ".rss_kb_total /1024")],
    }


FRESH = [f"{m}_{r}tps" for r in (1, 5, 20) for m in ("off", "quiet", "amend")]
FP50Q, FP50A, FP100 = (
    "full_pruned_50_quiet_20tps",
    "full_pruned_50_amend_20tps",
    "full_pruned_100_amend_20tps",
)
FMC, FM = "fault_max_flood_confirmed_20tps", "fault_max_flood_20tps"


def hmean(D, s, key, div=1.0):
    return mean(vals(D[s], key, div))


def new_ratified(D, s):
    d = D[s]
    return min(v["cobalt_ratified_slots"] for v in honest(d)) - d["prepop_pruned_slots"]


def ratio(D, s):
    return hmean(D, s, "tcp_bytes_sent_cobalt") / hmean(D, s, "cobalt_committed_wire_bytes")


# ---- prose claims: (anchor on the line, item, printed number, fn(D) -> value or None, json path, note) ----
def prose_claims():
    amend_fresh = [s for s in FRESH if s.startswith("amend")]
    on = [s for s in FRESH if not s.startswith("off")]
    q, a20 = "quiet_20tps", "amend_20tps"
    v9 = "All `9,750 / 9,750`"
    b20 = "between **`-3.2%`"
    j43 = "jumped **43×**"
    out = [
        (
            v9,
            "fresh offered sum",
            "9,750",
            lambda D: sum(D[s]["offered"] for s in FRESH),
            "sum .offered (9 fresh)",
            "",
        ),
        (
            v9,
            "fresh finalized sum",
            "9,750",
            lambda D: sum(D[s]["finalized"] for s in FRESH),
            "sum .finalized (9 fresh)",
            "",
        ),
        (
            v9,
            "fresh refused sum",
            "0",
            lambda D: sum(D[s]["refused"] for s in FRESH),
            "sum .refused (9 fresh)",
            "",
        ),
        (
            v9,
            "fresh amend runs listed (min)",
            "2",
            lambda D: min(min(vals(D[s], "cobalt_amendments_listed")) for s in amend_fresh),
            "amend_* .validators[*].cobalt_amendments_listed min",
            "",
        ),
        (
            b20,
            "fresh p50 delta min",
            "-3.2",
            lambda D: min(slow(D, s, "payment_finality", "p50_ms") for s in on),
            "min p50 slowdown, 6 fresh ON",
            "",
        ),
        (
            b20,
            "fresh p50 delta max",
            "+7.9",
            lambda D: max(slow(D, s, "payment_finality", "p50_ms") for s in on),
            "max p50 slowdown, 6 fresh ON",
            "",
        ),
        (
            b20,
            "fresh p95 delta min",
            "-10.8",
            lambda D: min(slow(D, s, "payment_finality", "p95_ms") for s in on),
            "min p95 slowdown, 6 fresh ON",
            "",
        ),
        (
            b20,
            "fresh p95 delta max",
            "+17.0",
            lambda D: max(slow(D, s, "payment_finality", "p95_ms") for s in on),
            "max p95 slowdown, 6 fresh ON",
            "",
        ),
        (
            j43,
            "43x = fp50_quiet / quiet_20tps mean Cobalt CPU",
            "43",
            lambda D: hmean(D, FP50Q, "cobalt_cpu_ms") / hmean(D, q, "cobalt_cpu_ms"),
            "ratio of mean .validators[*].cobalt_cpu_ms",
            "",
        ),
        (
            j43,
            "quiet_20tps Cobalt CPU mean",
            "3.45",
            lambda D: hmean(D, q, "cobalt_cpu_ms", 1000),
            f"{q} .validators[*].cobalt_cpu_ms mean /1000",
            "",
        ),
        (
            j43,
            "fp50_quiet Cobalt CPU mean",
            "148.6",
            lambda D: hmean(D, FP50Q, "cobalt_cpu_ms", 1000),
            f"{FP50Q} .validators[*].cobalt_cpu_ms mean /1000",
            "",
        ),
        (
            j43,
            "fp50_amend Cobalt CPU mean",
            "151.2",
            lambda D: hmean(D, FP50A, "cobalt_cpu_ms", 1000),
            f"{FP50A} .validators[*].cobalt_cpu_ms mean /1000",
            "",
        ),
        (
            j43,
            "ms/block at 50 slots",
            "358",
            lambda D: hmean(D, FP50Q, "cobalt_cpu_ms") / D[FP50Q]["validators"][0]["cobalt_blocks_committed"],
            f"{FP50Q} mean cobalt_cpu_ms / cobalt_blocks_committed",
            "",
        ),
        (
            j43,
            "fp100 Cobalt CPU mean",
            "241.8",
            lambda D: hmean(D, FP100, "cobalt_cpu_ms", 1000),
            f"{FP100} .validators[*].cobalt_cpu_ms mean /1000",
            "",
        ),
        (
            j43,
            "ms/block at 100 slots",
            "709",
            lambda D: hmean(D, FP100, "cobalt_cpu_ms") / D[FP100]["validators"][0]["cobalt_blocks_committed"],
            f"{FP100} mean cobalt_cpu_ms / cobalt_blocks_committed",
            "",
        ),
        (
            j43,
            "100-slot prepopulated snapshot MiB",
            "8.49",
            lambda D: D[FP100]["prepop_snapshot_bytes"] / MIB,
            f"{FP100}.prepop_snapshot_bytes /2^20",
            "",
        ),
        (
            j43,
            "100-slot prepopulated proof frames",
            "1,800",
            lambda D: D[FP100]["prepop_stored_frames"],
            f"{FP100}.prepop_stored_frames",
            "",
        ),
        (
            j43,
            "block interval p50 (fp50_amend)",
            "224",
            lambda D: D[FP50A]["block_interval"]["p50_ms"],
            f"{FP50A}.block_interval.p50_ms",
            "",
        ),
        (
            j43,
            "Cobalt blocks at 50 slots (amend)",
            "421",
            lambda D: min(vals(D[FP50A], "cobalt_blocks_committed")),
            f"{FP50A} .validators[*].cobalt_blocks_committed min",
            "",
        ),
        (
            j43,
            "L1 blocks at 50 slots (amend)",
            "540",
            lambda D: D[FP50A]["blocks_produced"],
            f"{FP50A}.blocks_produced",
            "",
        ),
        (
            j43,
            "Cobalt blocks at 100 slots",
            "341",
            lambda D: min(vals(D[FP100], "cobalt_blocks_committed")),
            f"{FP100} .validators[*].cobalt_blocks_committed min",
            "",
        ),
        (
            j43,
            "L1 blocks at 100 slots",
            "538",
            lambda D: D[FP100]["blocks_produced"],
            f"{FP100}.blocks_produced",
            "",
        ),
        (
            j43,
            "loadavg before (fp100)",
            "3.95",
            lambda D: load1(D[FP100]["loadavg_before"]),
            f"{FP100}.loadavg_before[0]",
            "",
        ),
        (
            j43,
            "loadavg after (fp100)",
            "17.99",
            lambda D: load1(D[FP100]["loadavg_after"]),
            f"{FP100}.loadavg_after[0]",
            "",
        ),
        (
            j43,
            "new amendments ratified (fp50_amend, fp100)",
            "0",
            lambda D: max(new_ratified(D, s) for s in (FP50A, FP100)),
            ".validators[*].cobalt_ratified_slots min - .prepop_pruned_slots",
            "",
        ),
        (
            j43,
            "blocks/s at 20 tx/s (amend_20tps)",
            "4.4",
            lambda D: D[a20]["blocks_produced"] / (D[a20]["actual_duration_ms"] / 1000),
            f"{a20}.blocks_produced / .actual_duration_ms",
            "the doc does not say which run; amend_20tps used",
        ),
    ]
    for anchor, s, p50, p95 in (
        ("**Down & Back", "fault_down_and_back_20tps", "+15.3", "+35.7"),
        ("**Equivocator", "fault_equivocator_20tps", "+12.7", "+4.1"),
        ("**Silent", "fault_silent_20tps", "+10.2", "+11.3"),
        ("*Pre-confirmation flood", FM, "+12.7", "+19.2"),
        ("*Post-confirmation flood", FMC, "+11.9", "+3.7"),
    ):
        out += [
            (anchor, f"{s} finalized", "2,500", lambda D, s=s: D[s]["finalized"], f"{s}.finalized", ""),
            (
                anchor,
                f"{s} p50 delta",
                p50,
                lambda D, s=s: slow(D, s, "payment_finality", "p50_ms"),
                f"{s}.payment_finality.p50_ms vs off_20tps",
                "",
            ),
            (
                anchor,
                f"{s} p95 delta",
                p95,
                lambda D, s=s: slow(D, s, "payment_finality", "p95_ms"),
                f"{s}.payment_finality.p95_ms vs off_20tps",
                "",
            ),
        ]
    for anchor, s in (
        ("**Down & Back", "fault_down_and_back_20tps"),
        ("**Equivocator", "fault_equivocator_20tps"),
        ("**Silent", "fault_silent_20tps"),
    ):
        out.append((anchor, f"{s} refused", "0", lambda D, s=s: D[s]["refused"], f"{s}.refused", ""))
    pre, post, wire = "*Pre-confirmation flood", "*Post-confirmation flood", "**Committed wire bandwidth"
    db = "fault_down_and_back_20tps"
    out += [
        (
            "**Down & Back",
            "listed on all 6 incl. v5 (min)",
            "2",
            lambda D: min(v["cobalt_amendments_listed"] for v in D[db]["validators"]),
            f"{db} .validators[*].cobalt_amendments_listed min",
            "",
        ),
        (
            "**Down & Back",
            "v5 outage seconds",
            "45",
            lambda D: None,
            "-",
            "the kill window t=30..75s is not a JSON field",
        ),
        (
            pre,
            "v5 reconnects",
            "2,222",
            lambda D: D[FM]["validators"][5]["flood_reconnects"],
            f"{FM}.validators[5].flood_reconnects",
            "",
        ),
        (
            pre,
            "v5 frames attempted",
            "8,004",
            lambda D: D[FM]["validators"][5]["flood_frames_sent"],
            f"{FM}.validators[5].flood_frames_sent",
            "",
        ),
        (
            pre,
            "v5 flood GB",
            "29.4",
            lambda D: D[FM]["validators"][5]["flood_bytes_sent"] / 1e9,
            f"{FM}.validators[5].flood_bytes_sent /1e9",
            "",
        ),
        (
            pre,
            "honest RSS min MB",
            "270",
            lambda D: min(vals(D[FM], "rss_kb_total", 1024)),
            f"{FM} .validators[0..4].rss_kb_total min /1024",
            "",
        ),
        (
            pre,
            "honest RSS max MB",
            "328",
            lambda D: max(vals(D[FM], "rss_kb_total", 1024)),
            f"{FM} .validators[0..4].rss_kb_total max /1024",
            "",
        ),
        (
            pre,
            "honest listed (min)",
            "2",
            lambda D: min(vals(D[FM], "cobalt_amendments_listed")),
            f"{FM} .validators[0..4].cobalt_amendments_listed min",
            "",
        ),
        (
            post,
            "honest stored snapshot max MiB",
            "14.4",
            lambda D: max(vals(D[FMC], "cobalt_snapshot_bytes", MIB)),
            f"{FMC} .validators[0..4].cobalt_snapshot_bytes max /2^20",
            "",
        ),
        (post, "L1 blocks", "542", lambda D: D[FMC]["blocks_produced"], f"{FMC}.blocks_produced", ""),
        (
            post,
            "honest Cobalt CPU min s",
            "101",
            lambda D: min(vals(D[FMC], "cobalt_cpu_ms", 1000)),
            f"{FMC} .validators[0..4].cobalt_cpu_ms min /1000",
            "",
        ),
        (
            post,
            "honest Cobalt CPU max s",
            "225",
            lambda D: max(vals(D[FMC], "cobalt_cpu_ms", 1000)),
            f"{FMC} .validators[0..4].cobalt_cpu_ms max /1000",
            "",
        ),
        (
            post,
            "honest RSS min MB",
            "679",
            lambda D: min(vals(D[FMC], "rss_kb_total", 1024)),
            f"{FMC} .validators[0..4].rss_kb_total min /1024",
            "",
        ),
        (
            post,
            "honest RSS max MB",
            "711",
            lambda D: max(vals(D[FMC], "rss_kb_total", 1024)),
            f"{FMC} .validators[0..4].rss_kb_total max /1024",
            "",
        ),
        (
            post,
            "loadavg before",
            "5.92",
            lambda D: load1(D[FMC]["loadavg_before"]),
            f"{FMC}.loadavg_before[0]",
            "",
        ),
        (
            post,
            "loadavg after",
            "14.38",
            lambda D: load1(D[FMC]["loadavg_after"]),
            f"{FMC}.loadavg_after[0]",
            "",
        ),
        (
            post,
            "honest listed (max)",
            "0",
            lambda D: max(vals(D[FMC], "cobalt_amendments_listed")),
            f"{FMC} .validators[0..4].cobalt_amendments_listed max",
            "",
        ),
        (
            post,
            "charge_drops (all 6, max)",
            "0",
            lambda D: max(v["cobalt_charge_drops"] for v in D[FMC]["validators"]),
            f"{FMC} .validators[*].cobalt_charge_drops max",
            "",
        ),
        (
            wire,
            "quiet wire KB (quiet_20tps mean)",
            "191",
            lambda D: hmean(D, q, "cobalt_committed_wire_bytes", KB),
            f"{q} .validators[*].cobalt_committed_wire_bytes mean /1e3",
            "",
        ),
        (
            wire,
            "quiet KB/s",
            "1.53",
            lambda D: hmean(D, q, "cobalt_committed_wire_bytes", KB) / D[q]["duration_secs"],
            f"{q} wire mean /1e3 / .duration_secs",
            "",
        ),
        (
            wire,
            "1/min wire KB (amend_20tps mean)",
            "1,222",
            lambda D: hmean(D, a20, "cobalt_committed_wire_bytes", KB),
            f"{a20} .validators[*].cobalt_committed_wire_bytes mean /1e3",
            "",
        ),
        (
            wire,
            "1/min KB/s",
            "9.77",
            lambda D: hmean(D, a20, "cobalt_committed_wire_bytes", KB) / D[a20]["duration_secs"],
            f"{a20} wire mean /1e3 / .duration_secs",
            "",
        ),
        (
            wire,
            "quiet Cobalt TCP MB min (3 rates)",
            "0.83",
            lambda D: min(hmean(D, f"quiet_{r}tps", "tcp_bytes_sent_cobalt", MB) for r in (1, 5, 20)),
            "min over quiet_* of mean .tcp_bytes_sent_cobalt /1e6",
            "",
        ),
        (
            wire,
            "quiet Cobalt TCP MB max (3 rates)",
            "0.90",
            lambda D: max(hmean(D, f"quiet_{r}tps", "tcp_bytes_sent_cobalt", MB) for r in (1, 5, 20)),
            "max over quiet_* of mean .tcp_bytes_sent_cobalt /1e6",
            "",
        ),
        (
            wire,
            "1/min Cobalt TCP MB min (3 rates)",
            "3.36",
            lambda D: min(hmean(D, f"amend_{r}tps", "tcp_bytes_sent_cobalt", MB) for r in (1, 5, 20)),
            "min over amend_* of mean .tcp_bytes_sent_cobalt /1e6",
            "",
        ),
        (
            wire,
            "1/min Cobalt TCP MB max (3 rates)",
            "7.32",
            lambda D: max(hmean(D, f"amend_{r}tps", "tcp_bytes_sent_cobalt", MB) for r in (1, 5, 20)),
            "max over amend_* of mean .tcp_bytes_sent_cobalt /1e6",
            "",
        ),
        (
            wire,
            "TCP/wire ratio min (6 fresh ON)",
            "4",
            lambda D: min(ratio(D, s) for s in on),
            "min over 6 fresh ON of mean tcp_bytes_sent_cobalt / mean wire",
            "",
        ),
        (
            wire,
            "TCP/wire ratio max (6 fresh ON)",
            "6",
            lambda D: max(ratio(D, s) for s in on),
            "max over 6 fresh ON of mean tcp_bytes_sent_cobalt / mean wire",
            "",
        ),
        (
            "(`50` slots = `900`",
            "50-slot prepopulated frames",
            "900",
            lambda D: D[FP50Q]["prepop_stored_frames"],
            f"{FP50Q}.prepop_stored_frames",
            "",
        ),
        (
            "(`50` slots = `900`",
            "100-slot prepopulated frames",
            "1,800",
            lambda D: D[FP100]["prepop_stored_frames"],
            f"{FP100}.prepop_stored_frames",
            "",
        ),
        (
            "(`50` slots = `900`",
            "4 x 3.67 MiB CHECKs = MiB",
            "14.4",
            lambda D: None,
            "-",
            "MAX_CHECK_BYTES is a code constant: 4 x 3,674,755 B = 14.02 MiB = 14.70 MB",
        ),
    ]
    return out


# ---- PR #962 BEFORE column: metric label -> list of (item, fn(D, s), path template) ----
def before_spec():
    def hrange(key, div, f):
        return lambda D, s: f(vals(D[s], key, div))

    ratified = [
        ("new_ratified", new_ratified, "{h}.cobalt_ratified_slots min - .prepop_pruned_slots"),
        ("expected_amendments", lambda D, s: None, "-"),
    ]
    return {
        "Offered / Acc / Ref / Final": [
            ("offered", lambda D, s: D[s]["offered"], ".offered"),
            ("accepted", lambda D, s: D[s]["accepted"], ".accepted"),
            ("refused", lambda D, s: D[s]["refused"], ".refused"),
            ("finalized", lambda D, s: D[s]["finalized"], ".finalized"),
            ("achieved_final_tps", lambda D, s: D[s]["achieved_final_tps"], ".achieved_final_tps"),
        ],
        "Cobalt CPU median (range)": [
            (
                "cobalt_cpu_median_s",
                hrange("cobalt_cpu_ms", 1000, statistics.median),
                "{h}.cobalt_cpu_ms median /1000",
            ),
            ("cobalt_cpu_min_s", hrange("cobalt_cpu_ms", 1000, min), "{h}.cobalt_cpu_ms min /1000"),
            ("cobalt_cpu_max_s", hrange("cobalt_cpu_ms", 1000, max), "{h}.cobalt_cpu_ms max /1000"),
        ],
        "Cobalt blocks / L1 blocks": [
            (
                "cobalt_blocks_min",
                hrange("cobalt_blocks_committed", 1, min),
                "{h}.cobalt_blocks_committed min",
            ),
            (
                "cobalt_blocks_max",
                hrange("cobalt_blocks_committed", 1, max),
                "{h}.cobalt_blocks_committed max",
            ),
            ("l1_blocks", lambda D, s: D[s]["blocks_produced"], ".blocks_produced"),
        ],
        "Loadavg (start -> end 1m)": [
            ("loadavg_before_1m", lambda D, s: load1(D[s]["loadavg_before"]), ".loadavg_before[0]"),
            ("loadavg_after_1m", lambda D, s: load1(D[s]["loadavg_after"]), ".loadavg_after[0]"),
        ],
        "Payment finality p50 / p95 (vs OFF)": [
            ("finality_p50", lambda D, s: D[s]["payment_finality"]["p50_ms"], ".payment_finality.p50_ms"),
            ("finality_p95", lambda D, s: D[s]["payment_finality"]["p95_ms"], ".payment_finality.p95_ms"),
        ],
        "New amendments ratified / listed": ratified,
        "New amendments ratified": ratified,
        "end snapshot bytes": [
            (
                "snapshot_min_MiB",
                hrange("cobalt_snapshot_bytes", MIB, min),
                "{h}.cobalt_snapshot_bytes min /2^20",
            ),
            (
                "snapshot_max_MiB",
                hrange("cobalt_snapshot_bytes", MIB, max),
                "{h}.cobalt_snapshot_bytes max /2^20",
            ),
        ],
    }


def explain(D, row):
    """Candidate definitions the printed number does equal, for MISMATCH rows (never changes the class)."""
    s, item, doc = row["scenario"], row["item"], row["doc"]

    def eq(x):
        return classify(doc, x)[0] in ("MATCH", "ROUNDING")

    out = []
    if s in D:
        d = D[s]
        if "median" in item:
            x = statistics.median_high(vals(d, "cobalt_cpu_ms", 1000))
            if eq(x):
                out.append(f"equals statistics.median_high (upper middle of {len(honest(d))}) {x:.2f}")
        if "snapshot" in item:
            f = min if "min" in item else max
            for lab, div in (("decimal MB", MB), ("KiB/1000", 1024 * 1000)):
                x = f(vals(d, "cobalt_snapshot_bytes", div))
                if eq(x):
                    out.append(f"equals {lab} {x:.2f}")
        if item == "ratified":
            xs = [v["cobalt_ratified_slots"] for v in d["validators"]]
            out.append(f"ratified per validator {xs}")
    if item == "honest stored snapshot max MiB":
        x = max(vals(D[FMC], "cobalt_snapshot_bytes", 1024 * 1000))
        if eq(x):
            out.append(f"equals KiB/1000 {x:.2f} (the per-validator table prints 14445 KB)")
    if item == "honest RSS min MB" and doc == "679":
        xs = sorted(vals(D[FMC], "rss_kb_total", 1024))
        out.append(
            f"honest RSS sorted {[round(x) for x in xs]}: 679 is the 2nd lowest; validator-0 is {xs[0]:.0f}"
        )
    if item == "100-slot prepopulated snapshot MiB":
        d = D[FP100]
        x = mean(vals(d, "cobalt_snapshot_bytes", MIB))
        pb = d["prepop_snapshot_bytes"]
        out.append(f"prepop = {pb / MIB:.2f} MiB / {pb / MB:.2f} MB; mean end snapshot = {x:.2f} MiB")
    if item.startswith("TCP/wire ratio"):
        r = ", ".join(f"{k} {ratio(D, k):.2f}" for k in FRESH if not k.startswith("off"))
        out.append(f"ratios {r}")
    return "; ".join(out)


def table_rows(lines, D):
    rows, fails = [], []
    mspec, pspec = matrix_spec(), pervalidator_spec()
    section = None
    for ln, line in enumerate(lines, 1):
        if line.startswith("### "):
            if line.startswith("### Matrix"):
                section = "matrix"
            elif line.startswith("### Per-Validator"):
                section = "pervalidator"
            else:
                section = None
            continue
        if section is None or not line.startswith("| `"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        scen = cells[0].strip("`")
        if scen not in D:
            fails.append(f"doc:{ln}: unknown scenario {scen!r}")
            continue
        d = D[scen]
        if section == "matrix":
            for col, items in mspec.items():
                if col == 6 and cells[col] == "baseline":
                    cls = "MATCH" if d["cobalt_mode"] == "Off" else "MISMATCH"
                    rows.append(
                        dict(src="doc", line=ln, scenario=scen, item="slowdown baseline", doc="baseline",
                             derived="cobalt_mode=" + d["cobalt_mode"], path=f"{scen}.cobalt_mode", cls=cls,
                             note="")
                    )  # fmt: skip
                    continue
                got = nums(cells[col])
                if len(got) != len(items):
                    fails.append(
                        f"doc:{ln} col {col}: {len(got)} numbers for {len(items)} items: {cells[col]!r}"
                    )
                    continue
                for (item, fn, path), txt in zip(items, got, strict=True):
                    cls, shown = classify(txt, fn(D, scen))
                    rows.append(
                        dict(src="doc", line=ln, scenario=scen, item=item, doc=txt, derived=shown,
                             path=f"{scen}{path.format(h=hpath(d))}", cls=cls, note="")
                    )  # fmt: skip
        else:
            vname = cells[1].strip("`")
            v = next((x for x in d["validators"] if x["validator"] == vname), None)
            if v is None:
                fails.append(f"doc:{ln}: unknown validator {vname!r}")
                continue
            vi = d["validators"].index(v)
            for col, items in pspec.items():
                got = nums(cells[col])
                if len(got) != len(items):
                    fails.append(
                        f"doc:{ln} col {col}: {len(got)} numbers for {len(items)} items: {cells[col]!r}"
                    )
                    continue
                for (item, fn, path), txt in zip(items, got, strict=True):
                    cls, shown = classify(txt, fn(v))
                    rows.append(
                        dict(src="doc", line=ln, scenario=scen, item=f"{vname} {item}", doc=txt,
                             derived=shown,
                             path=f"{scen}.validators[{vi}]{path}", cls=cls, note="")
                    )  # fmt: skip
    return rows, fails


def prose_rows(lines, D, claims):
    rows, fails = [], []
    for anchor, item, txt, fn, path, note in claims:
        hits = [i for i, line in enumerate(lines, 1) if anchor in line]
        if not hits:
            fails.append(f"anchor not found: {anchor!r}")
            continue
        ln = hits[0]
        plain = lines[ln - 1].replace("`", "").replace("*", "")
        if txt.lstrip("+") not in plain:
            fails.append(f"doc:{ln}: printed number {txt!r} not on the line ({item})")
            continue
        cls, shown = classify(txt, fn(D))
        rows.append(
            dict(
                src="doc",
                line=ln,
                scenario="-",
                item=item,
                doc=txt,
                derived=shown,
                path=path,
                cls=cls,
                note=note,
            )
        )
    return rows, fails


def before_rows(lines, D):
    rows, fails = [], []
    spec = before_spec()
    scen = None
    started = False
    for ln, line in enumerate(lines, 1):
        if "| BEFORE (" in line:
            started = True
            continue
        if not started:
            continue
        if not line.startswith("|"):
            if rows:
                break
            continue
        if re.fullmatch(r"[-:| ]+", line.strip()):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0]:
            scen = cells[0].strip("`")
        metric = cells[1].replace("Honest ", "", 1)
        if scen not in D or metric not in spec:
            fails.append(f"pr962:{ln}: no spec for {scen!r} / {cells[1]!r}")
            continue
        items = spec[metric]
        if metric == "Cobalt blocks / L1 blocks" and "–" not in cells[2]:
            items = [items[0], items[2]]
        got = nums(cells[2])
        if len(got) != len(items):
            fails.append(f"pr962:{ln}: {len(got)} numbers for {len(items)} items: {cells[2]!r}")
            continue
        d = D[scen]
        for (item, fn, path), txt in zip(items, got, strict=True):
            cls, shown = classify(txt, fn(D, scen))
            note = (
                "the scheduled amendment count (1/min over 125 s) is not a JSON field" if path == "-" else ""
            )
            full = f"{scen}{path.format(h=hpath(d))}" if path != "-" else "-"
            rows.append(
                dict(
                    src="pr962",
                    line=ln,
                    scenario=scen,
                    item=item,
                    doc=txt,
                    derived=shown,
                    path=full,
                    cls=cls,
                    note=note,
                )
            )
    if not started:
        fails.append("pr962: no BEFORE table found")
    return rows, fails


def run_all(D, doc_lines, pr_lines):
    rows, fails = [], []
    for r, f in (
        table_rows(doc_lines, D),
        prose_rows(doc_lines, D, prose_claims()),
        before_rows(pr_lines, D),
    ):
        rows += r
        fails += f
    for r in rows:
        if r["cls"] == "MISMATCH" and not r["note"]:
            r["note"] = explain(D, r)
    for i, r in enumerate(rows, 1):
        r["id"] = f"C{i:03d}"
    return rows, fails


def read_lines(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().split("\n")


COLS = ("id", "src", "line", "scenario", "item", "doc", "derived", "path", "cls", "note")


def cmd_claims(jdir, docp, prp, outp):
    D = load_dir(jdir)
    rows, fails = run_all(D, read_lines(docp), read_lines(prp))
    with open(outp, "w", encoding="utf-8") as fh:
        fh.write("\t".join(COLS) + "\n")
        for r in rows:
            fh.write("\t".join(str(r[c]) if r[c] != "" else "-" for c in COLS) + "\n")
    for f in fails:
        print(f"CHECK FAIL {f}")
    print(f"json files: {len(D)}; claim rows: {len(rows)}")
    for src in ("doc", "pr962", "all"):
        sel = [r for r in rows if src == "all" or r["src"] == src]
        counts = " ".join(
            f"{c}={sum(r['cls'] == c for r in sel)}" for c in ("MATCH", "ROUNDING", "MISMATCH", "NOT-IN-DATA")
        )
        print(f"COUNTS {src:5s} total={len(sel)} {counts}")
    for cls in ("MISMATCH", "ROUNDING", "NOT-IN-DATA"):
        print(f"\n{cls} rows (id source:line | scenario | item | printed | derived | JSON path | note):")
        for r in rows:
            if r["cls"] == cls:
                print(f"  {r['id']} {r['src']}:{r['line']} | {r['scenario']} | {r['item']} | {r['doc']}"
                      f" | {r['derived']}"
                      f" | {r['path']} | {r['note'] or '-'}")  # fmt: skip
    print(f"\nRESULT fails={len(fails)}")
    return 0 if not fails else 1


def mutate_json(D, scen, path):
    """Copy of D with the JSON field a row was derived from scaled (x1.37 + 1, so zeros move too)."""
    D2 = copy.deepcopy(D)
    d = D2[scen]
    key = path.split(" ")[0]
    vkey = re.search(r"validators\[[^\]]*\]\.([a-z_]+)", key)
    if vkey:
        for v in d["validators"]:
            v[vkey.group(1)] = v[vkey.group(1)] * 1.37 + 1
        return D2
    m = re.match(r"^\.([a-z_]+)(?:\.([a-z0-9_]+))?", key)
    if m is None:
        return None
    k1, k2 = m.groups()
    if k2:
        d[k1][k2] = d[k1][k2] * 1.37 + 1
    elif isinstance(d[k1], str):
        t = d[k1].split()
        try:
            t[0] = f"{float(t[0]) + 1.11:.2f}"
        except ValueError:
            t[0] += "-mutated"
        d[k1] = " ".join(t)
    else:
        d[k1] = d[k1] * 1.37 + 1
    return D2


def mutate_all(D):
    """Copy of D with every leaf changed, h = crc32(scenario/field): numbers x * (2 + h % 997 / 100),
    zeros 123457 + h % 1000, loadavg first token + 1.11, other strings suffixed (names and rate_tps kept)."""

    def walk(x, scen, field):
        if isinstance(x, dict):
            return {k: walk(v, scen, k) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v, scen, field) for v in x]
        if isinstance(x, bool) or x is None or field == "rate_tps":  # rate_tps keys the off_<rate>tps lookup
            return x
        if isinstance(x, (int, float)):
            h = zlib.crc32(f"{scen}/{field}".encode())
            return x * (2 + h % 997 / 100) if x else 123457 + h % 1000
        if field.startswith("loadavg"):
            t = x.split()
            t[0] = f"{float(t[0]) + 1.11:.2f}"
            return " ".join(t)
        if field in ("validator", "scenario"):
            return x
        return x + "-mutated"

    return {s: walk(d, s, "") for s, d in D.items()}


def cmd_controls(jdir, docp, prp):
    D = load_dir(jdir)
    doc_lines, pr_lines = read_lines(docp), read_lines(prp)
    rows, fails = run_all(D, doc_lines, pr_lines)
    nfail = len(fails)
    for f in fails:
        print(f"CHECK FAIL baseline: {f}")
    # A. one single-field JSON-mutation control per derivation rule (table column item / BEFORE item), on
    #    the first MATCH or ROUNDING row of that rule whose value is non-zero: that row must become MISMATCH.
    seen, nctl = set(), 0
    for r in rows:
        if r["cls"] not in ("MATCH", "ROUNDING") or r["path"] == "-" or r["scenario"] == "-":
            continue
        if r["derived"].lstrip("+-").replace("0", "").replace(".", "") == "":
            continue
        rule = (r["src"], r["item"].split(" ", 1)[-1] if r["item"].startswith("validator-") else r["item"])
        if rule in seen:
            continue
        seen.add(rule)
        D2 = mutate_json(D, r["scenario"], r["path"][len(r["scenario"]) :])
        if D2 is None:
            print(f"CHECK FAIL control A {r['id']} {r['src']}:{r['line']} {r['item']}: path not mutable")
            nfail += 1
            continue
        r2 = next(x for x in run_all(D2, doc_lines, pr_lines)[0] if x["id"] == r["id"])
        nctl += 1
        ok = r2["cls"] == "MISMATCH" and r2["item"] == r["item"]
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control A {r['id']} {r['src']}:{r['line']} {r['scenario']}"
              f" {r['item']}:"
              f" {r['cls']} -> {r2['cls']} (derived {r['derived']} -> {r2['derived']})")  # fmt: skip
        nfail += 0 if ok else 1
    # B. every JSON leaf mutated at once, non-uniformly (see mutate_all): every MATCH/ROUNDING row (tables,
    #    prose, BEFORE) must become MISMATCH.
    D2 = mutate_all(D)
    rows2, _ = run_all(D2, doc_lines, pr_lines)
    by_id = {x["id"]: x for x in rows2}
    nb = nstay = 0
    for r in rows:
        if r["cls"] not in ("MATCH", "ROUNDING"):
            continue
        nb += 1
        r2 = by_id.get(r["id"])
        if r2 is None or r2["item"] != r["item"] or r2["cls"] != "MISMATCH":
            nstay += 1
            print(f"CHECK FAIL control B {r['id']} {r['src']}:{r['line']} {r['item']}: {r['cls']} -> "
                  f"{r2['cls'] if r2 else 'missing'}")  # fmt: skip
    print(f"CHECK {'ok  ' if nstay == 0 else 'FAIL'} control B: {nb} MATCH/ROUNDING rows ->"
          f" {nb - nstay} MISMATCH"
          " on the all-leaf mutated copy")  # fmt: skip
    nfail += 1 if nstay else 0
    # C. document side: every MATCH row's printed number shifted by +10 units of its last digit must MISMATCH.
    nb = nbad = 0
    for r in rows:
        if r["cls"] != "MATCH" or r["doc"] == "baseline":
            continue
        dec = decimals(r["doc"])
        bumped = f"{float(r['doc'].replace(',', '')) + 10 * 10**-dec:.{dec}f}"
        nb += 1
        if classify(bumped, float(r["derived"]))[0] != "MISMATCH":
            nbad += 1
            print(f"CHECK FAIL control C {r['id']} {r['src']}:{r['line']} {r['item']}: {bumped} not MISMATCH")
    print(f"CHECK {'ok  ' if nbad == 0 else 'FAIL'} control C: {nb} MATCH rows, printed number +10"
          " last-digit units"
          f" -> {nb - nbad} MISMATCH")  # fmt: skip
    nfail += 1 if nbad else 0
    # D. classifier boundaries (hand-computed)
    for txt, x, want in (
        ("1.53", 1.5277, "MATCH"),
        ("148.6", 148.672, "ROUNDING"),
        ("148.6", 148.72, "MISMATCH"),
        ("0", 0, "MATCH"),
        ("2,500", 2500, "MATCH"),
        ("2", 1, "MISMATCH"),
        ("-3.2", -3.24, "MATCH"),
        ("+17.0", 17.04, "MATCH"),
        ("14.4", 14.106, "MISMATCH"),
        ("45", None, "NOT-IN-DATA"),
    ):
        got = classify(txt, x)[0]
        ok = got == want
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control D classify({txt!r}, {x}) = {got} (want {want})")
        nfail += 0 if ok else 1
    print(f"JSON-mutation controls run: {nctl}")
    print(f"\nRESULT fails={nfail}")
    return 0 if nfail == 0 else 1


def main(argv):
    if len(argv) == 6 and argv[1] == "claims":
        return cmd_claims(*argv[2:])
    if len(argv) == 5 and argv[1] == "controls":
        return cmd_controls(*argv[2:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
