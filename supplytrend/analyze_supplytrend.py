#!/usr/bin/env python3
"""Native-PFT distribution trend over the VERIFIED snapshots (stdlib; the chart needs matplotlib).

Inputs: inventory.json + verify.json (only status VERIFIED enters the trend; every EXCLUDED snapshot
is listed in the report with its failing check). For each verified snapshot (ascending ledger index):

  total_coins      header value (equal to the reconciled sum, checked by verify)
  accounts         AccountRoot objects; account_held = sum of their balances
  escrow_held / paychan_held   drops held by native Escrow / PayChannel (Amount - Balance) objects
  reserve_locked   sum over accounts of min(Balance, ReserveBase + ReserveIncrement * OwnerCount),
                   reserve values from the snapshot's own FeeSettings object
  circulating      account_held - reserve_locked (spendable balances)
  gini, hhi        over account balances (HHI on shares in percent, 0..10000)
  topN_share       share of account_held of the N largest accounts (N = 1, 10, 100)
  band_LO_HI_*     accounts and drops with LO <= balance < HI whole PFT
  delta_*          change from the previous verified snapshot: burned drops, accounts created/deleted
                   (by address) and their balances, changed accounts, sum |balance change| of accounts
                   present in both, gini and top-10 share change

Writes OUT/trend.csv, OUT/metrics.json, OUT/REPORT.md and (with --chart) OUT/trend.png. Every output
is a pure function of the inputs (no clock, no network), so a rebuild must be byte-identical.

Usage: ./analyze_supplytrend.py --repo DIR --inventory inventory.json --verify verify.json --out DIR [--chart]
"""

import argparse
import csv
import io
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lib_supplytrend as S  # noqa: E402

DELTA_KEYS = (
    "burned",
    "accounts_created",
    "accounts_deleted",
    "created_balance",
    "deleted_balance",
    "changed_accounts",
    "abs_balance_change",
    "gini_change",
    "top10_share_change",
)


def pft(drops):
    """Exact decimal PFT string of an int drop amount."""
    sign = "-" if drops < 0 else ""
    q, r = divmod(abs(drops), S.DROPS)
    return f"{sign}{q:,}.{r:06d}"


def build(repo, inv, ver):
    status = {v["ledger_index"]: v for v in ver["snapshots"]}
    entries = sorted(inv["snapshots"], key=lambda e: e["ledger_index"])
    rows, prev, prev_h = [], None, None
    dec = S.BinaryDecoder()
    for e in entries:
        if status[e["ledger_index"]]["status"] != "VERIFIED":
            continue
        h, _items, _hdr = S.load_holdings(repo, e, dec)
        m = S.metrics(h, e["total_coins"])
        row = {
            "ledger_index": e["ledger_index"],
            "close_time_iso": e["close_time_iso"],
            "ledger_hash": e["ledger_hash"],
            "format": e["format"],
            "source": e["path"],
            **m,
        }
        d = S.delta(prev, m, prev_h, h) if prev is not None else {k: None for k in DELTA_KEYS}
        row.update({f"delta_{k}": v for k, v in d.items()})
        rows.append(row)
        prev, prev_h = m, h
    excluded = [v for v in ver["snapshots"] if v["status"] != "VERIFIED"]
    return rows, excluded


def to_csv(rows):
    buf = io.StringIO()
    wr = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    wr.writeheader()
    for r in rows:
        wr.writerow({k: ("" if v is None else v) for k, v in r.items()})
    return buf.getvalue()


def report(rows, excluded, ver, inv):
    first, last = rows[0], rows[-1]
    L = []
    L.append("# supplytrend: native-PFT distribution over verified full-state snapshots\n")
    L.append(
        f"Inventory pin `{inv['pin']}`: {inv['found']} snapshots found, {len(inv['duplicates'])} duplicates, "
        f"{len(inv['conflicts'])} conflicts, {len(inv['skipped'])} skipped by rule. "
        f"{len(rows)} verified and used, {len(excluded)} excluded (listed below).\n"
    )
    L.append(
        f"Span: ledger {first['ledger_index']} ({first['close_time_iso']}) to {last['ledger_index']} "
        f"({last['close_time_iso']}).\n"
    )
    L.append("## Per-snapshot verification\n")
    L.append("| ledger | format | rows | supply diff (drops) | header records agree/disagree | SHAMap root | status |")
    L.append("|---|---|---|---|---|---|---|")
    for v in sorted(ver["snapshots"], key=lambda x: x["ledger_index"]):
        c = {x["check"]: x for x in v["checks"]}
        sd = c["supply"]["detail"].rsplit("diff=", 1)[1] if "supply" in c else "-"
        kv = dict(x.split("=", 1) for x in c["header"]["detail"].split() if "=" in x)
        hd = f"{kv['agree']}/{kv['disagree']}"
        root = ("ok" if c["shamap_root"]["ok"] else "FAIL") if "shamap_root" in c else "n/a (json)"
        rowsd = c["decode"]["detail"].split()[0].split("=")[1]
        st = v["status"] if not v["reason"] else f"{v['status']} ({v['reason']})"
        L.append(f"| {v['ledger_index']} | {v['format']} | {rowsd} | {sd} | {hd} | {root} | {st} |")
    L.append("")
    if excluded:
        L.append("## Excluded snapshots\n")
        for v in excluded:
            det = "; ".join(f"{x['check']}: {x['detail']}" for x in v["checks"] if not x["ok"])
            L.append(f"- {v['ledger_index']} `{v['path']}`: {v['reason']} ({det})")
        L.append("")
    L.append("## Supply and distribution\n")
    L.append(
        "| ledger | close (UTC) | total_coins (PFT) | accounts | reserve locked (PFT) | circulating (PFT) "
        "| escrow/paychan (drops) | gini | HHI | top1 | top10 | top100 |"
    )
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        L.append(
            f"| {r['ledger_index']} | {r['close_time_iso']} | {pft(r['total_coins'])} | {r['accounts']} | "
            f"{pft(r['reserve_locked'])} | {pft(r['circulating'])} | {r['escrow_held']}/{r['paychan_held']} | "
            f"{r['gini']:.6f} | {r['hhi']:.3f} | {r['top1_share']:.6f} | {r['top10_share']:.6f} | "
            f"{r['top100_share']:.6f} |"
        )
    L.append("")
    L.append("## Consecutive-snapshot deltas\n")
    L.append(
        "| from -> to | burned (drops) | created | deleted | changed | sum abs balance change (PFT) "
        "| gini change | top10 change |"
    )
    L.append("|---|---|---|---|---|---|---|---|")
    for a, b in zip(rows, rows[1:], strict=False):
        L.append(
            f"| {a['ledger_index']} -> {b['ledger_index']} | {b['delta_burned']} | {b['delta_accounts_created']} | "
            f"{b['delta_accounts_deleted']} | {b['delta_changed_accounts']} | {pft(b['delta_abs_balance_change'])} | "
            f"{b['delta_gini_change']:+.6f} | {b['delta_top10_share_change']:+.6f} |"
        )
    L.append("")
    L.append("## Balance bands (accounts, last verified snapshot)\n")
    L.append("| band (whole PFT) | accounts | PFT held |")
    L.append("|---|---|---|")
    for lo, hi in S.BANDS:
        n = f"band_{lo}_{hi if hi is not None else 'inf'}"
        L.append(f"| {lo:,} - {f'{hi:,}' if hi else 'inf'} | {last[n + '_accounts']} | {pft(last[n + '_drops'])} |")
    L.append("")
    L.append("![trend](trend.png)\n")
    return "\n".join(L)


def chart(path, rows):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    xs = [datetime.strptime(r["close_time_iso"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) for r in rows]
    fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(10, 9), sharex=True)
    a1.plot(xs, [r["accounts"] for r in rows], "o-", markersize=4)
    a1.set_ylabel("accounts")
    a1.set_title("Post Fiat testnet native-PFT distribution (verified full-state snapshots)")
    a2.plot(xs, [r["top10_share"] for r in rows], "o-", markersize=4, label="top-10 share")
    a2.plot(xs, [r["gini"] for r in rows], "s-", markersize=3, label="Gini")
    a2.set_ylabel("share / coefficient")
    a2.legend(loc="lower left")
    a3.plot(xs, [r["reserve_locked"] / S.DROPS for r in rows], "o-", markersize=4)
    a3.set_ylabel("reserve-locked PFT")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=110, metadata={"Software": None})
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=os.path.join(HERE, ".."))
    ap.add_argument("--inventory", required=True)
    ap.add_argument("--verify", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--chart", action="store_true")
    a = ap.parse_args(argv)
    with open(a.inventory, encoding="utf-8") as fh:
        inv = json.load(fh)
    with open(a.verify, encoding="utf-8") as fh:
        ver = json.load(fh)
    if ver["pin"] != inv["pin"]:
        raise SystemExit("inventory and verify were made at different pins")
    rows, excluded = build(a.repo, inv, ver)
    if not rows:
        raise SystemExit("no verified snapshot")
    os.makedirs(a.out, exist_ok=True)
    texts = {
        "trend.csv": to_csv(rows),
        "metrics.json": json.dumps({"pin": inv["pin"], "rows": rows, "excluded": excluded}, sort_keys=True, indent=1)
        + "\n",
        "REPORT.md": report(rows, excluded, ver, inv) + "\n",
    }
    for n, t in texts.items():
        with open(os.path.join(a.out, n), "w", encoding="utf-8") as fh:
            fh.write(t)
    if a.chart:
        chart(os.path.join(a.out, "trend.png"), rows)
    for r in rows:
        print(
            f"ROW idx={r['ledger_index']} total_coins={r['total_coins']} accounts={r['accounts']} "
            f"reserve_locked={r['reserve_locked']} circulating={r['circulating']} gini={r['gini']} "
            f"top10={r['top10_share']} burned={r['delta_burned']}"
        )
    for v in excluded:
        print(f"EXCLUDED idx={v['ledger_index']} {v['reason']}")
    print(f"RESULT verified_rows={len(rows)} excluded={len(excluded)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
