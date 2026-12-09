"""exitattr core: counter runs -> exit events, seeded control windows. Stdlib only, no I/O.

An "exit" is one increment of pft_statewatch_full_exits_total (statewatch: full.transitions minus 1 while
full), i.e. the node left mode full once. The counter restarts at 0 when postfiatd restarts.
"""

import random

NODES = ("postfiatd", "postfiatd-sentry")
SHORT = {"postfiatd": "val", "postfiatd-sentry": "sen"}
GAP_S = 60  # a scrape gap longer than this splits a run (scrape interval is 15 s)
SLICE_BEFORE = 600  # metric slice per window: [t - 600, t + 300]
SLICE_AFTER = 300
CONTROLS_PER_EVENT = 10
CONTROL_QUIET_S = 1800  # a control sits >= 30 min from any exit, reset or gap on either node
CONTROL_SPACING_S = 900  # and >= 15 min from every other control
SEED = "exitattr-v1"


def iso(ts):
    import time

    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ts)))


def runs_from_samples(samples, gap_s=GAP_S):
    """[(ts, value)] sorted -> runs [start, end, value, n]; a new run on a value change or a gap > gap_s."""
    runs = []
    for ts, v in samples:
        if runs and runs[-1][2] == v and ts - runs[-1][1] <= gap_s:
            runs[-1][1] = ts
            runs[-1][3] += 1
        else:
            runs.append([ts, ts, v, 1])
    return runs


def events_from_runs(container, runs):
    """Counter runs -> (events, resets, gaps).

    Between consecutive runs a -> b: b.value > a.value adds b.value - a.value exits; b.value < a.value is a
    counter reset (process restart) and adds b.value exits made by the new process before its first sample.
    Every exit is observed at b.start (first sample showing it) and happened after a.end."""
    events, resets, gaps = [], [], []
    for a, b in zip(runs, runs[1:], strict=False):
        if b[0] - a[1] > GAP_S:
            gaps.append({"container": container, "from": a[1], "to": b[0]})
        if b[2] >= a[2]:
            k = b[2] - a[2]
        else:
            resets.append({"container": container, "t": b[0], "before": a[2], "after": b[2]})
            k = b[2]
        for i in range(int(k)):
            events.append(
                {
                    "id": "%s-%s-%d" % (SHORT[container], iso(b[0]).replace("-", "").replace(":", ""), i),
                    "container": container,
                    "t_obs": b[0],
                    "t_prev": a[1],
                    "multi": int(k),
                    "across_gap": b[0] - a[1] > GAP_S,
                    "after_reset": b[2] < a[2],
                }
            )
    return events, resets, gaps


def reconcile(container, runs, events):
    """Counter-to-event reconciliation: sum of increments (reset-aware) must equal the event count."""
    inc = 0
    segs = []
    seg_start = runs[0][2] if runs else 0
    for a, b in zip(runs, runs[1:], strict=False):
        if b[2] >= a[2]:
            inc += b[2] - a[2]
        else:
            segs.append((seg_start, a[2]))
            seg_start = 0
            inc += b[2]
    if runs:
        segs.append((seg_start, runs[-1][2]))
    n = sum(1 for e in events if e["container"] == container)
    return {
        "container": container,
        "segments": segs,
        "increments": int(inc),
        "events": n,
        "ok": int(inc) == n,
    }


def pick_controls(event, all_runs, events, resets, gaps, w0, w1, chosen=None):
    """Seeded control times for one event: same node, inside one constant run (no exit, reset or gap in the
    slice), >= CONTROL_QUIET_S from every exit/reset/gap on either node, >= CONTROL_SPACING_S apart."""
    rng = random.Random("%s:%s" % (SEED, event["id"]))
    chosen = chosen if chosen is not None else []
    busy = [e["t_obs"] for e in events] + [r["t"] for r in resets]
    for g in gaps:
        busy += [g["from"], g["to"]]
    runs = all_runs[event["container"]]
    lo, hi = w0 + SLICE_BEFORE + CONTROL_QUIET_S, w1 - SLICE_AFTER - CONTROL_QUIET_S
    out = []
    tries = 0
    while len(out) < CONTROLS_PER_EVENT:
        tries += 1
        if tries > 100000:
            raise RuntimeError("cannot place controls for %s" % event["id"])
        t = rng.randint(lo, hi)
        if any(abs(t - b) < CONTROL_QUIET_S for b in busy):
            continue
        if any(abs(t - c) < CONTROL_SPACING_S for c in chosen):
            continue
        if not any(r[0] <= t - SLICE_BEFORE and t + SLICE_AFTER <= r[1] for r in runs):
            continue
        chosen.append(t)
        out.append(
            {
                "id": "%s-c%02d" % (event["id"], len(out)),
                "container": event["container"],
                "t_obs": t,
                "of": event["id"],
            }
        )
    return out


def all_controls(all_runs, events, resets, gaps, w0, w1):
    chosen = []
    out = []
    for e in sorted(events, key=lambda e: (e["t_obs"], e["id"])):
        out += pick_controls(e, all_runs, events, resets, gaps, w0, w1, chosen)
    return out
