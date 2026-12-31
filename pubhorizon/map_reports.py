#!/usr/bin/env python3
"""Map every committed report to how much of it a reader can still recheck through public RPC (stdlib only).

Inputs
  --manifest   reprocheck/manifest.tsv: the curated list of committed reports (columns report, folder, ...).
               pubhorizon itself is appended as one more folder whose source is its own horizon JSONL.
  --overrides  overrides.json: per-folder corrections, documented in the file (see OVERRIDE_KEYS).
  --horizon    collector JSONL; the public advertised segments of the LAST ok public sample are the horizon.

Ledger references are found in each folder's sources (default: its REPORT.md) with these regexes,
applied in order; spans already matched by an earlier regex are not matched again:
  COUNTED  "ledger(s)" + <=24 non-digit chars + count N + "(" [+ "range ["] A [-|–|..|,] B, where A and
           B have 5+ digits (a date such as "ledger 7570042 (2026-10-21" is left to SINGLE)
           e.g. "ledgers 7137 (8463377..8470513)", "Ledgers observed: **28561** (7390454–7419014)"
  RANGE    "ledger(s)" + <=12 non-digit chars + A [-|–|..|...|->|→|to] B
           e.g. "ledgers 8300055-8375832"
  SINGLE   "ledger(s)" / "ledger_index" / "ledger index|seq|#" + <=6 non-digit chars + N, not preceded by
           a letter (so "last_ledger=N" matches)
           e.g. "ledger **8733764", "ledger=7474933"
  JSON     "ledger_index" | "validated_seq" | "ledger_seq" | "seq" JSON key + integer
           e.g. "validated_seq": 9341764
Numbers may carry thousands commas. A match whose lower number is below MIN_LEDGER (1,000,000) is dropped
and counted as "small": every ledger index the committed reports analyse is above 7,000,000, while the
small numbers next to "ledger(s)" are counts ("ledgers | 23078") or dates ("ledgers, 2026-12").
Coverage check: every bare 7-digit number in [MIN_LEDGER, horizon tip] that no regex consumed is counted
per folder as "bare" and listed in map.json, so a reader can see what the regexes did not attribute; the
genuine ones are added per folder with an "extra" override that cites the source line.

Classes (a range counts as public only if every ledger in it is inside one advertised segment):
  PUBLIC_RECHECKABLE   every reference is inside the public horizon
  PARTIAL              some references are inside, some are not
  COMMITTED_DATA_ONLY  no reference is inside: only the committed data can be rechecked
  NO_LEDGER_REFS       the sources name no ledger index (endpoint, domain, memory or exit studies)

Hash spot-checks (PUBLIC_RECHECKABLE and PARTIAL folders, at most --spot per folder): the folder's
committed JSON/JSONL sources are searched for objects that pair a referenced ledger index with a 64-hex
ledger hash (keys in SEQ_KEYS / HASH_KEYS). The lowest, middle and highest such ledgers are fetched from
--public with `ledger` and the returned ledger_hash is compared: MATCH, MISMATCH, or the RPC error.
Online runs store every request and response field used in --spot-file; --offline never touches the
network and re-derives every verdict from --spot-file and the committed sources, so a reader can check
the published map byte-for-byte.

  python3 -u map_reports.py --horizon data/horizon.jsonl --spot-file data/spotchecks.jsonl --out out
  python3 -u map_reports.py --horizon data/horizon.jsonl --spot-file data/spotchecks.jsonl --out out --offline
"""

import argparse
import csv
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_horizon as L  # noqa: E402

PUBLIC = "https://rpc.testnet.postfiat.org"
MIN_LEDGER = 1_000_000
BARE = re.compile(r"(?<![0-9A-Za-z.,])(\d{7})(?![0-9A-Za-z])")
NUM = r"(\d{1,3}(?:,\d{3})+|\d+)"
BIG = r"(\d{1,3}(?:,\d{3})+|\d{5,})"  # COUNTED bounds: 5+ digits, so "(2026-10" is not a range
REGEXES = [
    (
        "COUNTED",
        re.compile(
            r"\bledgers?\b[^0-9\n]{0,24}"
            + NUM
            + r"\**\s*\((?:range\s*\[)?"
            + BIG
            + r"\s*(?:-|–|\.\.|,)\s*"
            + BIG,
            re.I,
        ),
    ),
    ("RANGE", re.compile(r"\bledgers?\b[^0-9\n]{0,12}" + NUM + r"\s*(?:->|→|-|–|\.{2,3}|to)\s*" + NUM, re.I)),
    (
        "SINGLE",
        re.compile(r"(?<![A-Za-z])ledger(?:s|_index|[ _](?:index|seq)|\s*#)?\b[^0-9\n]{0,6}" + NUM, re.I),
    ),
    ("JSON", re.compile(r'"(?:ledger_index|validated_seq|ledger_seq|seq)"\s*:\s*"?(\d+)')),
]
SEQ_KEYS = ("ledger_index", "validated_seq", "ledger_seq", "seq")
HASH_KEYS = ("ledger_hash", "validated_hash", "hash")
HEX64 = re.compile(r"^[0-9A-Fa-f]{64}$")
CLASSES = ("PUBLIC_RECHECKABLE", "PARTIAL", "COMMITTED_DATA_ONLY", "NO_LEDGER_REFS")
OVERRIDE_KEYS = {"sources", "exclude", "extra", "note"}


def num(s):
    return int(s.replace(",", ""))


def extract_refs(text, small=None, consumed=None):
    """[(kind, lo, hi, matched_text)] in text order; ranges are normalised so lo <= hi. Matches below
    MIN_LEDGER are appended to `small`; the (start, end) of every match is appended to `consumed`."""
    taken = []
    refs = []
    for kind, rx in REGEXES:
        for m in rx.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            if kind == "COUNTED":
                lo, hi = sorted((num(m.group(2)), num(m.group(3))))
            elif kind == "RANGE":
                lo, hi = sorted((num(m.group(1)), num(m.group(2))))
            else:
                lo = hi = num(m.group(1))
            if consumed is not None:
                consumed.append((m.start(), m.end()))
            if lo < MIN_LEDGER:
                if small is not None:
                    small.append(m.group(0))
                continue
            refs.append((m.start(), kind, lo, hi, m.group(0)))
    refs.sort()
    return [r[1:] for r in refs]


def bare_numbers(text, consumed, tip):
    """Sorted distinct 7-digit numbers in [MIN_LEDGER, tip] outside every consumed span."""
    out = set()
    for m in BARE.finditer(text):
        n = int(m.group(1))
        if MIN_LEDGER <= n <= tip and not any(s <= m.start() < e for s, e in consumed):
            out.add(n)
    return sorted(out)


def inside(lo, hi, segs):
    return any(s_lo <= lo and hi <= s_hi for s_lo, s_hi in segs)


def classify(refs, segs):
    """(class, n_public, n_not_public) for refs [(lo, hi)]."""
    if not refs:
        return "NO_LEDGER_REFS", 0, 0
    n_pub = sum(1 for lo, hi in refs if inside(lo, hi, segs))
    n_not = len(refs) - n_pub
    if n_not == 0:
        return "PUBLIC_RECHECKABLE", n_pub, 0
    if n_pub == 0:
        return "COMMITTED_DATA_ONLY", 0, n_not
    return "PARTIAL", n_pub, n_not


def last_public_segments(path):
    """(slot, due, segments) of the last sample whose public query succeeded."""
    best = None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            pub = row.get("public") or {}
            if row.get("kind") == "sample" and pub.get("ok"):
                best = (row.get("slot"), row.get("due"), [tuple(s) for s in pub["info"]["segments"]])
    if best is None:
        raise SystemExit(f"no ok public sample in {path}")
    return best


def read_manifest(path):
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    return [(r["folder"], r["report"]) for r in rows]


def load_overrides(path):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    folders = doc.get("folders", {})
    for folder, ov in folders.items():
        bad = set(ov) - OVERRIDE_KEYS
        if bad:
            raise SystemExit(f"overrides: unknown key(s) {sorted(bad)} for {folder}")
    return folders


def hash_pairs(obj, out):
    """Collect {seq: hash} from every dict in a JSON value that carries both a seq and a 64-hex hash key."""
    if isinstance(obj, dict):
        seq = next((obj[k] for k in SEQ_KEYS if isinstance(obj.get(k), int | str)), None)
        hsh = next((obj[k] for k in HASH_KEYS if isinstance(obj.get(k), str) and HEX64.match(obj[k])), None)
        if seq is not None and hsh is not None and str(seq).isdigit():
            out.setdefault(int(seq), set()).add(hsh.upper())
        for v in obj.values():
            hash_pairs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            hash_pairs(v, out)


def committed_hashes(root, sources):
    out = {}
    for src in sources:
        if not src.endswith((".json", ".jsonl")):
            continue
        with open(os.path.join(root, src), encoding="utf-8") as fh:
            if src.endswith(".jsonl"):
                for line in fh:
                    if line.strip():
                        hash_pairs(json.loads(line), out)
            else:
                hash_pairs(json.load(fh), out)
    return out


def pick_spots(candidates, n):
    """Lowest, middle, highest (deduplicated, ascending) of sorted candidate ledgers, at most n."""
    c = sorted(candidates)
    if len(c) <= n:
        return c
    idx = sorted({0, len(c) // 2, len(c) - 1}) if n >= 3 else [0, len(c) - 1][:n]
    return [c[i] for i in idx][:n]


def verdict(committed, public_status, public_hash):
    if public_status != "present":
        return public_status
    if not committed or len(committed) != 1:
        return "AMBIGUOUS_COMMITTED"
    return "MATCH" if public_hash and public_hash.upper() == next(iter(committed)) else "MISMATCH"


def fetch(url, ledger, rpc, pause, sleep):
    result, attempts, errors = rpc(url, "ledger", {"ledger_index": ledger})
    sleep(pause)
    if result is None:
        return {"status": "no_response", "hash": None, "attempts": attempts, "errors": errors}
    if result.get("status") == "error":
        status = result.get("error") or "error"
        return {"status": status, "hash": None, "attempts": attempts, "errors": errors}
    led = result.get("ledger") or {}
    idx = int(led.get("ledger_index", -1))
    status = "present" if idx == ledger else f"wrong_index:{idx}"
    return {"status": status, "hash": led.get("ledger_hash"), "attempts": attempts, "errors": errors}


def build(args, rpc=L.rpc, sleep=time.sleep):
    root = os.path.abspath(args.root)
    slot, due, segs = last_public_segments(args.horizon)
    overrides = load_overrides(args.overrides)
    # pubhorizon is always mapped once, from its own horizon JSONL, even when the manifest lists its REPORT.md
    entries = [e for e in read_manifest(os.path.join(root, args.manifest)) if e[0] != "pubhorizon"]
    entries.append(("pubhorizon", None))
    stored = {}
    if args.offline:
        with open(args.spot_file, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    row = json.loads(line)
                    stored[(row["folder"], row["ledger"])] = row
    spot_rows = []
    folders = []
    for folder, report in entries:
        ov = overrides.get(folder, {})
        sources = ov.get("sources") or [report]
        refs, small, bare = [], [], set()
        tip = max(hi for _, hi in segs)
        for src in sources:
            with open(os.path.join(root, src), encoding="utf-8") as fh:
                text = fh.read()
            consumed = []
            refs += [(src, *r) for r in extract_refs(text, small, consumed)]
            bare.update(bare_numbers(text, consumed, tip))
        exclude = {tuple(x) if isinstance(x, list) else (x, x) for x in ov.get("exclude", [])}
        kept = [r for r in refs if (r[2], r[3]) not in exclude]
        spans = sorted({(r[2], r[3]) for r in kept} | {tuple(x) for x in ov.get("extra", [])})
        cls, n_pub, n_not = classify(spans, segs)
        rec = {
            "folder": folder,
            "report": report,
            "sources": sources,
            "class": cls,
            "matches": len(refs),
            "excluded": len(refs) - len(kept),
            "small": len(small),
            "bare": sorted(bare),
            "spans": len(spans),
            "public_spans": n_pub,
            "not_public_spans": n_not,
            "lowest": spans[0][0] if spans else None,
            "highest": max(hi for _, hi in spans) if spans else None,
            "note": ov.get("note", ""),
            "spotchecks": [],
        }
        if cls in ("PUBLIC_RECHECKABLE", "PARTIAL"):
            hashes = committed_hashes(root, sources)
            ref_ledgers = {x for lo, hi in spans for x in hashes if lo <= x <= hi}
            pub = [x for x in ref_ledgers if L.held(x, segs)]
            for led in pick_spots(pub, args.spot):
                committed = sorted(hashes[led])
                if args.offline:
                    got = stored.get((folder, led))
                    if got is None:
                        raise SystemExit(f"--offline: no stored spot-check for {folder} ledger {led}")
                    pstat, phash = got["public_status"], got["public_hash"]
                    if got["committed"] != committed:
                        raise SystemExit(f"--offline: committed hash changed for {folder} ledger {led}")
                    row = got
                else:
                    r = fetch(args.public, led, rpc, args.pause, sleep)
                    pstat, phash = r["status"], r["hash"]
                    row = {
                        "folder": folder,
                        "ledger": led,
                        "committed": committed,
                        "public_status": pstat,
                        "public_hash": phash,
                        "attempts": r["attempts"],
                        "errors": r["errors"],
                        "fetched": L.utcnow(),
                    }
                row = dict(row, verdict=verdict(set(committed), pstat, phash))
                spot_rows.append(row)
                rec["spotchecks"].append({"ledger": led, "verdict": row["verdict"]})
        folders.append(rec)
    return {"horizon": {"slot": slot, "due": due, "segments": segs}, "folders": folders}, spot_rows


def counts(doc):
    c = {k: 0 for k in CLASSES}
    for f in doc["folders"]:
        c[f["class"]] += 1
    return c


def markdown(doc):
    h = doc["horizon"]
    segs = ",".join(f"{a}-{b}" for a, b in h["segments"])
    c = counts(doc)
    lines = [
        "# pubhorizon report map",
        "",
        f"Horizon: last ok public sample slot {h['slot']} (due {h['due']}), advertised `{segs}`.",
        "",
        "| class | folders |",
        "|---|---|",
    ]
    lines += [f"| {k} | {c[k]} |" for k in CLASSES]
    lines += [
        f"| total | {len(doc['folders'])} |",
        "",
        "| folder | class | matches | small | excluded | bare | spans | public | not public | lowest |"
        " highest | spot-checks |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for f in doc["folders"]:
        spots = " ".join(f"{s['ledger']}:{s['verdict']}" for s in f["spotchecks"]) or "-"
        lines.append(
            f"| {f['folder']} | {f['class']} | {f['matches']} | {f['small']} | {f['excluded']} | "
            f"{len(f['bare'])} | {f['spans']} | "
            f"{f['public_spans']} | {f['not_public_spans']} | {f['lowest'] or '-'} | {f['highest'] or '-'} | "
            f"{spots} |"
        )
    return "\n".join(lines) + "\n"


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = os.path.dirname(os.path.abspath(__file__))
    p.add_argument("--root", default=os.path.dirname(here), help="repository root")
    p.add_argument("--manifest", default="reprocheck/manifest.tsv", help="relative to --root")
    p.add_argument("--overrides", default=os.path.join(here, "overrides.json"))
    p.add_argument("--horizon", required=True)
    p.add_argument("--spot-file", required=True, help="written online, read with --offline")
    p.add_argument("--out", required=True, help="directory for map.json and map.md")
    p.add_argument("--public", default=PUBLIC)
    p.add_argument("--spot", type=int, default=3, help="max hash spot-checks per folder")
    p.add_argument("--pause", type=float, default=1.0)
    p.add_argument("--offline", action="store_true", help="no network; re-derive from --spot-file")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    doc, spot_rows = build(args)
    os.makedirs(args.out, exist_ok=True)
    if not args.offline:
        with open(args.spot_file, "w", encoding="utf-8") as fh:
            for row in spot_rows:
                fh.write(json.dumps({k: v for k, v in row.items() if k != "verdict"}, sort_keys=True) + "\n")
    with open(os.path.join(args.out, "map.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
        fh.write("\n")
    with open(os.path.join(args.out, "map.md"), "w", encoding="utf-8") as fh:
        fh.write(markdown(doc))
    c = counts(doc)
    bad = sum(1 for r in spot_rows if r["verdict"] != "MATCH")
    print(
        f"{L.utcnow()} folders={len(doc['folders'])} "
        + " ".join(f"{k}={c[k]}" for k in CLASSES)
        + f" spotchecks={len(spot_rows)} not_match={bad} offline={args.offline}",
        flush=True,
    )
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
