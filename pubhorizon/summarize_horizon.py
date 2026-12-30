#!/usr/bin/env python3
"""Summarize the 24 h horizon JSONL written by collect_horizon.py (stdlib only, offline, deterministic).

Per endpoint (public, own) it counts slots, ok/failed samples, retries and failed attempts by error, and
reports the history floor and tip: every distinct floor with the first/last slot it was seen, the number of
floor changes, the largest number of advertised segments (more than one = a hole in the advertised history),
tip min/max and the mean close rate (ledgers per minute between the first and last ok sample), and every
build_version and server_state seen. For slots where both endpoints answered it compares the tips
(own - public) and, when both report the same validated_seq, the validated hash.

  python3 -I summarize_horizon.py --horizon data/horizon.jsonl --out report/
writes report/horizon-summary.json and report/horizon-summary.md; the same input gives byte-identical files.
"""

import argparse
import json
import os
import statistics
from collections import Counter
from datetime import datetime

OUTPUTS = ("horizon-summary.json", "horizon-summary.md")


def parse_t(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


def load(path):
    rows = []
    with open(path) as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise SystemExit(f"{path}:{n}: not JSON ({e})") from None
    return rows


def endpoint(rows, key):
    """Summary of one endpoint (`public` or `own`) over the sample rows."""
    ok = []
    failed = []
    retries = 0
    errors = Counter()
    for r in rows:
        s = r.get(key) or {}
        retries += s.get("retries", 0)
        for e in s.get("errors", []):
            errors[e.split(":")[0]] += 1
        info = s.get("info") or {}
        if s.get("ok") and "floor" in info and info["floor"] is not None:
            ok.append((r["slot"], r["due"], info))
        else:
            failed.append({"slot": r["slot"], "due": r["due"], "info": info, "errors": s.get("errors", [])})
    floors = {}
    changes = 0
    prev = None
    for slot, due, info in ok:
        f = info["floor"]
        d = floors.setdefault(f, {"floor": f, "first_slot": slot, "first_due": due, "samples": 0})
        d["last_slot"], d["last_due"] = slot, due
        d["samples"] += 1
        if prev is not None and f != prev:
            changes += 1
        prev = f
    out = {
        "samples_ok": len(ok),
        "samples_failed": len(failed),
        "failed": failed,
        "retries": retries,
        "failed_attempts_by_error": dict(sorted(errors.items())),
        "floors": [floors[f] for f in sorted(floors)],
        "floor_changes": changes,
        "max_segments": max((len(i["segments"]) for _, _, i in ok), default=0),
        "multi_segment_slots": [slot for slot, _, i in ok if len(i["segments"]) > 1],
        "build_versions": dict(sorted(Counter(i.get("build_version") for _, _, i in ok).items())),
        "server_states": dict(sorted(Counter(i.get("server_state") for _, _, i in ok).items())),
    }
    if ok:
        tips = [i["tip"] for _, _, i in ok]
        depth = [i["tip"] - i["floor"] + 1 for _, _, i in ok]
        out.update(
            tip_min=min(tips),
            tip_max=max(tips),
            history_depth_min=min(depth),
            history_depth_max=max(depth),
        )
        minutes = (parse_t(ok[-1][1]) - parse_t(ok[0][1])).total_seconds() / 60
        if minutes > 0:
            out["ledgers_per_minute"] = round((ok[-1][2]["tip"] - ok[0][2]["tip"]) / minutes, 2)
    return out


def compare(rows):
    """own - public tip per slot where both answered, and validated-hash agreement on equal seqs."""
    diffs = []
    same_seq = agree = 0
    disagree = []
    for r in rows:
        p = (r.get("public") or {}).get("info") or {}
        o = (r.get("own") or {}).get("info") or {}
        if not (r["public"].get("ok") and r["own"].get("ok")) or p.get("tip") is None or o.get("tip") is None:
            continue
        diffs.append(o["tip"] - p["tip"])
        if p.get("validated_seq") is not None and p.get("validated_seq") == o.get("validated_seq"):
            same_seq += 1
            if p.get("validated_hash") == o.get("validated_hash"):
                agree += 1
            else:
                disagree.append(r["slot"])
    return {
        "slots_both_ok": len(diffs),
        "tip_diff_own_minus_public": dict(sorted(Counter(diffs).items())),
        "tip_diff_median": statistics.median(diffs) if diffs else None,
        "tip_diff_max_abs": max((abs(d) for d in diffs), default=None),
        "same_validated_seq_slots": same_seq,
        "same_seq_hash_agree": agree,
        "same_seq_hash_disagree_slots": disagree,
    }


def summarize(rows):
    rows = sorted(rows, key=lambda r: r["slot"])
    samples = [r for r in rows if r.get("kind") == "sample"]
    missed = [r["slot"] for r in rows if r.get("kind") == "missed"]
    slots = [r["slot"] for r in rows]
    return {
        "rows": len(rows),
        "first_due": rows[0]["due"] if rows else None,
        "last_due": rows[-1]["due"] if rows else None,
        "slots_unique": len(set(slots)),
        "slots_contiguous_from_0": slots == list(range(len(slots))),
        "samples": len(samples),
        "missed_slots": missed,
        "public": endpoint(samples, "public"),
        "own": endpoint(samples, "own"),
        "compare": compare(samples),
    }


def markdown(s):
    lines = [
        "# Horizon window summary",
        "",
        f"Rows {s['rows']} (slots unique {s['slots_unique']},"
        f" contiguous from 0: {s['slots_contiguous_from_0']}),"
        f" samples {s['samples']}, missed slots {len(s['missed_slots'])}; first due {s['first_due']},"
        f" last due {s['last_due']}.",
        "",
        "| | public | own node |",
        "|---|---|---|",
    ]
    pub, own = s["public"], s["own"]
    for label, key in [
        ("samples ok", "samples_ok"),
        ("samples failed", "samples_failed"),
        ("retries", "retries"),
        ("floor changes", "floor_changes"),
        ("max advertised segments", "max_segments"),
        ("tip min", "tip_min"),
        ("tip max", "tip_max"),
        ("history depth min (ledgers)", "history_depth_min"),
        ("history depth max (ledgers)", "history_depth_max"),
        ("ledgers per minute", "ledgers_per_minute"),
    ]:
        lines.append(f"| {label} | {pub.get(key, '-')} | {own.get(key, '-')} |")
    for label, key in [("build_version", "build_versions"), ("server_state", "server_states")]:
        fmt = lambda d: ", ".join(f"{k} x{v}" for k, v in d.items()) or "-"  # noqa: E731
        lines.append(f"| {label} | {fmt(pub[key])} | {fmt(own[key])} |")
    for name, e in [("public", pub), ("own node", own)]:
        lines += [
            "",
            f"## {name} floors",
            "",
            "| floor | first due | last due | samples |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {f['floor']} | {f['first_due']} | {f['last_due']} | {f['samples']} |" for f in e["floors"]
        ]
        if e["failed_attempts_by_error"]:
            lines.append("")
            lines.append(
                "Failed attempts by error: "
                + ", ".join(f"{k} x{v}" for k, v in e["failed_attempts_by_error"].items())
            )
    c = s["compare"]
    lines += [
        "",
        "## own vs public",
        "",
        f"Slots where both answered: {c['slots_both_ok']}. Tip difference own - public (ledgers: slots):"
        f" {', '.join(f'{k}: {v}' for k, v in c['tip_diff_own_minus_public'].items()) or '-'};"
        f" median {c['tip_diff_median']}, max |diff| {c['tip_diff_max_abs']}.",
        f"Same validated_seq in {c['same_validated_seq_slots']} slots:"
        f" hash agrees {c['same_seq_hash_agree']},"
        f" disagrees {len(c['same_seq_hash_disagree_slots'])}.",
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--horizon", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    s = summarize(load(a.horizon))
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, OUTPUTS[0]), "w") as f:
        json.dump(s, f, indent=1, sort_keys=True)
        f.write("\n")
    with open(os.path.join(a.out, OUTPUTS[1]), "w") as f:
        f.write(markdown(s))
    pub = s["public"]
    print(
        f"rows={s['rows']} samples={s['samples']} missed={len(s['missed_slots'])}"
        f" public_ok={pub['samples_ok']}"
        f" public_failed={pub['samples_failed']} retries={pub['retries']}"
        f" floors={[f['floor'] for f in pub['floors']]} max_segments={pub['max_segments']}"
        f" tip={pub.get('tip_min')}..{pub.get('tip_max')} own_ok={s['own']['samples_ok']}"
        f" both_ok={s['compare']['slots_both_ok']}"
    )


if __name__ == "__main__":
    main()
