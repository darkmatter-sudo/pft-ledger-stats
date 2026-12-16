"""Grade harness.py output for the PR #727 review: base, head and merged-head results against the wants.

Usage: python3 -I -B compare.py <wants.jsonl> <base.jsonl> <head.jsonl> <merged.jsonl>
One CASE line per case (base / head / merged label, class, note), a class table, and "COMPARE fails=N"
(exit 1 if N > 0). A case fails when:
  - base differs from want_base, or head or merged differs from want_head (merged must equal head:
    main did not touch the monitor, the doctor, the test file or the runbook since the merge base)
  - any spooled alert breaks the envelope contract (schema, event_id = sha256 of its identity and the
    file name, incident block = the runbook table row for its severity, runbook link, 0600/0700 modes,
    and for the snapshot's own alert: severity/criticals/warnings/generated_utc = the snapshot's)
  - a snapshot has an alert_event that does not point at a spooled file
  - a stale symlinked report's target was removed
Classes: unchanged (base label = head label), fixed (changed as the PR intends), other (changed, but not
the intended fix; the README explains each), gap (head still has no snapshot/alert for a real doctor
failure, not something the PR claims to fix).
"""

import collections
import json
import sys


def read(path):
    with open(path, encoding="utf-8") as f:
        return {r["id"]: r for r in map(json.loads, f)}


def klass(want, base_label, head_label):
    if base_label == head_label:
        return "unchanged"
    if want["note"].startswith("OTHER"):
        return "other"
    if want["note"].startswith("GAP"):
        return "gap"
    return "fixed"


def problems(r):
    out = [f"contract {eid}: {','.join(p)}" for eid, p in r["contract"].items() if p]
    if r["alert_link"] == "broken":
        out.append("alert_event does not point at a spooled file")
    if r.get("symlink_target_intact") is False:
        out.append("symlink target removed")
    if r["exit"] is None:
        out.append("timeout")
    return out


def main(wants_path, base_path, head_path, merged_path):
    wants = read(wants_path)
    trees = {"base": read(base_path), "head": read(head_path), "merged": read(merged_path)}
    if any(list(t) != list(wants) for t in trees.values()):
        print("FAIL case ids/order differ between wants and results")
        return 1
    fails = 0
    table = collections.Counter()
    for cid, w in wants.items():
        lab = {t: trees[t][cid]["label"] for t in trees}
        ok = (
            lab["base"] == w["want_base"]
            and lab["head"] == w["want_head"]
            and lab["merged"] == w["want_head"]
        )
        probs = [f"{t}: {p}" for t in trees for p in problems(trees[t][cid])]
        ok = ok and not probs
        k = klass(w, lab["base"], lab["head"])
        table[k] += 1
        fails += not ok
        crash = trees["head"][cid]["crash_at"] if trees["head"][cid]["exception"] else None
        print(
            f"CASE {'ok  ' if ok else 'FAIL'} {cid} [{w['kind']}] class={k} "
            f"base={lab['base']} head={lab['head']} "
            f"merged={'=head' if lab['merged'] == lab['head'] else lab['merged']}"
            + (f" head_crash_at={crash}" if crash else "")
            + (f" | {w['note']}" if w["note"] else "")
        )
        if lab["base"] != w["want_base"]:
            print(f"  want_base={w['want_base']}")
        if lab["head"] != w["want_head"]:
            print(f"  want_head={w['want_head']}")
        for p in probs:
            print(f"  PROBLEM {p}")
    alerts = sum(trees["head"][c]["spooled"] for c in wants)
    print(
        f"CASES total={len(wants)} fake={sum(w['kind'] == 'fake' for w in wants.values())} "
        f"real_doctor={sum(w['kind'] != 'fake' for w in wants.values())}"
    )
    classes = {c: klass(w, trees["base"][c]["label"], trees["head"][c]["label"]) for c, w in wants.items()}
    for k in ("fixed", "unchanged", "other", "gap"):
        print(f"TABLE class={k} n={table[k]} ids={','.join(c for c in wants if classes[c] == k)}")
    print(f"CONTRACT head spooled alerts checked={alerts}")
    print(f"COMPARE fails={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
