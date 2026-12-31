#!/usr/bin/env python3
"""Re-derive every number in PR #968's evidence document and PR body from the 4 committed after-run JSON files
(head 53d416a4, commit e066ca43, real ext4) and the 4 pinned before-run JSON files they are compared with
(benchmarks/cobalt-v2-load-2026-12-30/ at base e066ca43, commit 82ada8a9, tmpfs). Stdlib only.

Usage:
  rederive.py claims   <after dir> <before dir> <evidence doc> <pr body> <wire.rs> <out.tsv>
  rederive.py controls <after dir> <before dir> <evidence doc> <pr body> <wire.rs>

Classes (one row per printed number):
  MATCH         the derived value formatted at the printed number's decimals equals the printed number
                (for numbers printed with "~", one unit of the last printed digit either way is allowed)
  MISMATCH      anything else; the note gives the gap and, when one fits, what the printed number does equal
  UNVERIFIABLE  no committed JSON field (or code constant) carries the number: host facts, harness parameters,
                timestamps, pre-run predictions (the note then gives the measured outcome)
Derivation rules (README): honest validators = validator-0..4 when fault_mode != None, else all 6; per-scenario
ranges are honest min-max; bytes: MB = 1e6, KB = 1e3, KiB = 2^10, MiB = 2^20, GB = 1e9; RSS = rss_kb_total/1024
MiB; slowdown = (x - x_off) / x_off * 100 against the SAME build's off_20tps; speed-up range = before min / after
max .. before max / after min of honest cobalt_cpu_ms; new amendments = honest min ratified - prepop_pruned_slots.
Every numeric token on every non-code line of both documents must be claimed by a catalog phrase, a table cell
or an explicit not-a-claim entry; any leftover token is a harness failure (coverage), as are anchors or printed
numbers not found. `claims` ends with "RESULT fails=N" (harness failures only). A MISMATCH is a finding about
the PR, not a harness failure.
"""

# ruff: noqa: E501  (catalog phrases are verbatim document text and stay on one line)
import copy
import json
import os
import re
import sys
import zlib

MB, KB, KIB, MIB, GB = 1e6, 1e3, 2**10, 2**20, 1e9
NUM = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?")
OFF, P50, P100, FMC = (
    "off_20tps",
    "full_pruned_50_amend_20tps",
    "full_pruned_100_amend_20tps",
    "fault_max_flood_confirmed_20tps",
)
SCEN = (OFF, P50, P100, FMC)
BUILD = {"e066ca43": "A", "82ada8a9": "B"}  # A = after (PR head JSON), B = before (pinned 2026-12-30 JSON)
DIVS = {MB: "1e6", KIB: "1024", MIB: "2^20", 1000: "1000", GB: "1e9"}
JDIR = {"A": "benchmarks/cobalt-v2-main-e066ca43-2026-12-31", "B": "benchmarks/cobalt-v2-load-2026-12-30"}


def load_dir(path):
    out = {}
    for s in SCEN:
        with open(os.path.join(path, s + ".json"), encoding="utf-8") as fh:
            out[s] = json.load(fh)
    return out


def honest(d):
    return d["validators"] if d["fault_mode"] == "None" else d["validators"][:5]


def hpath(d):
    return "validators[*]" if d["fault_mode"] == "None" else "validators[0..4]"


def jp(side, s, rest):
    return f"{side}:{s}.{rest}"


def vals(D, side, s, key, div=1.0):
    return [v[key] / div for v in honest(D[side][s])]


def speed(D, s):
    b, a = vals(D, "B", s, "cobalt_cpu_ms"), vals(D, "A", s, "cobalt_cpu_ms")
    return min(b) / max(a), max(b) / min(a)


def slow(D, side, s, q):
    x, off = D[side][s]["payment_finality"][q], D[side][OFF]["payment_finality"][q]
    return (x - off) / off * 100


def new_amend(D, side, s):
    return min(vals(D, side, s, "cobalt_ratified_slots")) - D[side][s]["prepop_pruned_slots"]


def scheduled(D, side, s):
    """Amendments the OnAmendPerMin schedule offers in the run (t = 15 s, then every 60 s, before duration_secs)."""
    d = D[side][s]
    return 0 if d["cobalt_mode"] == "Off" else len(range(15, d["duration_secs"], 60))


def verdict(D, side, s):
    d = D[side][s]
    if d["cobalt_mode"] == "Off":
        return "baseline"
    ok = (
        new_amend(D, side, s) == scheduled(D, side, s)
        and min(vals(D, side, s, "cobalt_amendments_listed")) == scheduled(D, side, s)
        and min(vals(D, side, s, "cobalt_blocks_committed")) == d["blocks_produced"]
        and slow(D, side, s, "p50_ms") < 20
        and slow(D, side, s, "p95_ms") < 20
    )
    return "PASS" if ok else "stalled"


def decimals(txt):
    t = txt.replace(",", "")
    return len(t.split(".")[1]) if "." in t else 0


def num(txt):
    return float(txt.replace(",", ""))


def classify(txt, exact, approx=False):
    """-> (class, shown, note). exact None = UNVERIFIABLE."""
    if exact is None:
        return "UNVERIFIABLE", "-", ""
    if isinstance(exact, str):
        return ("MATCH" if exact == txt else "MISMATCH"), exact, ""
    dec = decimals(txt)
    shown = f"{exact:.{dec}f}"
    if shown in ("-0", "-0.0", "-0.00"):
        shown = shown[1:]
    doc = num(txt)
    if float(shown) == doc:
        return "MATCH", shown, ""
    if approx and abs(exact - doc) <= 10**-dec + 1e-9:
        return "MATCH", shown, f"approximate (~), within one last-digit unit of {exact:.{dec + 2}f}"
    gap = abs(float(shown) - doc) / 10**-dec
    note = f"off by {gap:.0f} unit(s) of the last printed digit (exact {exact:.{dec + 2}f})"
    return "MISMATCH", shown, note


# ---------------------------------------------------------------------------------------------- tables (doc)
def rng(key, div, f):
    return lambda D, side, s: f(vals(D, side, s, key, div))


def top(key, sub=None):
    return lambda D, side, s: D[side][s][key] if sub is None else D[side][s][key][sub]


def doc_matrix_spec():
    """column -> list of (item, fn(D, side, s), path); a 'range' item takes one or two printed numbers."""
    return {
        2: [
            ("offered", top("offered"), "offered"),
            ("accepted", top("accepted"), "accepted"),
            ("refused", top("refused"), "refused"),
            ("finalized", top("finalized"), "finalized"),
            ("achieved_final_tps", top("achieved_final_tps"), "achieved_final_tps"),
        ],
        3: [
            ("blocks", top("blocks_produced"), "blocks_produced"),
            ("range cobalt_blocks", "cobalt_blocks_committed", 1),
        ],
        4: [
            ("finality_p50_ms", top("payment_finality", "p50_ms"), "payment_finality.p50_ms"),
            ("finality_p95_ms", top("payment_finality", "p95_ms"), "payment_finality.p95_ms"),
        ],
        5: "slowdown",
        6: [("range cobalt_cpu_s", "cobalt_cpu_ms", 1000), ("speedup", None, None)],
        7: [("range cobalt_write_MB", "cobalt_io_write_bytes", MB)],
        8: [("range cobalt_tcp_MB", "tcp_bytes_sent_cobalt", MB)],
        9: [("range snapshot_KiB", "cobalt_snapshot_bytes", KIB)],
        10: [("range rss_MiB", "rss_kb_total", 1024)],
        11: "listed_ratified",
    }


def pv_spec():
    def f(key, div):
        return lambda v: v[key] / div

    return {
        2: [("chain_cpu_s", f("chain_cpu_ms", 1000), "chain_cpu_ms /1000")],
        3: [("cobalt_cpu_s", f("cobalt_cpu_ms", 1000), "cobalt_cpu_ms /1000")],
        4: [("cobalt_blocks", f("cobalt_blocks_committed", 1), "cobalt_blocks_committed")],
        5: [("cobalt_write_MB", f("cobalt_io_write_bytes", MB), "cobalt_io_write_bytes /1e6")],
        6: [("cobalt_tcp_MB", f("tcp_bytes_sent_cobalt", MB), "tcp_bytes_sent_cobalt /1e6")],
        7: [("wire_KiB", f("cobalt_committed_wire_bytes", KIB), "cobalt_committed_wire_bytes /1024")],
        8: [("snapshot_KiB", f("cobalt_snapshot_bytes", KIB), "cobalt_snapshot_bytes /1024")],
        9: [("rss_MiB", f("rss_kb_total", 1024), "rss_kb_total /1024")],
        10: [
            ("listed", f("cobalt_amendments_listed", 1), "cobalt_amendments_listed"),
            ("ratified", f("cobalt_ratified_slots", 1), "cobalt_ratified_slots"),
            ("flood_frames", f("flood_frames_sent", 1), "flood_frames_sent"),
            ("flood_MiB", f("flood_bytes_sent", MIB), "flood_bytes_sent /2^20"),
            ("flood_MB", f("flood_bytes_sent", MB), "flood_bytes_sent /1e6"),
            ("flood_reconnects", f("flood_reconnects", 1), "flood_reconnects"),
        ],
    }


def cells_of(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def nums(cell):
    return NUM.findall(cell.replace("`", "").replace("*", ""))


def mkrow(src, ln, scen, item, txt, exact, path, approx=False, note="", pos=None):
    cls, shown, n2 = classify(txt, exact, approx)
    return dict(src=src, line=ln, scenario=scen, item=item, doc=txt, derived=shown, path=path, cls=cls,
                note="; ".join(x for x in (note, n2) if x), pos=pos)  # fmt: skip


def range_rows(D, src, ln, side, s, item, key, div, got):
    """got = 1 or 2 printed numbers: 2 -> min, max; 1 -> the single number must hold for min AND max."""
    xs = vals(D, side, s, key, div)
    path = jp(side, s, f"{hpath(D[side][s])}.{key}" + (f" /{DIVS.get(div, div)}" if div != 1 else ""))
    name = item.split(" ", 1)[1]
    if len(got) == 2:
        return [mkrow(src, ln, s, f"{name} min", got[0], min(xs), path + " min"),
                mkrow(src, ln, s, f"{name} max", got[1], max(xs), path + " max")]  # fmt: skip
    r = mkrow(src, ln, s, f"{name} (single)", got[0], min(xs), path + " min")
    if r["cls"] == "MATCH" and classify(got[0], max(xs))[0] != "MATCH":
        r["cls"], r["derived"] = "MISMATCH", f"{r['derived']}..{classify(got[0], max(xs))[1]}"
        r["note"] = "printed as one value but the honest range is wider at this precision"
    return [r]


def speed_rows(D, src, ln, s, got, label="speedup"):
    lo, hi = speed(D, s)
    path = f"B:{s}.{hpath(D['B'][s])}.cobalt_cpu_ms min|max / A:{s}.{hpath(D['A'][s])}.cobalt_cpu_ms max|min"
    return [mkrow(src, ln, s, f"{label} min x", got[0], lo, path),
            mkrow(src, ln, s, f"{label} max x", got[1], hi, path)]  # fmt: skip


def listed_ratified_rows(D, src, ln, side, s, cell):
    got = nums(cell)
    if len(got) != 2:
        return None
    h = hpath(D[side][s])
    rows = [
        mkrow(src, ln, s, "listed (honest min)", got[0], min(vals(D, side, s, "cobalt_amendments_listed")),
              jp(side, s, f"{h}.cobalt_amendments_listed min")),
        mkrow(src, ln, s, "ratified (honest min)", got[1], min(vals(D, side, s, "cobalt_ratified_slots")),
              jp(side, s, f"{h}.cobalt_ratified_slots min")),
    ]  # fmt: skip
    m = re.search(r"\((PASS|stalled)", cell)
    if m:
        rows.append(mkrow(src, ln, s, "verdict word", m.group(1), verdict(D, side, s),
                          jp(side, s, "verdict rule (README)")))  # fmt: skip
    return rows


def doc_tables(lines, D):
    rows, fails = [], []
    spec, pspec = doc_matrix_spec(), pv_spec()
    section = None
    for ln, line in enumerate(lines, 1):
        if line.startswith("### "):
            section = (
                "matrix"
                if line.startswith("### Before")
                else "pv"
                if line.startswith("### Per-Validator")
                else None
            )
            continue
        if section is None or not line.startswith("| `"):
            continue
        cells = cells_of(line)
        s = cells[0].strip("`")
        if s not in SCEN:
            fails.append(f"doc:{ln}: unknown scenario {s!r}")
            continue
        if section == "matrix":
            side = next((v for k, v in BUILD.items() if k in cells[1]), None)
            if side is None:
                fails.append(f"doc:{ln}: no build in {cells[1]!r}")
                continue
            for col, items in spec.items():
                cell = cells[col]
                got = nums(cell)
                if items == "slowdown":
                    if cell == "baseline":
                        rows.append(mkrow("doc", ln, s, "slowdown baseline", "baseline", verdict(D, side, s),
                                          jp(side, s, "cobalt_mode")))  # fmt: skip
                        continue
                    if len(got) != 2:
                        fails.append(f"doc:{ln} col {col}: {cell!r}")
                        continue
                    for q, t in zip(("p50_ms", "p95_ms"), got, strict=True):
                        rows.append(mkrow("doc", ln, s, f"slowdown {q[:3]} %", t, slow(D, side, s, q),
                                          jp(side, s, f"payment_finality.{q} vs {side}:{OFF}")))  # fmt: skip
                    continue
                if items == "listed_ratified":
                    r = listed_ratified_rows(D, "doc", ln, side, s, cell)
                    if r is None:
                        fails.append(f"doc:{ln} col {col}: {cell!r}")
                    else:
                        rows += r
                    continue
                i = 0
                for it in items:
                    if it[0] == "speedup":
                        if i < len(got):
                            if len(got) - i != 2:
                                fails.append(f"doc:{ln} col {col}: speed-up numbers {got[i:]}")
                                break
                            rows += speed_rows(D, "doc", ln, s, got[i:])
                            i += 2
                        continue
                    if it[0].startswith("range "):
                        rest = len(got) - i - (2 if col == 6 and len(got) - i > 2 else 0)
                        k = 2 if rest >= 2 and ("–" in cell or "-" in cell.split("(")[0][1:]) else 1
                        if col == 3:
                            k = 2 if len(got) - i == 2 else 1
                        rows += range_rows(D, "doc", ln, side, s, it[0], it[1], it[2], got[i : i + k])
                        i += k
                        continue
                    if i >= len(got):
                        fails.append(f"doc:{ln} col {col}: missing number for {it[0]}")
                        break
                    rows.append(mkrow("doc", ln, s, it[0], got[i], it[1](D, side, s), jp(side, s, it[2])))
                    i += 1
                if i != len(got):
                    fails.append(f"doc:{ln} col {col}: {len(got)} numbers, {i} consumed: {cell!r}")
        else:
            vname = cells[1].strip("`").split("`")[0].strip()
            vs = D["A"][s]["validators"]
            v = next((x for x in vs if x["validator"] == vname), None)
            if v is None:
                fails.append(f"doc:{ln}: unknown validator {vname!r}")
                continue
            vi = vs.index(v)
            for col, items in pspec.items():
                got = nums(cells[col])
                if col == 10 and len(got) == 2:
                    items = items[:2]
                if len(got) != len(items):
                    fails.append(
                        f"doc:{ln} col {col}: {len(got)} numbers for {len(items)} items: {cells[col]!r}"
                    )
                    continue
                for (item, fn, path), t in zip(items, got, strict=True):
                    rows.append(
                        mkrow(
                            "doc", ln, s, f"{vname} {item}", t, fn(v), jp("A", s, f"validators[{vi}].{path}")
                        )
                    )
    return rows, fails


def body_table(lines, D):
    """PR body Key Results table: Scenario | Build & Disk | p50/p95 delta | CPU (+speed-up) | writes | blocks | L/R."""
    rows, fails = [], []
    for ln, line in enumerate(lines, 1):
        if not line.startswith("| `"):
            continue
        cells = cells_of(line)
        s = cells[0].strip("`")
        side = next((v for k, v in BUILD.items() if k in cells[1]), None)
        if s not in SCEN or side is None:
            fails.append(f"body:{ln}: unknown row {cells[:2]!r}")
            continue
        got = nums(cells[2])
        if len(got) != 2:
            fails.append(f"body:{ln} col 2: {cells[2]!r}")
        else:
            for q, t in zip(("p50_ms", "p95_ms"), got, strict=True):
                rows.append(mkrow("body", ln, s, f"slowdown {q[:3]} %", t, slow(D, side, s, q),
                                  jp(side, s, f"payment_finality.{q} vs {side}:{OFF}")))  # fmt: skip
        got = nums(cells[3])
        rows += range_rows(D, "body", ln, side, s, "range cobalt_cpu_s", "cobalt_cpu_ms", 1000, got[:2])
        if len(got) == 4:
            rows += speed_rows(D, "body", ln, s, got[2:])
        elif len(got) != 2:
            fails.append(f"body:{ln} col 3: {cells[3]!r}")
        got = nums(cells[4])
        rows += range_rows(D, "body", ln, side, s, "range cobalt_write_MB", "cobalt_io_write_bytes", MB, got)
        got = nums(cells[5])  # "421/540" or "499–542/542": cobalt blocks (range) / blocks_produced
        rows += range_rows(
            D, "body", ln, side, s, "range cobalt_blocks", "cobalt_blocks_committed", 1, got[:-1]
        )
        rows.append(mkrow("body", ln, s, "blocks", got[-1], D[side][s]["blocks_produced"],
                          jp(side, s, "blocks_produced")))  # fmt: skip
        r = listed_ratified_rows(D, "body", ln, side, s, cells[6])
        if r is None:
            fails.append(f"body:{ln} col 6: {cells[6]!r}")
        else:
            rows += r
    return rows, fails


# ---------------------------------------------------------------------------------------------- prose catalog
# Each entry: (phrase, anchor or None, kind, items). The phrase is searched in the line with backticks and
# asterisks removed; anchor (if given) must also be on the line. kind:
#   "D" derived: items = [(item, fn(D, W) -> value, path), ...] one per number in the phrase, in order
#   "U" unverifiable: items = reason (every number in the phrase gets an UNVERIFIABLE row)
#   "P" prediction: items = [(item, fn or None), ...]; class UNVERIFIABLE, note = measured outcome
#   "N" not a claim (identifier, cross-reference): no row; recorded in the coverage summary
def A(s, key, div=1.0):
    return vals_cache("A", s, key, div)


def vals_cache(side, s, key, div):
    return lambda D: vals(D, side, s, key, div)


def mn(f):
    return lambda D, W: min(f(D))


def mx(f):
    return lambda D, W: max(f(D))


def avg(f):
    return lambda D, W: sum(f(D)) / len(f(D))


def fld(side, s, key, div=1.0):
    return lambda D, W: D[side][s][key] / div


def dist(side, s, q):
    return lambda D, W: D[side][s]["payment_finality"][q]


def sd(side, s, q):
    return lambda D, W: slow(D, side, s, q)


def sp(s, i):
    return lambda D, W: speed(D, s)[i]


def cpu(side, s):
    f = vals_cache(side, s, "cobalt_cpu_ms", 1000)
    return [(f"{side} {s} cobalt_cpu_s min", mn(f), f"{side}:{s}.honest.cobalt_cpu_ms min /1000"),
            (f"{side} {s} cobalt_cpu_s max", mx(f), f"{side}:{s}.honest.cobalt_cpu_ms max /1000")]  # fmt: skip


def hr(side, s, key, div, unit):
    f = vals_cache(side, s, key, div)
    return [(f"{side} {s} {key} min {unit}", mn(f), f"{side}:{s}.honest.{key} min /{div:g}"),
            (f"{side} {s} {key} max {unit}", mx(f), f"{side}:{s}.honest.{key} max /{div:g}")]  # fmt: skip


def spd(s):
    p = f"B:{s} cobalt_cpu_ms min|max / A:{s} max|min (honest)"
    return [(f"{s} speed-up min x", sp(s, 0), p), (f"{s} speed-up max x", sp(s, 1), p)]


def spd_all():
    p = f"min over {P50},{P100} of speed-up min .. max of speed-up max"
    return [("50+100 speed-up min x", lambda D, W: min(speed(D, P50)[0], speed(D, P100)[0]), p),
            ("50+100 speed-up max x", lambda D, W: max(speed(D, P50)[1], speed(D, P100)[1]), p)]  # fmt: skip


def blocks_frac(side, s):
    return [(f"{side} {s} cobalt blocks (honest min)", mn(vals_cache(side, s, "cobalt_blocks_committed", 1)),
             f"{side}:{s}.honest.cobalt_blocks_committed min"),
            (f"{side} {s} blocks", fld(side, s, "blocks_produced"), f"{side}:{s}.blocks_produced")]  # fmt: skip


def amend(side, s):
    return [(f"{side} {s} new amendments", lambda D, W: new_amend(D, side, s),
             f"{side}:{s}.honest.cobalt_ratified_slots min - prepop_pruned_slots"),
            (f"{side} {s} scheduled amendments", lambda D, W: scheduled(D, side, s),
             f"{side}:{s}.cobalt_mode + duration_secs (t=15 s, every 60 s)")]  # fmt: skip


def pct_tracking(sides_scen):
    """100% L1 block tracking: min over the given runs of honest min cobalt blocks / blocks_produced * 100."""

    def f(D, W):
        return min(
            min(vals(D, side, s, "cobalt_blocks_committed")) / D[side][s]["blocks_produced"] * 100
            for side, s in sides_scen
        )

    return f


def pf(s):
    return [(f"A {s} finality p50 delta %", sd("A", s, "p50_ms"), f"A:{s}.payment_finality.p50_ms vs A:{OFF}"),
            (f"A {s} finality p95 delta %", sd("A", s, "p95_ms"), f"A:{s}.payment_finality.p95_ms vs A:{OFF}")]  # fmt: skip


def bar20(runs):
    def f(D, W):
        ok = all(slow(D, "A", s, q) < 20 for s in runs for q in ("p50_ms", "p95_ms"))
        return 20.0 if ok else -1.0  # the printed bar holds -> 20 (MATCH), else -1 (MISMATCH)

    return f


def hsum(side, s, key, div):
    return lambda D, W: sum(vals(D, side, s, key, div))


def wire_const(W):
    m = re.search(r"pub const MAX_CHECK_BYTES: usize = ([\d_]+) \+ (\d+) \* \(u16::MAX as usize\);", W)
    return (int(m.group(1).replace("_", "")) + int(m.group(2)) * 65535) if m else None


def flood(key, div=1.0):
    return lambda D, W: D["A"][FMC]["validators"][5][key] / div


def per_slot_kib(s):
    return lambda D, W: D["A"][s]["prepop_snapshot_bytes"] / D["A"][s]["prepop_pruned_slots"] / KIB


def rate(s, f):
    return lambda D, W: f(vals(D, "A", s, "cobalt_io_write_bytes", MB)) / D["A"][s]["duration_secs"]


def zero_drops(D, W):
    return float(max(v["cobalt_charge_drops"] for v in D["A"][FMC]["validators"]))


ADD = "pre-run prediction"


def catalog():
    c = []
    a = c.append
    # --- environment / harness parameters (doc 8-15)
    a(
        (
            "16-core",
            None,
            "D",
            [
                (
                    "cores (machine string)",
                    lambda D, W: float(re.search(r"(\d+) vCPU", D["A"][OFF]["machine"]).group(1)),
                    "A:*.machine",
                )
            ],
        )
    )
    a(
        (
            "16 vCPU",
            None,
            "D",
            [
                (
                    "vCPU (machine string)",
                    lambda D, W: float(re.search(r"(\d+) vCPU", D["A"][OFF]["machine"]).group(1)),
                    "A:*.machine",
                )
            ],
        )
    )
    a(("1 thread/core", None, "U", "host fact, not in the JSON"))
    a(("30 GiB", None, "U", "host fact, not in the JSON"))
    a(("7.0.0-44", None, "U", "host kernel, not in the JSON"))
    a(("x86_64", None, "N", "architecture name"))
    a(("/dev/sda1", None, "N", "device name"))
    a(("338G total, 99G available", None, "U", "host disk facts, not in the JSON"))
    a(("mode 0700", None, "U", "directory mode, not in the JSON"))
    a(("127.0.0.1", None, "N", "address"))
    a(
        (
            "6 separate validator sets",
            None,
            "D",
            [
                (
                    "validators per run",
                    lambda D, W: float(len(D["A"][OFF]["validators"])),
                    "A:*.validators length",
                )
            ],
        )
    )
    a(
        (
            "125 s per scenario",
            None,
            "D",
            [("duration_secs", fld("A", OFF, "duration_secs"), "A:*.duration_secs")],
        )
    )
    a(("20 tx/s", None, "D", [("rate_tps", fld("A", OFF, "rate_tps"), "A:*.rate_tps")]))
    a(("2,500 offered payments", None, "D", [("offered", fld("A", OFF, "offered"), "A:*.offered")]))
    a(("120 pre-funded", None, "U", "harness parameter (sender count), not in the JSON"))
    a(("ML-DSA-65", None, "N", "algorithm name"))
    a(("32 client threads", None, "U", "harness parameter, not in the JSON"))
    a(
        (
            "2 scheduled Cobalt amendments",
            None,
            "D",
            [
                (
                    "scheduled amendments",
                    lambda D, W: float(scheduled(D, "A", P50)),
                    "A:*.cobalt_mode + duration_secs",
                )
            ],
        )
    )
    a(("t = 15 s and t = 75 s", None, "U", "schedule times, not in the JSON"))
    a(("1 amendment/min", None, "U", "schedule rate (cobalt_mode OnAmendPerMin is a name, not a number)"))
    a(
        (
            "50 finished pruned slots, 4.35 MB",
            P50 + " (",
            "D",
            [
                ("prepop_pruned_slots", fld("A", P50, "prepop_pruned_slots"), f"A:{P50}.prepop_pruned_slots"),
                (
                    "prepop snapshot MB",
                    fld("A", P50, "prepop_snapshot_bytes", MB),
                    f"A:{P50}.prepop_snapshot_bytes /1e6",
                ),
            ],
        )
    )
    a(
        (
            "100 finished pruned slots, 8.67 MB",
            P100 + " (",
            "D",
            [
                (
                    "prepop_pruned_slots",
                    fld("A", P100, "prepop_pruned_slots"),
                    f"A:{P100}.prepop_pruned_slots",
                ),
                (
                    "prepop snapshot MB",
                    fld("A", P100, "prepop_snapshot_bytes", MB),
                    f"A:{P100}.prepop_snapshot_bytes /1e6",
                ),
            ],
        )
    )
    a(
        (
            "blasts 4 validly signed",
            None,
            "U",
            "per-burst CHECK count (harness), not in the JSON; flood_frames_sent is the total",
        )
    )
    a(
        (
            "MAX_CHECK_BYTES = 3,674,755 B / 3.50 MiB",
            None,
            "D",
            [
                ("MAX_CHECK_BYTES B", lambda D, W: float(wire_const(W)), "code wire.rs:24 @ e066ca43"),
                ("MAX_CHECK_BYTES MiB", lambda D, W: wire_const(W) / MIB, "code wire.rs:24 @ e066ca43 /2^20"),
            ],
        )
    )
    # --- cross-references / identifiers
    for p in (
        "#962",
        "#925",
        "Item #2",
        "v4",
        "v2",
        "COB-20 (4)",
        "slot-1",
        "p50",
        "p95",
        "L1",
        "GLM-5.4",
        "10^6",
        "2^10",
        "2^20",
        "6-validator",
        "65,535-pair",
    ):
        a((p, None, "N", "identifier / cross-reference / unit definition"))
    # --- predictions (doc 28-32)
    a(("2026-12-31T12:49:30Z", None, "U", "timestamp, not in the JSON"))
    a(("2,500 / 2,500 payments final (0 refused), ~500–560 blocks, finality p50 ~520–620 ms, p95 ~2,200–3,000 ms, honest CPU ~85–100 s", None, "P",
       [("finalized", fld("A", OFF, "finalized")), ("offered", fld("A", OFF, "offered")), ("refused", fld("A", OFF, "refused")),
        ("blocks lo", fld("A", OFF, "blocks_produced")), ("blocks hi", fld("A", OFF, "blocks_produced")),
        ("p50 lo", dist("A", OFF, "p50_ms")), ("p50 hi", dist("A", OFF, "p50_ms")),
        ("p95 lo", dist("A", OFF, "p95_ms")), ("p95 hi", dist("A", OFF, "p95_ms")),
        ("honest CPU lo", mn(vals_cache("A", OFF, "total_cpu_ms", 1000))), ("honest CPU hi", mx(vals_cache("A", OFF, "total_cpu_ms", 1000)))]))  # fmt: skip
    for s, n, mib, before, pr in (
        (P50, "50", "4.3", "150.6–151.9", ("~10–25 s", ">6×", "52 total", "< +10%")),
        (P100, "100", "8.6", "241.1–242.3", ("~12–30 s", ">8×", "102 total", "< +12%")),
    ):
        a(
            (
                f"({n} finished slots, ~{mib} MiB single-piece",
                s,
                "D",
                [
                    (f"{n} slots", fld("A", s, "prepop_pruned_slots"), f"A:{s}.prepop_pruned_slots"),
                    (
                        "B end snapshot MiB (honest max)",
                        mx(vals_cache("B", s, "cobalt_snapshot_bytes", MIB)),
                        f"B:{s}.honest.cobalt_snapshot_bytes max /2^20",
                    ),
                ],
            )
        )
        a((f"Cobalt CPU drops from {before} s", s + " (", "D", cpu("B", s)))
        a(
            (
                f"to {pr[0]} (",
                s + " (",
                "P",
                [
                    ("cobalt CPU lo", mn(vals_cache("A", s, "cobalt_cpu_ms", 1000))),
                    ("cobalt CPU hi", mx(vals_cache("A", s, "cobalt_cpu_ms", 1000))),
                ],
            )
        )
        a((pr[1], s + " (", "P", [("speed-up", lambda D, W, s=s: speed(D, s)[0])]))
        a(
            (
                "100% of L1 blocks",
                s + " (",
                "P",
                [("tracking %", lambda D, W, s=s: pct_tracking([("A", s)])(D, W))],
            )
        )
        a(
            (
                "ratifying & listing 2/2 new amendments",
                s + " (",
                "P",
                [
                    ("new", lambda D, W, s=s: float(new_amend(D, "A", s))),
                    ("scheduled", lambda D, W, s=s: float(scheduled(D, "A", s))),
                ],
            )
        )
        a(
            (
                f"({pr[2]} vs 0/2 stalled)",
                s + " (",
                "P",
                [
                    ("ratified total", mn(vals_cache("A", s, "cobalt_ratified_slots", 1))),
                    ("before new", lambda D, W, s=s: float(new_amend(D, "B", s))),
                    ("before scheduled", lambda D, W, s=s: float(scheduled(D, "B", s))),
                ],
            )
        )
        a(
            (
                f"finality p50 {pr[3]}, p95 < +20%",
                s + " (",
                "P",
                [("p50 delta", sd("A", s, "p50_ms")), ("p95 delta", sd("A", s, "p95_ms"))],
            )
        )
    a(
        (
            "single-piece ~4.3 MiB ext4 fsyncs",
            None,
            "D",
            [
                (
                    "B end snapshot MiB (honest max)",
                    mx(vals_cache("B", P50, "cobalt_snapshot_bytes", MIB)),
                    f"B:{P50}.honest.cobalt_snapshot_bytes max /2^20",
                )
            ],
        )
    )
    a(
        (
            "scale ~2× vs 50 slots",
            None,
            "P",
            [
                (
                    "write ratio 100/50 (honest mean)",
                    lambda D, W: (
                        sum(vals(D, "A", P100, "cobalt_io_write_bytes"))
                        / sum(vals(D, "A", P50, "cobalt_io_write_bytes"))
                    ),
                ),
                ("50 slots", fld("A", P50, "prepop_pruned_slots")),
            ],
        )
    )
    a(
        (
            "(4 confirmed 3.50 MiB CHECKs)",
            None,
            "U",
            "per-burst CHECK count and size class (harness); 3.50 MiB = MAX_CHECK_BYTES, checked on doc line 15",
        )
    )
    a(("Cobalt CPU drops from 101.0–225.1 s", FMC + " (", "D", cpu("B", FMC)))
    a(
        (
            "to ~15–45 s and restores 2/2",
            None,
            "P",
            [
                ("cobalt CPU lo", mn(vals_cache("A", FMC, "cobalt_cpu_ms", 1000))),
                ("cobalt CPU hi", mx(vals_cache("A", FMC, "cobalt_cpu_ms", 1000))),
                ("new amendments", lambda D, W: float(new_amend(D, "A", FMC))),
                ("scheduled", lambda D, W: float(scheduled(D, "A", FMC))),
            ],
        )
    )
    a(
        (
            "across 5 honest validators on one ext4 disk",
            None,
            "D",
            [
                (
                    "honest validators",
                    lambda D, W: float(len(honest(D["A"][FMC]))),
                    f"A:{FMC}.validators[0..4] (fault_mode != None)",
                )
            ],
        )
    )
    # --- executive verdict (doc 35-42) and PR body bullets
    a(("Cobalt CPU dropped 35–45×", None, "D", spd_all()))
    a(("(35–45× faster)", None, "D", spd_all()))
    a(("(35–45× Cobalt CPU reduction)", None, "D", spd_all()))
    a(
        (
            "150.6–151.9 s -> 3.8–4.3 s at {50} slots (~35–40×)",
            None,
            "D",
            cpu("B", P50) + cpu("A", P50) + spd(P50),
        )
    )
    a(
        (
            "241.1–242.3 s -> 5.4–6.1 s at {100} slots (~39–45×)",
            None,
            "D",
            cpu("B", P100) + cpu("A", P100) + spd(P100),
        )
    )
    a(
        (
            "(375/375 at {50} slots vs 421/540 pre-#962; 369/369 at {100} slots vs 341/538 pre-#962)",
            None,
            "D",
            blocks_frac("A", P50) + blocks_frac("B", P50) + blocks_frac("A", P100) + blocks_frac("B", P100),
        )
    )
    a(
        (
            "100% L1 block tracking",
            None,
            "D",
            [
                (
                    "min honest tracking % (A 50, 100)",
                    pct_tracking([("A", P50), ("A", P100)]),
                    "A:{50,100}.honest.cobalt_blocks_committed min / blocks_produced",
                )
            ],
        )
    )
    a(
        (
            "ratified & listed 2/2 new amendments (52 and 102 total, vs 0/2 stalled pre-#962)",
            None,
            "D",
            amend("A", P50)
            + [
                (
                    "A 50 ratified total",
                    mn(vals_cache("A", P50, "cobalt_ratified_slots", 1)),
                    f"A:{P50}.honest.cobalt_ratified_slots min",
                ),
                (
                    "A 100 ratified total",
                    mn(vals_cache("A", P100, "cobalt_ratified_slots", 1)),
                    f"A:{P100}.honest.cobalt_ratified_slots min",
                ),
            ]
            + amend("B", P50),
        )
    )
    a(
        (
            "restored 100% L1 block tracking and 2/2 amendment ratification",
            None,
            "D",
            [
                (
                    "min honest tracking % (A 50, 100)",
                    pct_tracking([("A", P50), ("A", P100)]),
                    "A:{50,100} cobalt_blocks_committed / blocks_produced",
                )
            ]
            + amend("A", P50),
        )
    )
    a(
        (
            "All 2,500 / 2,500 payments finalized (0 refused)",
            None,
            "D",
            [
                ("A 50 finalized", fld("A", P50, "finalized"), f"A:{P50}.finalized"),
                ("A 50 offered", fld("A", P50, "offered"), f"A:{P50}.offered"),
                ("A 50 refused", fld("A", P50, "refused"), f"A:{P50}.refused"),
            ],
        )
    )
    a(
        (
            "+7.8% p50 / -0.4% p95 ({50} slots) and +8.7% p50 / -1.9% p95 ({100} slots)",
            None,
            "D",
            pf(P50) + pf(P100),
        )
    )
    a(
        (
            "Payment finality within < +20%",
            None,
            "D",
            [("< +20% bar (A 50, 100)", bar20([P50, P100]), "A:{50,100} slowdowns all < 20")],
        )
    )
    a(
        (
            "kept L1 payment finality well within < +20%",
            None,
            "D",
            [("< +20% bar (A 50, 100)", bar20([P50, P100]), "A:{50,100} slowdowns all < 20")],
        )
    )
    a(
        (
            "kept L1 payment finality well inside < +20%",
            None,
            "D",
            [("< +20% bar (A 50, 100)", bar20([P50, P100]), "A:{50,100} slowdowns all < 20")],
        )
    )
    for anchor in ("tmpfs to", "Deltas (p50 / p95)"):
        a(
            (
                "537.9 / 2,664.6 ms",
                anchor,
                "D",
                [
                    ("B off p50", dist("B", OFF, "p50_ms"), f"B:{OFF}.payment_finality.p50_ms"),
                    ("B off p95", dist("B", OFF, "p95_ms"), f"B:{OFF}.payment_finality.p95_ms"),
                ],
            )
        )
        a(
            (
                "820.1 / 3,318.6 ms",
                anchor,
                "D",
                [
                    ("A off p50", dist("A", OFF, "p50_ms"), f"A:{OFF}.payment_finality.p50_ms"),
                    ("A off p95", dist("A", OFF, "p95_ms"), f"A:{OFF}.payment_finality.p95_ms"),
                ],
            )
        )
    a(
        (
            "reduced blocks from 550 to 400",
            None,
            "D",
            [
                ("B off blocks", fld("B", OFF, "blocks_produced"), f"B:{OFF}.blocks_produced"),
                ("A off blocks", fld("A", OFF, "blocks_produced"), f"A:{OFF}.blocks_produced"),
            ],
        )
    )
    a(
        (
            "449.4–694.8 MB/validator at {50} slots (4.34 MiB / 4.55 MB snapshot)",
            None,
            "D",
            hr("A", P50, "cobalt_io_write_bytes", MB, "MB")
            + [
                (
                    "A 50 snapshot MiB (single)",
                    lambda D, W: (
                        (
                            min(vals(D, "A", P50, "cobalt_snapshot_bytes", MIB))
                            + max(vals(D, "A", P50, "cobalt_snapshot_bytes", MIB))
                        )
                        / 2
                        if f"{min(vals(D, 'A', P50, 'cobalt_snapshot_bytes', MIB)):.2f}"
                        == f"{max(vals(D, 'A', P50, 'cobalt_snapshot_bytes', MIB)):.2f}"
                        else -1.0
                    ),
                    f"A:{P50}.honest.cobalt_snapshot_bytes min=max /2^20",
                ),
                (
                    "A 50 snapshot MB (single)",
                    lambda D, W: (
                        min(vals(D, "A", P50, "cobalt_snapshot_bytes", MB))
                        if f"{min(vals(D, 'A', P50, 'cobalt_snapshot_bytes', MB)):.2f}"
                        == f"{max(vals(D, 'A', P50, 'cobalt_snapshot_bytes', MB)):.2f}"
                        else -1.0
                    ),
                    f"A:{P50}.honest.cobalt_snapshot_bytes min=max /1e6",
                ),
            ],
        )
    )
    a(
        (
            "800.5–949.1 MB/validator at {100} slots (8.46–8.48 MiB / 8.87–8.89 MB snapshot) over 125 s (~3.6–7.6 MB/s per validator)",
            None,
            "D",
            hr("A", P100, "cobalt_io_write_bytes", MB, "MB")
            + hr("A", P100, "cobalt_snapshot_bytes", MIB, "MiB")
            + hr("A", P100, "cobalt_snapshot_bytes", MB, "MB")
            + [
                ("duration_secs", fld("A", P100, "duration_secs"), f"A:{P100}.duration_secs"),
                (
                    "write rate min MB/s (A 50)",
                    rate(P50, min),
                    f"A:{P50}.honest.cobalt_io_write_bytes min /1e6 / duration_secs",
                ),
                (
                    "write rate max MB/s (A 100)",
                    rate(P100, max),
                    f"A:{P100}.honest.cobalt_io_write_bytes max /1e6 / duration_secs",
                ),
            ],
        )
    )
    a(
        (
            "Honest Cobalt CPU fell 10–25× (101.0–225.1 s -> 9.1–10.4 s)",
            None,
            "D",
            spd(FMC) + cpu("B", FMC) + cpu("A", FMC),
        )
    )
    a(("honest CPU dropped 10–25×", None, "D", spd(FMC)))
    a(
        (
            "100% of L1 blocks (388/388)",
            None,
            "D",
            [
                (
                    "A fmc tracking %",
                    pct_tracking([("A", FMC)]),
                    f"A:{FMC}.honest.cobalt_blocks_committed min / blocks_produced",
                )
            ]
            + blocks_frac("A", FMC),
        )
    )
    a(
        (
            "from 7.07–14.11 MiB (7,245–14,445 KiB) to 7.60–7.62 MiB (7,779–7,808 KiB)",
            None,
            "D",
            hr("B", FMC, "cobalt_snapshot_bytes", MIB, "MiB")
            + hr("B", FMC, "cobalt_snapshot_bytes", KIB, "KiB")
            + hr("A", FMC, "cobalt_snapshot_bytes", MIB, "MiB")
            + hr("A", FMC, "cobalt_snapshot_bytes", KIB, "KiB"),
        )
    )
    a(
        (
            "passed < +20% at +7.9% p50 / +5.8% p95 (2,500 / 2,500 final, 0 refused)",
            None,
            "D",
            [("< +20% bar (A fmc)", bar20([FMC]), f"A:{FMC} slowdowns < 20")]
            + pf(FMC)
            + [
                ("A fmc finalized", fld("A", FMC, "finalized"), f"A:{FMC}.finalized"),
                ("A fmc offered", fld("A", FMC, "offered"), f"A:{FMC}.offered"),
                ("A fmc refused", fld("A", FMC, "refused"), f"A:{FMC}.refused"),
            ],
        )
    )
    a(
        (
            "(0/2 listed/ratified in 125 s)",
            None,
            "D",
            [
                (
                    "A fmc new amendments",
                    lambda D, W: float(new_amend(D, "A", FMC)),
                    f"A:{FMC}.honest.cobalt_ratified_slots min - prepop",
                ),
                (
                    "A fmc scheduled",
                    lambda D, W: float(scheduled(D, "A", FMC)),
                    f"A:{FMC}.cobalt_mode + duration_secs",
                ),
                ("duration_secs", fld("A", FMC, "duration_secs"), f"A:{FMC}.duration_secs"),
            ],
        )
    )
    a(
        (
            "pushed 1,250 confirmed 3.50 MiB (3,674,734 B wire avg) CHECK frames (4,593.4 MB total across 53 reconnects)",
            None,
            "D",
            [
                ("flood_frames_sent", flood("flood_frames_sent"), f"A:{FMC}.validators[5].flood_frames_sent"),
                (
                    "flood avg MiB",
                    lambda D, W: flood("flood_bytes_sent")(D, W) / flood("flood_frames_sent")(D, W) / MIB,
                    f"A:{FMC}.validators[5].flood_bytes_sent / flood_frames_sent /2^20",
                ),
                (
                    "flood avg B",
                    lambda D, W: flood("flood_bytes_sent")(D, W) / flood("flood_frames_sent")(D, W),
                    f"A:{FMC}.validators[5].flood_bytes_sent / flood_frames_sent",
                ),
                ("flood MB", flood("flood_bytes_sent", MB), f"A:{FMC}.validators[5].flood_bytes_sent /1e6"),
                ("flood_reconnects", flood("flood_reconnects"), f"A:{FMC}.validators[5].flood_reconnects"),
            ],
        )
    )
    a(("valid CHECKs up to 2 minutes ahead", None, "U", "protocol rule (code), not in the JSON"))
    a(
        (
            "(charge_drops = 0)",
            None,
            "D",
            [
                (
                    "max cobalt_charge_drops (all 6)",
                    zero_drops,
                    f"A:{FMC}.validators[*].cobalt_charge_drops max",
                )
            ],
        )
    )
    a(
        (
            "rewrite the full ~7.6 MiB (7.98 MB) snapshot",
            None,
            "D",
            [
                (
                    "A fmc snapshot MiB (honest mean)",
                    lambda D, W: sum(vals(D, "A", FMC, "cobalt_snapshot_bytes", MIB)) / 5,
                    f"A:{FMC}.honest.cobalt_snapshot_bytes mean /2^20",
                ),
                (
                    "A fmc snapshot MB (honest mean)",
                    lambda D, W: sum(vals(D, "A", FMC, "cobalt_snapshot_bytes", MB)) / 5,
                    f"A:{FMC}.honest.cobalt_snapshot_bytes mean /1e6",
                ),
            ],
        )
    )
    a(
        (
            "772.0–865.9 MB of real ext4 disk writes (~4.13 GB aggregate across 5 honest validators in 125 s)",
            None,
            "D",
            hr("A", FMC, "cobalt_io_write_bytes", MB, "MB")
            + [
                (
                    "A fmc honest write sum GB",
                    hsum("A", FMC, "cobalt_io_write_bytes", GB),
                    f"A:{FMC}.honest.cobalt_io_write_bytes sum /1e9",
                ),
                (
                    "honest validators",
                    lambda D, W: float(len(honest(D["A"][FMC]))),
                    f"A:{FMC}.validators[0..4]",
                ),
                ("duration_secs", fld("A", FMC, "duration_secs"), f"A:{FMC}.duration_secs"),
            ],
        )
    )
    a(
        (
            "72.86–144.38 MB of Cobalt TCP sync traffic (~17× mean vs 6.11–6.27 MB normal)",
            None,
            "D",
            hr("A", FMC, "tcp_bytes_sent_cobalt", MB, "MB")
            + [
                (
                    "fmc honest mean / 50-slot mean",
                    lambda D, W: (
                        sum(vals(D, "A", FMC, "tcp_bytes_sent_cobalt"))
                        / 5
                        / (sum(vals(D, "A", P50, "tcp_bytes_sent_cobalt")) / 6)
                    ),
                    f"A:{FMC}.honest.tcp_bytes_sent_cobalt mean / A:{P50} mean",
                ),
                (
                    "A 50 TCP mean MB",
                    avg(vals_cache("A", P50, "tcp_bytes_sent_cobalt", MB)),
                    f"A:{P50}.validators[*].tcp_bytes_sent_cobalt mean /1e6",
                ),
                (
                    "A 100 TCP mean MB",
                    avg(vals_cache("A", P100, "tcp_bytes_sent_cobalt", MB)),
                    f"A:{P100}.validators[*].tcp_bytes_sent_cobalt mean /1e6",
                ),
            ],
        )
    )
    a(("and 612–632 MiB RSS", None, "D", hr("A", FMC, "rss_kb_total", 1024, "MiB")))
    a(
        (
            "(listed = 0, ratified = 0, frames = 125–131)",
            None,
            "D",
            [
                (
                    "A fmc listed (honest min)",
                    mn(vals_cache("A", FMC, "cobalt_amendments_listed", 1)),
                    f"A:{FMC}.honest.cobalt_amendments_listed min",
                ),
                (
                    "A fmc ratified (honest min)",
                    mn(vals_cache("A", FMC, "cobalt_ratified_slots", 1)),
                    f"A:{FMC}.honest.cobalt_ratified_slots min",
                ),
            ]
            + hr("A", FMC, "cobalt_stored_frames", 1, "frames"),
        )
    )
    a(
        (
            "ratification still stalled (0/2)",
            None,
            "D",
            [
                (
                    "A fmc new amendments",
                    lambda D, W: float(new_amend(D, "A", FMC)),
                    f"A:{FMC}.honest.cobalt_ratified_slots min - prepop_pruned_slots",
                ),
                (
                    "A fmc scheduled",
                    lambda D, W: float(scheduled(D, "A", FMC)),
                    f"A:{FMC}.cobalt_mode + duration_secs",
                ),
            ],
        )
    )
    # --- operational takeaway (doc 81-82)
    a(
        (
            "(50 and 100 finished slots)",
            None,
            "D",
            [
                ("A 50 slots", fld("A", P50, "prepop_pruned_slots"), f"A:{P50}.prepop_pruned_slots"),
                ("A 100 slots", fld("A", P100, "prepop_pruned_slots"), f"A:{P100}.prepop_pruned_slots"),
            ],
        )
    )
    a(
        (
            "Populated stores (50 & 100 finished slots)",
            None,
            "D",
            [
                ("A 50 slots", fld("A", P50, "prepop_pruned_slots"), f"A:{P50}.prepop_pruned_slots"),
                ("A 100 slots", fld("A", P100, "prepop_pruned_slots"), f"A:{P100}.prepop_pruned_slots"),
            ],
        )
    )
    a(
        (
            "(~449–695 MB at {50} slots, ~801–949 MB at {100} slots over 125 s)",
            None,
            "D",
            hr("A", P50, "cobalt_io_write_bytes", MB, "MB")
            + hr("A", P100, "cobalt_io_write_bytes", MB, "MB")
            + [("duration_secs", fld("A", P100, "duration_secs"), f"A:{P100}.duration_secs")],
        )
    )
    a(
        (
            "~8 MB/s of ext4 write bandwidth per validator at 100 finished slots (~85 KiB per finished",
            None,
            "D",
            [
                (
                    "A 100 write rate max MB/s",
                    rate(P100, max),
                    f"A:{P100}.honest.cobalt_io_write_bytes max /1e6 / duration_secs",
                ),
                ("A 100 slots", fld("A", P100, "prepop_pruned_slots"), f"A:{P100}.prepop_pruned_slots"),
                (
                    "prepop KiB per slot (A 100)",
                    per_slot_kib(P100),
                    f"A:{P100}.prepop_snapshot_bytes / prepop_pruned_slots /1024",
                ),
            ],
        )
    )
    a(
        (
            "blasts valid 3.50 MiB",
            None,
            "D",
            [("MAX_CHECK_BYTES MiB", lambda D, W: wire_const(W) / MIB, "code wire.rs:24 @ e066ca43 /2^20")],
        )
    )
    a(
        (
            "burns 100–225 s of CPU (9.1–10.4 s Cobalt CPU, +7.9% / +5.8% finality)",
            None,
            "D",
            cpu("B", FMC) + cpu("A", FMC) + pf(FMC),
        )
    )
    a(
        (
            "(0/2) over the 125 s window due to the combination of ~7.6 MiB (7.98 MB)",
            None,
            "D",
            [
                (
                    "A fmc new amendments",
                    lambda D, W: float(new_amend(D, "A", FMC)),
                    f"A:{FMC}.honest.cobalt_ratified_slots min - prepop_pruned_slots",
                ),
                (
                    "A fmc scheduled",
                    lambda D, W: float(scheduled(D, "A", FMC)),
                    f"A:{FMC}.cobalt_mode + duration_secs",
                ),
                ("duration_secs", fld("A", FMC, "duration_secs"), f"A:{FMC}.duration_secs"),
                (
                    "A fmc snapshot MiB (honest mean)",
                    lambda D, W: sum(vals(D, "A", FMC, "cobalt_snapshot_bytes", MIB)) / 5,
                    f"A:{FMC}.honest.cobalt_snapshot_bytes mean /2^20",
                ),
                (
                    "A fmc snapshot MB (honest mean)",
                    lambda D, W: sum(vals(D, "A", FMC, "cobalt_snapshot_bytes", MB)) / 5,
                    f"A:{FMC}.honest.cobalt_snapshot_bytes mean /1e6",
                ),
            ],
        )
    )
    a(
        (
            "fsync amplification (772.0–865.9 MB/validator) and 72.86–144.38 MB/validator",
            None,
            "D",
            hr("A", FMC, "cobalt_io_write_bytes", MB, "MB") + hr("A", FMC, "tcp_bytes_sent_cobalt", MB, "MB"),
        )
    )
    # --- PR body bullets (same facts, body wording)
    a(
        (
            "continuous confirmed 3.50 MiB (MAX_CHECK_BYTES) CHECK flooding (1,250 frames / 4,593.4 MB / 53 reconnects",
            None,
            "D",
            [
                ("MAX_CHECK_BYTES MiB", lambda D, W: wire_const(W) / MIB, "code wire.rs:24 @ e066ca43 /2^20"),
                ("flood_frames_sent", flood("flood_frames_sent"), f"A:{FMC}.validators[5].flood_frames_sent"),
                ("flood MB", flood("flood_bytes_sent", MB), f"A:{FMC}.validators[5].flood_bytes_sent /1e6"),
                ("flood_reconnects", flood("flood_reconnects"), f"A:{FMC}.validators[5].flood_reconnects"),
            ],
        )
    )
    a(
        (
            "due to ~7.6 MiB single-piece v4 snapshot ext4 fsync amplification (772.0–865.9 MB/validator, ~4.13 GB aggregate) combined with 72.86–144.38 MB/validator",
            None,
            "D",
            [
                (
                    "A fmc snapshot MiB (honest mean)",
                    lambda D, W: sum(vals(D, "A", FMC, "cobalt_snapshot_bytes", MIB)) / 5,
                    f"A:{FMC}.honest.cobalt_snapshot_bytes mean /2^20",
                )
            ]
            + hr("A", FMC, "cobalt_io_write_bytes", MB, "MB")
            + [
                (
                    "A fmc honest write sum GB",
                    hsum("A", FMC, "cobalt_io_write_bytes", GB),
                    f"A:{FMC}.honest.cobalt_io_write_bytes sum /1e9",
                )
            ]
            + hr("A", FMC, "tcp_bytes_sent_cobalt", MB, "MB"),
        )
    )
    a(
        (
            "PASSES < +20% BAR",
            None,
            "D",
            [("< +20% bar (A 50, 100)", bar20([P50, P100]), "A:{50,100} slowdowns all < 20")],
        )
    )
    a(
        (
            "stayed well inside < +20%",
            None,
            "D",
            [("< +20% bar (A fmc)", bar20([FMC]), f"A:{FMC} slowdowns < 20")],
        )
    )
    a(
        (
            "MAX_CHECK_BYTES (3.50 MiB) flood",
            None,
            "D",
            [("MAX_CHECK_BYTES MiB", lambda D, W: wire_const(W) / MIB, "code wire.rs:24 @ e066ca43 /2^20")],
        )
    )
    a(
        (
            "STILL STALLED (0/2)",
            None,
            "D",
            [
                (
                    "A fmc new amendments",
                    lambda D, W: float(new_amend(D, "A", FMC)),
                    f"A:{FMC}.honest.cobalt_ratified_slots min - prepop_pruned_slots",
                ),
                (
                    "A fmc scheduled",
                    lambda D, W: float(scheduled(D, "A", FMC)),
                    f"A:{FMC}.cobalt_mode + duration_secs",
                ),
            ],
        )
    )
    a(
        (
            "from finishing within the 125 s window",
            None,
            "D",
            [("duration_secs", fld("A", FMC, "duration_secs"), f"A:{FMC}.duration_secs")],
        )
    )
    a(
        (
            "test_validator_doctor_invocations=ok failures=0",
            None,
            "U",
            "a separate script run, not part of the benchmark JSON",
        )
    )
    a(
        (
            "all 4 raw JSON files",
            None,
            "D",
            [("JSON files in the PR folder", lambda D, W: float(len(D["A"])), f"{JDIR['A']}/*.json count")],
        )
    )
    return c


NUMG = r"([+-]?\d[\d,]*(?:\.\d+)?)"


def ident_num(text, m):
    """A number that is part of an identifier (p50, v4, #962, L1, validator-5, x86_64), not a figure."""
    a, b = m.start(), m.end()
    before = text[a - 1] if a else " "
    after = text[b] if b < len(text) else " "
    return before.isalpha() or before in "#_" or after.isalpha() or after == "_"


def label_num(text, m):
    """{n} in a catalog phrase: a literal scenario label ("at {50} slots"), matched as text, not a claimed figure."""
    return m.start() > 0 and text[m.start() - 1] == "{" and text[m.end() : m.end() + 1] == "}"


def template(phrase, kind):
    """Derived phrases match with every figure as a wildcard (so a wrong printed figure is still read and
    classified); identifier digits and {n} labels stay literal. Other kinds match literally."""
    if kind != "D":
        return re.compile(re.escape(phrase))
    parts, last = [], 0
    for m in NUM.finditer(phrase):
        if ident_num(phrase, m) or label_num(phrase, m):
            continue
        parts += [re.escape(phrase[last : m.start()]), NUMG]
        last = m.end()
    rx = "".join(parts) + re.escape(phrase[last:])
    return re.compile(rx.replace("\\{", "").replace("\\}", "").replace("{", "").replace("}", ""))


def prose_rows(lines, D, W, src, catalog_entries):
    """Rows for every catalog phrase on every non-table, non-code line. Unanchored phrases match every occurrence;
    anchored ones one occurrence per line. Matched text is blanked, so each number is claimed once."""
    rows, fails, notclaims = [], [], 0
    used = set()
    infence = False
    entries = sorted(enumerate(catalog_entries), key=lambda e: -len(e[1][0]))
    for ln, line in enumerate(lines, 1):
        if line.startswith("```"):
            infence = not infence
            continue
        if infence or line.startswith("|"):
            continue
        plain = orig = line.replace("`", "").replace("*", "")
        for idx, (phrase, anchor, kind, items) in entries:
            if anchor and anchor not in orig:
                continue
            rx = template(phrase, kind)
            while True:
                m = rx.search(plain)
                if m is None:
                    break
                used.add(idx)
                plain = plain[: m.start()] + " " * (m.end() - m.start()) + plain[m.end() :]
                if kind == "D":
                    toks = [(m.group(i), m.start(i)) for i in range(1, (rx.groups or 0) + 1)]
                else:
                    toks = [
                        (t.group(0), m.start() + t.start())
                        for t in NUM.finditer(phrase)
                        if not ident_num(phrase, t)
                    ]
                if kind == "N":
                    notclaims += len(toks)
                elif kind == "U":
                    rows.append(
                        mkrow(
                            src,
                            ln,
                            "-",
                            "not in the data",
                            m.group(0),
                            None,
                            "-",
                            note=items,
                            pos=(m.start(), len(m.group(0))),
                        )
                    )
                elif len(toks) != len(items):
                    fails.append(
                        f"{src}:{ln}: catalog phrase {phrase[:50]!r}: {len(toks)} numbers, {len(items)} items"
                    )
                else:
                    approx = "~" in phrase
                    for (t, pos), it in zip(toks, items, strict=True):
                        if kind == "P":
                            x = it[1](D, W) if it[1] else None
                            note = f"{ADD}; measured {x:.2f}" if x is not None else ADD
                            rows.append(
                                mkrow(
                                    src,
                                    ln,
                                    "-",
                                    f"prediction: {it[0]}",
                                    t,
                                    None,
                                    "-",
                                    note=note,
                                    pos=(pos, len(t)),
                                )
                            )
                            continue
                        item, fn, path = it
                        t2 = t[1:] if t.startswith("+") else t
                        rows.append(
                            mkrow(src, ln, "-", item, t2, fn(D, W), path, approx=approx, pos=(pos, len(t)))
                        )
                if anchor:
                    break
        # coverage: drop identifier-like tokens (letters+digits, hex, dotted paths); every number left is unclaimed
        rest = re.sub(r"^\s*\d+\. ", " ", plain)  # markdown list marker
        rest = re.sub(r"[\w./#:-]*[A-Za-z_][\w./#:-]*", " ", rest)
        left = NUM.findall(rest)
        if left:
            fails.append(f"{src}:{ln}: unclaimed numbers {left} in: {plain.strip()[:160]!r}")
    return rows, fails, used, notclaims


def read_lines(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().split("\n")


def explain(D, r):
    """Candidate readings the printed number does equal (MISMATCH rows only; never changes the class)."""
    out = []
    try:
        doc = num(r["doc"])
    except ValueError:
        return ""
    if "MiB" in r["item"] and "snapshot" in r["item"]:
        for s in (P50, P100):
            x = D["A"][s]["prepop_snapshot_bytes"]
            if f"{x / MB:.{decimals(r['doc'])}f}" == r["doc"]:
                out.append(f"equals the decimal-MB prepop size {x / MB:.2f} MB of {s}")
            for v in (min, max):
                y = v(vals(D, "A", s, "cobalt_snapshot_bytes", MIB))
                if abs(y - doc) <= 10 ** -decimals(r["doc"]) + 1e-9:
                    out.append(f"within one digit of the END snapshot {v.__name__} {y:.2f} MiB of {s}")
    return "; ".join(dict.fromkeys(out))


COLS = ("id", "src", "line", "scenario", "item", "doc", "derived", "path", "cls", "note")


def run_all(D, W, doc_lines, body_lines):
    rows, fails = [], []
    cat = catalog()
    r1, f1 = doc_tables(doc_lines, D)
    r2, f2 = body_table(body_lines, D)
    r3, f3, u3, n3 = prose_rows(doc_lines, D, W, "doc", cat)
    r4, f4, u4, n4 = prose_rows(body_lines, D, W, "body", cat)
    rows = r1 + r3 + r2 + r4
    fails = f1 + f2 + f3 + f4
    for i, (p, anc, kind, _) in enumerate(cat):
        if kind == "D" and anc is None:
            for j, (q, _a, _k, _i) in enumerate(cat):
                if (
                    j != i
                    and template(p, kind).search(q)
                    and len(p) >= len(q) * 0
                    and template(p, kind).search(q).group(0) != p
                ):
                    fails.append(
                        f"ambiguous unanchored template {p[:50]!r} also matches catalog phrase {q[:50]!r}"
                    )
    unused = [cat[i][0] for i in range(len(cat)) if i not in (u3 | u4)]
    for p in unused:
        fails.append(f"catalog phrase found on no line: {p[:70]!r}")
    for r in rows:
        if r["cls"] == "MISMATCH":
            e = explain(D, r)
            r["note"] = "; ".join(x for x in (r["note"], e) if x)
    for i, r in enumerate(rows, 1):
        r["id"] = f"C{i:03d}"
    return rows, fails, n3 + n4


def load_all(adir, bdir, wirep):
    D = {"A": load_dir(adir), "B": load_dir(bdir)}
    with open(wirep, encoding="utf-8") as fh:
        W = fh.read()
    return D, W


def cmd_claims(adir, bdir, docp, bodyp, wirep, outp):
    D, W = load_all(adir, bdir, wirep)
    rows, fails, nnot = run_all(D, W, read_lines(docp), read_lines(bodyp))
    with open(outp, "w", encoding="utf-8") as fh:
        fh.write("\t".join(COLS) + "\n")
        for r in rows:
            fh.write("\t".join(str(r[c]) if r[c] != "" else "-" for c in COLS) + "\n")
    for f in fails:
        print(f"CHECK FAIL {f}")
    for side in ("A", "B"):
        for s in SCEN:
            print(f"input {side}:{s} commit={D[side][s]['commit'][:8]} scenario={D[side][s]['scenario']}")
    print(
        f"claim rows: {len(rows)}; numbers on non-code lines marked not-a-claim (identifiers/units): {nnot}"
    )
    for src in ("doc", "body", "all"):
        sel = [r for r in rows if src == "all" or r["src"] == src]
        counts = " ".join(
            f"{c}={sum(r['cls'] == c for r in sel)}" for c in ("MATCH", "MISMATCH", "UNVERIFIABLE")
        )
        print(f"COUNTS {src:4s} total={len(sel)} {counts}")
    for cls in ("MISMATCH", "UNVERIFIABLE"):
        print(f"\n{cls} rows (id source:line | item | printed | derived | JSON path | note):")
        for r in rows:
            if r["cls"] == cls:
                print(f"  {r['id']} {r['src']}:{r['line']} | {r['item']} | {r['doc']} | {r['derived']}"
                      f" | {r['path']} | {r['note'] or '-'}")  # fmt: skip
    print(f"\nRESULT fails={len(fails)}")
    return 0 if not fails else 1


def mutate_field(D, side, s, key, vi=None):
    """Copy of D with one JSON leaf (all validators' copies when vi is None) scaled x1.37 + 1."""
    D2 = copy.deepcopy(D)
    d = D2[side][s]
    if "." in key:
        k1, k2 = key.split(".")
        d[k1][k2] = d[k1][k2] * 1.37 + 1
    elif key in d:
        d[key] = d[key] * 1.37 + 1
    else:
        for i, v in enumerate(d["validators"]):
            if vi is None or vi == i:
                v[key] = v[key] * 1.37 + 1
    return D2


def mutate_all(D):
    """Every numeric leaf of every input changed non-uniformly (h = crc32(side/scenario/field)): x * (2 + h % 997
    / 100), zeros -> 123457 + h % 1000. Names, strings, rate_tps and duration_secs kept (they key lookups)."""

    def walk(x, tag, field):
        if isinstance(x, dict):
            return {k: walk(v, tag, k) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v, tag, field) for v in x]
        if isinstance(x, bool) or x is None or isinstance(x, str) or field in ("rate_tps", "duration_secs"):
            return x
        h = zlib.crc32(f"{tag}/{field}".encode())
        return x * (2 + h % 997 / 100) if x else 123457 + h % 1000

    return {side: {s: walk(d, f"{side}/{s}", "") for s, d in D[side].items()} for side in D}


def field_of(path):
    """JSON leaf a row was derived from, for single-field control A: (side, scenario, key, validator index)."""
    m = re.match(r"^([AB]):([a-z0-9_]+)\.(.*)$", path)
    if not m:
        return None
    side, s, rest = m.groups()
    mv = re.match(r"validators\[(\d+)\]\.([a-z_]+)", rest)
    if mv:
        return side, s, mv.group(2), int(mv.group(1))
    mv = re.match(r"(?:validators\[[^\]]*\]|honest)\.([a-z_]+)", rest)
    if mv:
        return side, s, mv.group(1), None
    mv = re.match(r"([a-z_]+(?:\.[a-z0-9_]+)?)", rest)
    return (side, s, mv.group(1), None) if mv else None


# Leaves that key lookups or count structure (not single figures): excluded from controls A/B; the < +20% bar and
# verdict words have their own targeted control E.
STRUCTURAL = ("rate_tps", "duration_secs", "cobalt_mode", "validators", "verdict", "machine")


def control_e(D, W, doc_lines, body_lines, rows):
    """Targeted verdict/bar controls: each edit must flip exactly the named rows to MISMATCH."""
    nfail = 0

    def edit_p50(D2):
        D2["A"][P50]["payment_finality"]["p50_ms"] = D2["A"][OFF]["payment_finality"]["p50_ms"] * 1.25

    def edit_p100(D2):
        D2["A"][P100]["validators"][2]["cobalt_ratified_slots"] = 101

    def edit_b50(D2):
        for v in D2["B"][P50]["validators"]:
            v.update(cobalt_ratified_slots=52, cobalt_amendments_listed=2,
                     cobalt_blocks_committed=D2["B"][P50]["blocks_produced"])  # fmt: skip

    def edit_fmc(D2):
        D2["A"][FMC]["payment_finality"]["p95_ms"] = D2["A"][OFF]["payment_finality"]["p95_ms"] * 1.3

    cases = (
        ("E1 A:50 finality p50 = 1.25 x off", edit_p50,
         lambda r: r["item"] == "< +20% bar (A 50, 100)" or (r["item"] == "verdict word" and r["path"].startswith(f"A:{P50}"))),
        ("E2 A:100 validator-2 ratified = 101", edit_p100,
         lambda r: r["item"] == "verdict word" and r["path"].startswith(f"A:{P100}")),
        ("E3 B:50 all ratified 52 / listed 2 / blocks kept up", edit_b50,
         lambda r: r["item"] == "verdict word" and r["path"].startswith(f"B:{P50}")),
        ("E4 A:fmc finality p95 = 1.3 x off", edit_fmc, lambda r: r["item"] == "< +20% bar (A fmc)"),
    )  # fmt: skip
    for name, edit, target in cases:
        D2 = copy.deepcopy(D)
        edit(D2)
        new = {x["id"]: x for x in run_all(D2, W, doc_lines, body_lines)[0]}
        tg = [r for r in rows if target(r)]
        bad = [r["id"] for r in tg if new[r["id"]]["cls"] != "MISMATCH"]
        ok = tg and not bad
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control {name}: {len(tg)} target rows -> "
              f"{len(tg) - len(bad)} MISMATCH {bad[:5] if bad else ''}")  # fmt: skip
        nfail += 0 if ok else 1
    return nfail


def control_f(D, W, doc_lines, body_lines, rows):
    """Per-MISMATCH controls: F1 the re-derived figure written into a document copy makes that row MATCH (the
    mismatch is the printed figure alone); F2 for honest min/max rows, setting the extreme validator's JSON field
    to the printed figure makes it MATCH; F3 altering a different validator's field leaves the row MISMATCH."""
    nfail = 0
    for r in [x for x in rows if x["cls"] == "MISMATCH"]:
        lines = doc_lines if r["src"] == "doc" else body_lines
        new_line, n = wrong_figure(lines[r["line"] - 1], r, rows, r["derived"])
        L2 = list(lines)
        L2[r["line"] - 1] = new_line
        got = run_all(D, W, L2, body_lines)[0] if r["src"] == "doc" else run_all(D, W, doc_lines, L2)[0]
        g = next((x for x in got if x["id"] == r["id"]), None)
        ok = n == 1 and g is not None and g["cls"] == "MATCH"
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control F1 {r['id']} {r['src']}:{r['line']} printed {r['doc']} -> "
              f"{r['derived']} in the document copy: {g['cls'] if g else 'missing'} (want MATCH)")  # fmt: skip
        nfail += 0 if ok else 1
        m = re.match(r"^([AB]):([a-z0-9_]+)\.honest\.([a-z_]+) (min|max) /(\S+)$", r["path"])
        if not m:
            print(f"NOTE control F2/F3 {r['id']}: path is not an honest min/max field ({r['path']})")
            continue
        side, s, key, which, div = m.groups()
        div = {"1e6": MB, "1024": KIB, "2^20": MIB, "1000": 1000.0, "1e9": GB}[div]
        hv = honest(D[side][s])
        xs = [v[key] for v in hv]
        i = xs.index(min(xs) if which == "min" else max(xs))
        j = (i + 1) % len(hv)
        D2 = copy.deepcopy(D)
        D2[side][s]["validators"][i][key] = num(r["doc"]) * div
        g2 = next(x for x in run_all(D2, W, doc_lines, body_lines)[0] if x["id"] == r["id"])
        ok = g2["cls"] == "MATCH"
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control F2 {r['id']} {side}:{s}.validators[{i}].{key} := {r['doc']} x "
              f"{div:g}: {g2['cls']} (want MATCH)")  # fmt: skip
        nfail += 0 if ok else 1
        D3 = copy.deepcopy(D)
        D3[side][s]["validators"][j][key] = xs[j] * 1.01 if which == "min" else xs[j] * 0.99
        g3 = next(x for x in run_all(D3, W, doc_lines, body_lines)[0] if x["id"] == r["id"])
        ok = g3["cls"] == "MISMATCH" and g3["derived"] == r["derived"]
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control F3 {r['id']} other validator {side}:{s}.validators[{j}].{key}"
              f" moved 1% away from the {which}: {g3['cls']} derived {g3['derived']} (want MISMATCH {r['derived']})")  # fmt: skip
        nfail += 0 if ok else 1
    return nfail


def cmd_controls(adir, bdir, docp, bodyp, wirep):
    D, W = load_all(adir, bdir, wirep)
    doc_lines, body_lines = read_lines(docp), read_lines(bodyp)
    rows, fails, _ = run_all(D, W, doc_lines, body_lines)
    nfail = len(fails)
    for f in fails:
        print(f"CHECK FAIL baseline: {f}")
    # A. altered input, one field at a time: for every distinct (source, item rule, JSON leaf) of a MATCH row
    #    whose value is non-zero, scale that one leaf; the row must become MISMATCH.
    seen, nctl = set(), 0
    for r in rows:
        if r["cls"] != "MATCH" or r["derived"] in ("baseline", "PASS", "stalled"):
            continue
        if r["derived"].lstrip("+-").replace("0", "").replace(".", "") == "":
            continue
        f = field_of(r["path"])
        if f is None or f[2] in STRUCTURAL:
            continue
        rule = (r["src"], re.sub(r"^validator-\d ", "", r["item"]), f[0], f[2])
        if rule in seen:
            continue
        seen.add(rule)
        D2 = mutate_field(D, *f)
        r2 = next(x for x in run_all(D2, W, doc_lines, body_lines)[0] if x["id"] == r["id"])
        nctl += 1
        ok = r2["cls"] == "MISMATCH" and r2["item"] == r["item"]
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control A {r['id']} {r['src']}:{r['line']} {r['item']} <- "
              f"{f[0]}:{f[1]}.{f[2]}{'' if f[3] is None else f'[{f[3]}]'} x1.37+1: {r['cls']} -> {r2['cls']}"
              f" (derived {r['derived']} -> {r2['derived']})")  # fmt: skip
        nfail += 0 if ok else 1
    # B. every input leaf altered at once: every MATCH row with a JSON path must become MISMATCH.
    rows2 = {x["id"]: x for x in run_all(mutate_all(D), W, doc_lines, body_lines)[0]}
    nb = nstay = 0
    for r in rows:
        if r["cls"] != "MATCH" or not r["path"].startswith(("A:", "B:")):
            continue
        f = field_of(r["path"])
        if f is None or f[2] in STRUCTURAL:
            continue
        nb += 1
        r2 = rows2.get(r["id"])
        if r2 is None or r2["item"] != r["item"] or r2["cls"] != "MISMATCH":
            nstay += 1
            print(f"CHECK FAIL control B {r['id']} {r['src']}:{r['line']} {r['item']}: {r['cls']} -> "
                  f"{r2['cls'] if r2 else 'missing'}")  # fmt: skip
    print(f"CHECK {'ok  ' if nstay == 0 else 'FAIL'} control B: {nb} MATCH rows with a numeric JSON path -> "
          f"{nb - nstay} MISMATCH on the all-leaf altered copy")  # fmt: skip
    nfail += 1 if nstay else 0
    # C. wrong figures in the documents: every printed MATCH number moved by +10 units of its last digit, written
    #    back into a copy of the document line, re-parsed: that row must become MISMATCH (and no other row moves).
    nb = nbad = 0
    for r in rows:
        if r["cls"] != "MATCH" or r["doc"] in ("baseline", "PASS", "stalled"):
            continue
        dec = decimals(r["doc"])
        bumped = f"{num(r['doc']) + 10 * 10**-dec:.{dec}f}"
        lines = doc_lines if r["src"] == "doc" else body_lines
        new_line, n = wrong_figure(lines[r["line"] - 1], r, rows, bumped)
        if n != 1:
            print(f"CHECK FAIL control C {r['id']}: printed {r['doc']!r} not uniquely placeable on its line")
            nbad += 1
            nb += 1
            continue
        L2 = list(lines)
        L2[r["line"] - 1] = new_line
        rows3 = run_all(D, W, L2, body_lines)[0] if r["src"] == "doc" else run_all(D, W, doc_lines, L2)[0]
        r3 = {x["id"]: x for x in rows3}
        moved = [x["id"] for x in rows if x["id"] != r["id"] and r3.get(x["id"], {}).get("cls") != x["cls"]]
        nb += 1
        mine = r3.get(r["id"])
        if mine is None or mine["cls"] != "MISMATCH" or moved:
            nbad += 1
            print(f"CHECK FAIL control C {r['id']} {r['src']}:{r['line']} {r['item']} {r['doc']} -> {bumped}: "
                  f"{mine['cls'] if mine else 'missing'}, other rows moved {moved[:5]}")  # fmt: skip
    print(f"CHECK {'ok  ' if nbad == 0 else 'FAIL'} control C: {nb} MATCH rows, printed figure +10 last-digit "
          f"units written into the document copy -> {nb - nbad} MISMATCH, no other row changed")  # fmt: skip
    nfail += 1 if nbad else 0
    nfail += control_e(D, W, doc_lines, body_lines, rows)
    nfail += control_f(D, W, doc_lines, body_lines, rows)
    # D. classifier boundaries (hand-computed)
    for args, want in (
        (("3.8", 3.84), "MATCH"),
        (("3.8", 3.86), "MISMATCH"),
        (("39", 39.52), "MISMATCH"),
        (("4.3", 4.15, True), "MISMATCH"),
        (("4.3", 4.21, True), "MATCH"),
        (("2,500", 2500), "MATCH"),
        (("-0.4", -0.36), "MATCH"),
        (("0", 0.0), "MATCH"),
        (("-0.0", -0.01), "MATCH"),
        (("16", None), "UNVERIFIABLE"),
        (("PASS", "stalled"), "MISMATCH"),
    ):
        got = classify(*args)[0]
        ok = got == want
        print(f"CHECK {'ok  ' if ok else 'FAIL'} control D classify{args} = {got} (want {want})")
        nfail += 0 if ok else 1
    print(f"single-field JSON controls run: {nctl}")
    print(f"\nRESULT fails={nfail}")
    return 0 if nfail == 0 else 1


TABLE_COLS = {12: range(2, 12), 11: range(2, 11), 7: range(2, 7)}  # doc matrix, doc per-validator, body


def wrong_figure(line, r, rows, bumped):
    """Line copy with r's printed number replaced by `bumped`. Prose rows carry their position in the plain line
    (backticks/asterisks removed); table rows are the k-th number across the parsed cells, k = r's rank among the
    numeric rows of that line (rows are emitted in cell order)."""
    plain = line.replace("`", "").replace("*", "")
    sign = lambda t: "+" if t.startswith("+") and not bumped.startswith("-") else ""  # noqa: E731
    if r["pos"] is not None:
        p, n = r["pos"]
        return plain[:p] + sign(plain[p : p + n]) + bumped + plain[p + n :], 1
    cells = cells_of(line)  # tables keep their backticks: the table parsers key on lines starting "| `"
    cols = TABLE_COLS.get(len(cells))
    if cols is None:
        return line, 0
    same = [x["id"] for x in rows if x["src"] == r["src"] and x["line"] == r["line"]
            and x["doc"] not in ("baseline", "PASS", "stalled")]  # fmt: skip
    k = same.index(r["id"])
    for c in cols:
        ms = list(NUM.finditer(cells[c]))
        if k < len(ms):
            m = ms[k]
            cells[c] = cells[c][: m.start()] + sign(m.group(0)) + bumped + cells[c][m.end() :]
            return "| " + " | ".join(cells) + " |", 1
        k -= len(ms)
    return line, 0


def main(argv):
    if len(argv) == 8 and argv[1] == "claims":
        return cmd_claims(*argv[2:])
    if len(argv) == 7 and argv[1] == "controls":
        return cmd_controls(*argv[2:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
