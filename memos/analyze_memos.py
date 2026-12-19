#!/usr/bin/env python3
"""Offline memo census analysis (Python 3 stdlib only, no network).

  analyze_memos.py --data memos/data --out memos/report

Reads window.json, ledgers.jsonl and tx.jsonl written by collect_memos.py and first runs every
integrity check (one `CHECK <name> ok|FAIL <detail>` line each):

  coverage     every ledger of the window exactly once, nothing outside it
  chain        parent_hash(L) == ledger_hash(L-1) across the whole window
  anchor       own node and public RPC agreed on ledger_hash(end) at preflight, and it equals the
               collected ledger_hash(end) -> with `chain`, every header is the own node's history
  headers      hash_ok, root_ok and ids_ok true on every ledger row
  reconcile    per ledger: tx rows == tx_count == tree_count (header tx-tree count), and the sha256 of the
               rows' sorted tx hashes == txids_sha256; prints the number of mismatching ledgers
  unique_tx    no tx hash twice
  memo_blob    every well-formed memo transaction has memos_in_blob true (lengths and labels were read from
               the same bytes the ledger commits to)
  no_memodata  no row carries any field beyond the documented memo row keys (MemoData never stored)
  crosscheck   (when crosscheck.jsonl is given) --xn rows, every second-endpoint row equal to the collected
               row (re-compared here, not taken from the file's `equal` flag), and every `collected` copy
               identical to the tx.jsonl row of the same hash

Then writes (deterministic: same input -> byte-identical files): REPORT.md, summary.json, by_type.csv,
labels.csv, bytes.csv, senders.csv, series.csv. Exit 0 = all checks ok, 1 = any FAIL (files still written).
"""

import argparse
import csv
import io
import json
import os
import sys
import time
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from lib_memos import memo_bytes, percentile, txids_digest  # noqa: E402

RIPPLE_EPOCH = 946684800
MEMO_KEYS = {"type_label", "type_len", "format_label", "format_len", "data_len"}
TX_KEYS = {
    "ledger_index",
    "tx_index",
    "hash",
    "type",
    "result",
    "account",
    "fee",
    "memo_count",
    "memos",
    "memo_malformed",
    "blob_len",
    "meta_len",
    "memos_ser_len",
    "memos_in_blob",
}
PCTS = (0, 50, 90, 99, 100)
BUCKET = 1000
TOP = 10


def iso(close_time):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(close_time) + RIPPLE_EPOCH))


def load_jsonl(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def pct(n, d):
    return round(100.0 * n / d, 4) if d else 0.0


def check_crosscheck(xrows, txs, expect):
    """(ok, detail) for the committed cross-check rows against tx.jsonl."""
    by = {t["hash"]: t for t in txs}
    keys = sorted(TX_KEYS)
    diff = [x["hash"] for x in xrows if any(x["collected"].get(k) != x["second"].get(k) for k in keys)]
    stale = [x["hash"] for x in xrows if by.get(x["hash"]) != x["collected"]]
    memo = sum(1 for x in xrows if x["collected"]["memo_count"])
    seeds = sorted({x["seed"] for x in xrows})
    ok = len(xrows) == expect and not diff and not stale
    return ok, (
        f"rows={len(xrows)} expected={expect} memo={memo} no_memo={len(xrows) - memo} seed={seeds} "
        f"second_differs={len(diff)} collected_not_in_tx_jsonl={len(stale)} first={(diff + stale)[:2]}"
    )


def checks(window, ledgers, txs):
    """[(name, ok, detail)] for every integrity check of the module docstring."""
    out = []
    start, end = window["start"], window["end"]
    idx = [lr["ledger_index"] for lr in ledgers]
    counts = Counter(idx)
    want = set(range(start, end + 1))
    missing = sorted(want - set(counts))
    dup = sorted(i for i, c in counts.items() if c > 1)
    extra = sorted(set(counts) - want)
    out.append(
        (
            "coverage",
            not (missing or dup or extra),
            f"ledgers={len(idx)} expected={len(want)} missing={len(missing)} duplicate={len(dup)} "
            f"outside={len(extra)} first_missing={missing[:3]} first_dup={dup[:3]}",
        )
    )
    by = {lr["ledger_index"]: lr for lr in ledgers}
    breaks = [
        i
        for i in range(start + 1, end + 1)
        if i in by and i - 1 in by and by[i]["parent_hash"] != by[i - 1]["ledger_hash"]
    ]
    out.append(("chain", not breaks and not missing, f"links={end - start} breaks={len(breaks)} first={breaks[:3]}"))
    anc = window.get("anchor", {})
    got = by.get(end, {}).get("ledger_hash")
    ok = bool(anc.get("match")) and anc.get("own_hash") == got
    out.append(
        ("anchor", ok, f"ledger={end} own={anc.get('own_hash')} collected={got} preflight_match={anc.get('match')}")
    )
    bad = [lr["ledger_index"] for lr in ledgers if not (lr["hash_ok"] and lr["root_ok"] and lr["ids_ok"])]
    out.append(("headers", not bad, f"ledgers_failing={len(bad)} first={bad[:3]}"))
    rows_by = defaultdict(list)
    for t in txs:
        rows_by[t["ledger_index"]].append(t)
    mism = [
        lr["ledger_index"]
        for lr in ledgers
        if not (
            len(rows_by[lr["ledger_index"]]) == lr["tx_count"] == lr["tree_count"]
            and txids_digest([t["hash"] for t in rows_by[lr["ledger_index"]]]) == lr["txids_sha256"]
        )
    ]
    orphans = sorted(set(rows_by) - set(by))
    out.append(
        (
            "reconcile",
            not mism and not orphans,
            f"ledgers={len(ledgers)} tx_rows={len(txs)} header_tx_total={sum(lr['tree_count'] for lr in ledgers)} "
            f"mismatches={len(mism)} orphan_ledgers={len(orphans)} first={mism[:3]}",
        )
    )
    hc = Counter(t["hash"] for t in txs)
    dups = [h for h, c in hc.items() if c > 1]
    out.append(("unique_tx", not dups, f"duplicates={len(dups)}"))
    wf = [t for t in txs if t["memo_count"] and not t["memo_malformed"]]
    nb = [t["hash"] for t in wf if t.get("memos_in_blob") is not True]
    out.append(("memo_blob", not nb, f"memo_txs_wellformed={len(wf)} not_in_blob={len(nb)} first={nb[:2]}"))
    leak = [t["hash"] for t in txs if set(t) - TX_KEYS or any(set(m) != MEMO_KEYS for m in t["memos"])]
    out.append(("no_memodata", not leak, f"rows_with_extra_fields={len(leak)} first={leak[:2]}"))
    return out


def csv_text(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def analyze(window, ledgers, txs):
    """(summary dict, {csv name: text}) — every number of REPORT.md comes from here."""
    by = {lr["ledger_index"]: lr for lr in ledgers}
    start, end = window["start"], window["end"]
    memo_txs = [t for t in txs if t["memo_count"]]
    memos = [m for t in memo_txs for m in t["memos"]]
    blob_all = sum(t.get("blob_len") or 0 for t in txs)
    meta_all = sum(t.get("meta_len") or 0 for t in txs)
    ser_all = sum(t.get("memos_ser_len") or 0 for t in memo_txs)
    s = {
        "window": {
            "start": start,
            "end": end,
            "ledgers": end - start + 1,
            "pin": window.get("pin"),
            "first_close": iso(by[start]["close_time"]) if start in by else None,
            "last_close": iso(by[end]["close_time"]) if end in by else None,
            "anchor_hash": window.get("anchor", {}).get("own_hash"),
        },
        "txs": len(txs),
        "ledgers_with_txs": sum(1 for lr in ledgers if lr["tx_count"]),
        "memo_txs": len(memo_txs),
        "memo_tx_share_pct": pct(len(memo_txs), len(txs)),
        "memos": len(memos),
        "memo_malformed_txs": sum(1 for t in txs if t["memo_malformed"]),
        "memo_field_bytes": sum(memo_bytes(t) for t in memo_txs),
        "memo_data_bytes": sum(m["data_len"] or 0 for m in memos),
        "memos_ser_bytes": ser_all,
        "tx_blob_bytes": blob_all,
        "tx_meta_bytes": meta_all,
        "memo_share_of_blob_pct": pct(ser_all, blob_all),
        "memo_share_of_blob_meta_pct": pct(ser_all, blob_all + meta_all),
        "memo_tx_blob_share_pct": pct(sum(t.get("blob_len") or 0 for t in memo_txs), blob_all),
        "memo_senders": len({t["account"] for t in memo_txs}),
        "senders": len({t["account"] for t in txs}),
    }
    csvs = {}
    # by transaction type
    types = defaultdict(lambda: [0, 0, 0, 0, 0])
    for t in txs:
        r = types[t["type"]]
        r[0] += 1
        r[4] += t.get("blob_len") or 0
        if t["memo_count"]:
            r[1] += 1
            r[2] += t["memo_count"]
            r[3] += t.get("memos_ser_len") or 0
    trows = sorted(types.items(), key=lambda kv: (-kv[1][0], kv[0]))
    s["by_type"] = [
        {
            "type": k,
            "txs": v[0],
            "memo_txs": v[1],
            "memo_tx_share_pct": pct(v[1], v[0]),
            "memos": v[2],
            "memos_ser_bytes": v[3],
            "blob_bytes": v[4],
        }
        for k, v in trows
    ]
    csvs["by_type.csv"] = csv_text(
        list(s["by_type"][0]) if s["by_type"] else ["type"], [list(r.values()) for r in s["by_type"]]
    )
    # labels (per memo)
    combos = defaultdict(lambda: [0, 0, set()])
    for t in memo_txs:
        for m in t["memos"]:
            c = combos[(m["type_label"], m["format_label"])]
            c[0] += 1
            c[1] += m["data_len"] or 0
            c[2].add(t["account"])
    lrows = sorted(combos.items(), key=lambda kv: (-kv[1][0], kv[0]))
    s["labels"] = [
        {
            "memo_type": k[0],
            "memo_format": k[1],
            "memos": v[0],
            "share_pct": pct(v[0], len(memos)),
            "data_bytes": v[1],
            "senders": len(v[2]),
        }
        for k, v in lrows
    ]
    csvs["labels.csv"] = csv_text(
        ["memo_type", "memo_format", "memos", "share_pct", "data_bytes", "senders"],
        [list(r.values()) for r in s["labels"]],
    )
    # byte distributions
    dists = {
        "memo_data_len_per_memo": [m["data_len"] for m in memos if m["data_len"] is not None],
        "memo_field_bytes_per_memo_tx": [memo_bytes(t) for t in memo_txs],
        "memos_ser_len_per_memo_tx": [t["memos_ser_len"] for t in memo_txs if t.get("memos_ser_len") is not None],
        "blob_len_memo_txs": [t["blob_len"] for t in memo_txs if t.get("blob_len") is not None],
        "blob_len_no_memo_txs": [t["blob_len"] for t in txs if not t["memo_count"] and t.get("blob_len") is not None],
    }
    s["bytes"] = {k: {"n": len(v), **{f"p{p}": percentile(v, p) for p in PCTS}} for k, v in dists.items()}
    csvs["bytes.csv"] = csv_text(
        ["metric", "n"] + [f"p{p}" for p in PCTS],
        [[k, v["n"]] + [v[f"p{p}"] for p in PCTS] for k, v in s["bytes"].items()],
    )
    # top memo senders
    snd = defaultdict(lambda: [0, 0, 0, 0])
    for t in txs:
        r = snd[t["account"]]
        r[0] += 1
        if t["memo_count"]:
            r[1] += 1
            r[2] += sum(m["data_len"] or 0 for m in t["memos"])
            r[3] += t.get("memos_ser_len") or 0
    srows = sorted(((k, v) for k, v in snd.items() if v[1]), key=lambda kv: (-kv[1][1], kv[0]))
    s["top_senders"] = [
        {
            "account_token": k,
            "txs": v[0],
            "memo_txs": v[1],
            "memo_tx_share_pct": pct(v[1], len(memo_txs)),
            "memo_data_bytes": v[2],
            "memos_ser_bytes": v[3],
        }
        for k, v in srows[:TOP]
    ]
    s["top_sender_share_pct"] = s["top_senders"][0]["memo_tx_share_pct"] if s["top_senders"] else 0.0
    csvs["senders.csv"] = csv_text(
        ["rank", "account_token", "txs", "memo_txs", "memo_tx_share_pct", "memo_data_bytes", "memos_ser_bytes"],
        [[i + 1] + list(r.values()) for i, r in enumerate(s["top_senders"])],
    )
    # per-1000-ledger series
    ser = []
    for b0 in range(start, end + 1, BUCKET):
        b1 = min(b0 + BUCKET - 1, end)
        bt = [t for t in txs if b0 <= t["ledger_index"] <= b1]
        mt = [t for t in bt if t["memo_count"]]
        ser.append(
            [
                b0,
                b1,
                iso(by[b0]["close_time"]) if b0 in by else "",
                iso(by[b1]["close_time"]) if b1 in by else "",
                len(bt),
                len(mt),
                pct(len(mt), len(bt)),
                sum(t.get("memos_ser_len") or 0 for t in mt),
                sum(t.get("blob_len") or 0 for t in bt),
            ]
        )
    hdr = [
        "first_ledger",
        "last_ledger",
        "first_close",
        "last_close",
        "txs",
        "memo_txs",
        "memo_tx_share_pct",
        "memos_ser_bytes",
        "blob_bytes",
    ]
    csvs["series.csv"] = csv_text(hdr, ser)
    shares = [r[6] for r in ser if r[4]]
    s["series"] = {
        "buckets": len(ser),
        "memo_tx_share_min_pct": min(shares) if shares else None,
        "memo_tx_share_max_pct": max(shares) if shares else None,
    }
    return s, csvs


def md_table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def report(s, chk):
    w = s["window"]
    b = s["bytes"]
    L = [
        "# memos: transaction Memo usage census, Post Fiat testnet (postfiatd)",
        "",
        f"Window: ledgers **{w['start']}-{w['end']}** ({w['ledgers']} validated ledgers, {w['first_close']} to "
        f"{w['last_close']}), collected from the public RPC, every header chained to ledger {w['end']} = "
        f"`{w['anchor_hash']}` as reported by the own node. Repo pin: `{w['pin']}`. Built by `analyze_memos.py` "
        "from the committed `data/` files only; no MemoData is stored anywhere.",
        "",
        "## Integrity checks",
        "",
        md_table(["check", "result", "detail"], [[n, "ok" if ok else "FAIL", d] for n, ok, d in chk]),
        "",
        "## Headline numbers",
        "",
        f"- transactions: **{s['txs']}** in {s['ledgers_with_txs']} of {w['ledgers']} ledgers; senders: {s['senders']}",
        f"- transactions with at least one memo: **{s['memo_txs']}** ({s['memo_tx_share_pct']}%), "
        f"memos: {s['memos']}, malformed: {s['memo_malformed_txs']}, memo senders: {s['memo_senders']}",
        f"- memo bytes: MemoData {s['memo_data_bytes']} B, MemoType+MemoData+MemoFormat {s['memo_field_bytes']} B, "
        f"serialized Memos fields {s['memos_ser_bytes']} B",
        f"- storage share: serialized Memos = **{s['memo_share_of_blob_pct']}%** of all tx_blob bytes "
        f"({s['memos_ser_bytes']} / {s['tx_blob_bytes']}), {s['memo_share_of_blob_meta_pct']}% of tx_blob+meta "
        f"bytes; memo-bearing transactions are {s['memo_tx_blob_share_pct']}% of tx_blob bytes",
        f"- top memo sender: {s['top_sender_share_pct']}% of memo transactions",
        f"- per-{BUCKET}-ledger memo-transaction share: {s['series']['memo_tx_share_min_pct']}% to "
        f"{s['series']['memo_tx_share_max_pct']}% over {s['series']['buckets']} buckets (`series.csv`)",
        "",
        "## Transaction types (`by_type.csv`)",
        "",
        md_table(
            ["type", "txs", "memo txs", "memo share %", "memos", "Memos bytes", "tx_blob bytes"],
            [list(r.values()) for r in s["by_type"]],
        ),
        "",
        "## MemoType / MemoFormat labels (`labels.csv`)",
        "",
        "A label is the decoded value when it is a short identifier; anything else is a class "
        "(`other:text`, `other:long-text`, `other:binary`, `empty`, `missing`, `malformed`).",
        "",
        md_table(
            ["MemoType", "MemoFormat", "memos", "share %", "MemoData bytes", "senders"],
            [list(r.values()) for r in s["labels"]],
        ),
        "",
        "## Byte percentiles, nearest rank (`bytes.csv`)",
        "",
        md_table(
            ["metric", "n"] + [f"p{p}" for p in PCTS], [[k, v["n"]] + [v[f"p{p}"] for p in PCTS] for k, v in b.items()]
        ),
        "",
        f"## Top {TOP} memo senders (`senders.csv`)",
        "",
        'Account tokens are `sha256("memos-v1|" + address)[:12]`, recomputable for any known address.',
        "",
        md_table(
            ["rank", "account token", "txs", "memo txs", "share of memo txs %", "MemoData bytes", "Memos bytes"],
            [[i + 1] + list(r.values()) for i, r in enumerate(s["top_senders"])],
        ),
        "",
    ]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--xcheck", help="crosscheck.jsonl from crosscheck_memos.py (adds the crosscheck check)")
    p.add_argument("--xn", type=int, default=50, help="expected cross-check rows (default 50)")
    a = p.parse_args(argv)
    with open(os.path.join(a.data, "window.json")) as f:
        window = json.load(f)
    ledgers = load_jsonl(os.path.join(a.data, "ledgers.jsonl"))
    txs = load_jsonl(os.path.join(a.data, "tx.jsonl"))
    chk = checks(window, ledgers, txs)
    if a.xcheck:
        ok, detail = check_crosscheck(load_jsonl(a.xcheck), txs, a.xn)
        chk.append(("crosscheck", ok, detail))
    for n, ok, d in chk:
        print(f"CHECK {n} {'ok' if ok else 'FAIL'} {d}")
    s, csvs = analyze(window, ledgers, txs)
    s["checks"] = {n: ok for n, ok, _ in chk}
    os.makedirs(a.out, exist_ok=True)
    files = dict(csvs)
    files["summary.json"] = json.dumps(s, indent=1, sort_keys=True) + "\n"
    files["REPORT.md"] = report(s, chk)
    for name, text in sorted(files.items()):
        with open(os.path.join(a.out, name), "w") as f:
            f.write(text)
    print(
        f"SUMMARY txs={s['txs']} memo_txs={s['memo_txs']} share={s['memo_tx_share_pct']}% "
        f"memos_ser_bytes={s['memos_ser_bytes']} blob_bytes={s['tx_blob_bytes']} "
        f"storage_share={s['memo_share_of_blob_pct']}%"
    )
    fails = sum(1 for _, ok, _ in chk if not ok)
    print(f"ANALYZE_RESULT fails={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
