"""REPORT.md, results.json, verdict and chart for analyze_vhsaudit.py (no network, no wall clock)."""

import math
import statistics

import lib_vhsaudit as L

CLASSES = ("match", "within-tolerance", "mismatch", "not-observed")
# categorical slots 1-4 of the dataviz reference palette (light surface), fixed order
COLORS = {"match": "#2a78d6", "within-tolerance": "#eb6834", "mismatch": "#1baf7a", "not-observed": "#eda100"}


def iso(t):
    from datetime import datetime, timezone

    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def short(k):
    return k[:10] + "..." if k and len(k) > 12 else (k or "")


def expected_rows(ctx):
    """Polls x validators: every scheduled poll contributes the validators it listed, a failed or
    skipped poll the validators of the previous successful poll (the first one for leading failures)."""
    polls = ctx["polls"]
    first = next((p[3] for p in polls if p[3] is not None), [])
    last, n = None, 0
    for p in polls:
        if p[3] is not None:
            last = p[3]
            n += len(p[3])
        else:
            n += len(last if last is not None else first)
    return n


def verdict(ctx):
    cov = ctx["res"]["coverage"]
    return (not cov["unlogged"]) and sum(ctx["counts"].values()) == expected_rows(ctx) and bool(ctx["polls"])


def results(ctx):
    res = ctx["res"]
    return {
        "record": ctx["record"],
        "record_sha256": ctx["record_sha256"],
        "polls_scheduled": len(ctx["polls"]),
        "polls_ok": sum(1 for p in ctx["polls"] if p[3] is not None),
        "rows": len(res["rows"]),
        "rows_expected": expected_rows(ctx),
        "counts": ctx["counts"],
        "sensitivity": {str(k): v for k, v in ctx["sens"].items()},
        "coverage": {k: v for k, v in res["coverage"].items()},
        "blind_intervals": [
            [round(a, 3), (None if b == math.inf else round(b, 3)), r] for a, b, r in res["blinds"]
        ],
        "chain_len": res["chain_len"],
        "forks": res["forks"],
        "phase_consistent": res["phase_ok"],
        "calc_ranges": {str(n): [round(a, 3), round(b, 3)] for n, (a, b) in sorted(res["ranges"].items())},
        "unl": ctx["unl"],
        "signing": ctx["signing"],
        "current": {
            "tally": ctx["current"][0],
            "lag_p50": L.nearest_rank(ctx["current"][1], 50),
            "lag_p99": L.nearest_rank(ctx["current"][1], 99),
        },
        "derivations": [
            {**d, "range": [round(d["range"][0], 3), round(d["range"][1], 3)], "c": round(d["c"], 3)}
            for d in ctx["deriv"]
        ],
        "verdict": "PASS" if verdict(ctx) else "FAIL",
    }


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def markdown(ctx):
    res, rec, polls = ctx["res"], ctx["rec"], ctx["polls"]
    s0 = rec["sessions"][0]
    cov = res["coverage"]
    c = ctx["counts"]
    total_rows = sum(c.values())
    ok_polls = [p for p in polls if p[3] is not None]
    md = []
    md.append("# vhsaudit: VHS agreement_1h recomputed from our own node\n")
    md.append(
        f"Record `{ctx['record']}` (sha256 `{ctx['record_sha256']}`). Stream recording from "
        f"{iso(res['first_t'])} to {iso(res['last_t'])}; {len(polls)} scheduled VHS polls every "
        f"{s0['poll_s']:.0f} s from {iso(s0['poll0'])}, {len(ok_polls)} answered with HTTP 200. "
        f"Verdict: **{'PASS' if verdict(ctx) else 'FAIL'}** (zero unlogged ledger gaps and complete row "
        "accounting).\n"
    )
    md.append("## Coverage\n")
    md.append(
        table(
            ["item", "value"],
            [
                ("ledgers streamed", f"{cov['streamed']} ({cov['first']}..{cov['last']})"),
                ("missing indices inside logged gaps", cov["logged"]),
                ("**missing indices NOT inside a logged gap**", f"**{len(cov['unlogged'])}**"),
                ("gap lines", cov["gaps"]),
                ("blind intervals (disconnect / restart / stream_skip)", len(res["blinds"])),
                ("collector sessions", len(rec["sessions"])),
                ("record lines", rec["lines"]),
                ("VHS-style bucket candidates (hashes with >1 signing key, one per index)", res["chain_len"]),
                ("indices where that pick is not the validated hash", res["forks"]),
            ],
        )
    )
    md.append("")
    md.append("## Classification of every (poll, validator) row\n")
    md.append(
        f"Rows = polls x validators listed = **{total_rows}** (expected {expected_rows(ctx)}). "
        "`match`: our recomputation at the chosen calculation time gives exactly the VHS `missed` and "
        "`total`. `within-tolerance`: the VHS `missed` lies inside the range our recomputation gives over "
        f"the tolerance family (every feasible calculation time widened by {2.0:.0f} s, bucket size within "
        "+-1). `mismatch`: outside it. `not-observed`: the poll failed or the bucket window was not fully "
        "recorded by our node. See README for the derivation.\n"
    )
    md.append(
        table(
            ["class", "rows", "share"],
            [(k, c[k], f"{100 * c[k] / total_rows:.2f}%" if total_rows else "-") for k in CLASSES]
            + [("**sum**", f"**{total_rows}**", "100%")],
        )
    )
    md.append("\nSensitivity to the first-seen allowance (same rows, allowance in seconds):\n")
    md.append(
        table(
            ["allowance"] + list(CLASSES),
            [(f"{a:.0f} s", *(ctx["sens"][a][k] for k in CLASSES)) for a in sorted(ctx["sens"])],
        )
    )
    md.append("")
    nf = {}
    for r in res["rows"]:
        if r["cls"] == "not-observed":
            nf[r["why"]] = nf.get(r["why"], 0) + 1
    if nf:
        md.append("`not-observed` reasons:\n")
        md.append(table(["reason", "rows"], sorted(nf.items())))
        md.append("")
    md.append("## VHS calculation times\n")
    md.append(
        "VHS recalculates every 3600 s; a changed answer between two polls brackets one calculation. "
        f"All observed changes share one phase: **{'yes' if res['phase_ok'] else 'no'}**.\n"
    )
    rows = []
    for p in polls:
        n = p[0]
        if n in res["ranges"]:
            a, b = res["ranges"][n]
            rows.append((n, iso(p[1]), f"{iso(a)} .. {iso(b)}", f"{b - a:.1f} s"))
        else:
            rows.append((n, "-", "poll failed: " + str(p[5]), "-"))
    md.append("<details><summary>per-poll calculation-time range</summary>\n")
    md.append(table(["poll", "requested", "bucket calculated in", "width"], rows))
    md.append("\n</details>\n")
    md.append("## Per validator\n")
    md.append(
        "Counts over all polls; `max |dmissed|` = largest |our missed - VHS missed| on observed rows. "
        "Differences describe what our node saw versus what VHS reported; they are not a judgement of any "
        "validator or of the VHS operators.\n"
    )
    md.append(
        table(
            ["validator (master key)", "domain (VHS)", *CLASSES, "max |dmissed|"],
            [
                (f"`{short(e['key'])}`", e["domain"], *(e[k] for k in CLASSES), e["max_abs_dmissed"])
                for e in ctx["perval"]
            ],
        )
    )
    md.append("")
    md.append("## UNL flag vs the published validator list\n")
    u = ctx["unl"]
    if u:
        agree = sum(1 for x in u if not x["vhs_only"] and not x["vl_only"])
        md.append(
            f"{agree} of {len(u)} polls: the set of validators VHS marks `unl` equals the master keys in "
            "the VL mirror fetched at or before the poll.\n"
        )
        md.append(
            table(
                [
                    "poll",
                    "VL fetch",
                    "VL seq",
                    "VHS unl",
                    "VL",
                    "both",
                    "VHS only",
                    "VL only",
                    "VL key absent from VHS",
                ],
                [
                    (
                        x["poll"],
                        x["vl_n"],
                        x["vl_seq"],
                        x["vhs_unl"],
                        x["vl"],
                        x["both"],
                        len(x["vhs_only"]),
                        len(x["vl_only"]),
                        len(x["vl_not_in_vhs"]),
                    )
                    for x in u
                    if x["poll"] in (u[0]["poll"], u[-1]["poll"]) or x["vhs_only"] or x["vl_only"]
                ],
            )
        )
        md.append("")
    md.append("## Signing keys\n")
    md.append(
        table(
            [
                "poll",
                "manifest answers from poll",
                "= VHS signing_key",
                "differs",
                "node has no manifest",
                "= stream key",
                "differs from stream",
                "not in stream",
            ],
            [
                (
                    s["poll"],
                    s["mf_n"],
                    s["agree_mf"],
                    len(s["differ_mf"]),
                    s["unknown_mf"],
                    s["agree_stream"],
                    len(s["differ_stream"]),
                    s["not_in_stream"],
                )
                for s in ctx["signing"]
            ],
        )
    )
    md.append(
        "\n`not in stream`: no validation from that master key reached our node during the record "
        "(validators VHS lists as not validating).\n"
    )
    md.append("## Current ledger\n")
    tally, lags = ctx["current"]
    md.append(
        "Each row's VHS `current_index` + `ledger_hash` (the validator's last validation VHS saw) checked "
        "against our record of that validator's validations and our validated ledger at that index.\n"
    )
    md.append(table(["result", "rows"], sorted(tally.items())))
    if lags:
        md.append(
            f"\nFor consistent rows, poll time minus our receipt of that validation: p50 "
            f"{L.nearest_rank(lags, 50):.1f} s, p99 {L.nearest_rank(lags, 99):.1f} s, max {max(lags):.1f} s "
            f"(median {statistics.median(lags):.1f} s).\n"
        )
    md.append("## Five hand derivations\n")
    md.append(
        "Rows chosen by SHA-256 of the record (deterministic). Each lists the calculation-time range, the "
        "chosen time c, the bucket (first-seen in (c - 3610 s, c - 10 s]) as ledger indices, and the missed "
        "indices, so the row can be recounted from `record.ndjson.gz` alone; `rederive.log` recounts them "
        "with an independent brute-force script.\n"
    )
    for d in ctx["deriv"]:
        miss = ", ".join(str(x) for x in d["miss"][:20]) + (" ..." if len(d["miss"]) > 20 else "")
        md.append(
            f"- poll {d['poll']}, `{d['key']}` (signing key `{d['sk']}`): range {iso(d['range'][0])} .. "
            f"{iso(d['range'][1])}, c = {d['c']:.3f} ({iso(d['c'])}); bucket ledgers {d['first_li']}..."
            f"{d['last_li']}, total {d['total']}, missed {d['missed']} [{miss}]; tolerance range "
            f"{d['lo']}..{d['hi']}; VHS total {d['vhs_total']} missed {d['vhs_missed']} -> **{d['cls']}**"
        )
    md.append("")
    md.append("## Limits\n")
    md.append(
        "- One observer: our node's view of validations (peers, propagation) is not VHS's; validations that "
        "never reached our node count as missed in our recomputation.\n"
        "- VHS internals are modelled from the public source (postfiatorg/validator-history-service); the "
        "deployed version is not published by the endpoint, so a deployed change would show as mismatches.\n"
        "- Calculation times are not published; they are bracketed by the 10-minute polls and the bucket "
        "size, so a row can be `within-tolerance` without being an exact `match`.\n"
        "- Ledger hashes in the validation record are stored as their first 16 hex characters (64 bits).\n"
        "- Validators that rotate signing keys inside a bucket are scored by VHS under the key it maps; we "
        "use the VHS `signing_key` of the row.\n"
        "- The UNL check compares against the VL mirror (postfiat.org/testnet_vl.json), fetched three "
        "times.\n"
    )
    return "\n".join(md) + "\n"


def chart(ctx, path):
    """Stacked bars: classification counts per poll (one bar per scheduled poll)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    polls = [p[0] for p in ctx["polls"]]
    per = {n: {k: 0 for k in CLASSES} for n in polls}
    for r in ctx["res"]["rows"]:
        per[r["poll"]][r["cls"]] += 1
    fig, ax = plt.subplots(figsize=(10, 3.6), dpi=120)
    fig.patch.set_facecolor("#fcfcfb")
    ax.set_facecolor("#fcfcfb")
    bottom = [0] * len(polls)
    for k in CLASSES:
        vals = [per[n][k] for n in polls]
        ax.bar(
            polls,
            vals,
            bottom=bottom,
            color=COLORS[k],
            width=0.8,
            edgecolor="#fcfcfb",
            linewidth=1,
            label=f"{k} ({sum(vals)})",
        )
        bottom = [b + v for b, v in zip(bottom, vals, strict=False)]
    from matplotlib.ticker import MaxNLocator

    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_xlabel("VHS poll (every 10 min)", color="#555")
    ax.set_ylabel("validator rows", color="#555")
    ax.set_title("VHS agreement_1h vs our recomputation, per poll", loc="left", fontsize=11)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#bbb")
    ax.spines["bottom"].set_color("#bbb")
    ax.tick_params(colors="#555", labelsize=8)
    ax.grid(axis="y", color="#e5e5e5", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=4, frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(path, metadata={"Software": None})
    plt.close(fig)
