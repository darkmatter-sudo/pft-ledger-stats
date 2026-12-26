"""Shared decoding and metrics for supplytrend/ (Python 3 stdlib only).

Two committed full-state snapshot formats are read:

  json    `pft-state-snapshot/1`: line 1 is a header object (ledger_index, ledger_hash, account_hash,
          close_time, total_coins), every further line is one ledger object as JSON.
  binary  `pft-statehash-snapshot/1`: a directory with header.json (pinned header incl. the 118-byte
          binary header `header_hex`), public-header.json and state.jsonl(.gz) rows {index, data}
          where data is the canonical object blob. Fields are decoded with statehash/lib_statehash.py
          and the node's own definitions.json.

Both are reduced to the same `Holdings` record: one (account, balance, owner_count) row per
AccountRoot, the drops held by Escrow objects and by PayChannel objects (Amount - Balance), the
reserve settings of the FeeSettings object and the object count per type. All amounts are exact
Python ints (drops); total_coins exceeds 2**53, so nothing here goes through a float before the
final ratios.
"""

import gzip
import hashlib
import io
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "statehash"))
import lib_statehash as L  # noqa: E402

DROPS = 1_000_000
B58 = "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz"
# balance bands in whole PFT: [lo, hi) ; the last band is open-ended
BANDS = [
    (0, 1),
    (1, 10),
    (10, 100),
    (100, 1_000),
    (1_000, 10_000),
    (10_000, 100_000),
    (100_000, 1_000_000),
    (1_000_000, 10_000_000),
    (10_000_000, None),
]
TOP_N = (1, 10, 100)


class SnapshotError(ValueError):
    pass


def account_address(account_id):
    """Base58Check r-address of a 20-byte AccountID (version byte 0x00)."""
    if len(account_id) != 20:
        raise SnapshotError(f"AccountID of {len(account_id)} bytes")
    body = b"\x00" + account_id
    check = hashlib.sha256(hashlib.sha256(body).digest()).digest()[:4]
    n = int.from_bytes(body + check, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    lead = len(body + check) - len((body + check).lstrip(b"\x00"))
    return B58[0] * lead + out


def native_amount(raw):
    """Drops of an 8-byte native Amount; raises on issued/MPT amounts or negative values."""
    if len(raw) != 8 or raw[0] & 0x80 or raw[0] & 0x20:
        raise SnapshotError("not a native amount")
    v = int.from_bytes(raw, "big")
    if not v & (1 << 62):
        if v & ((1 << 62) - 1):
            raise SnapshotError("negative native amount")
        return 0
    return v & ((1 << 62) - 1)


class Holdings:
    def __init__(self):
        self.accounts = []  # (address, balance_drops, owner_count)
        self.escrow = 0
        self.escrow_objects = 0
        self.paychan = 0
        self.paychan_objects = 0
        self.reserve_base = None
        self.reserve_inc = None
        self.types = {}

    def count(self, etype):
        self.types[etype] = self.types.get(etype, 0) + 1

    @property
    def account_sum(self):
        return sum(b for _, b, _ in self.accounts)

    @property
    def supply_sum(self):
        return self.account_sum + self.escrow + self.paychan


def _int(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise SnapshotError(f"{what} is not an integer string")
    s = str(v)
    if not s.isdigit():
        raise SnapshotError(f"{what}={s!r} is not a non-negative integer")
    return int(s)


def holdings_from_json_rows(rows):
    h = Holdings()
    for r in rows:
        et = r.get("LedgerEntryType")
        if not isinstance(et, str):
            raise SnapshotError("object without LedgerEntryType")
        h.count(et)
        if et == "AccountRoot":
            h.accounts.append((r["Account"], _int(r["Balance"], "Balance"), _int(r.get("OwnerCount", 0), "OwnerCount")))
        elif et == "Escrow":
            if isinstance(r.get("Amount"), str):
                h.escrow += _int(r["Amount"], "Escrow.Amount")
                h.escrow_objects += 1
        elif et == "PayChannel":
            held = _int(r["Amount"], "PayChannel.Amount") - _int(r.get("Balance", "0"), "PayChannel.Balance")
            if held < 0:
                raise SnapshotError("PayChannel Balance above Amount")
            h.paychan += held
            h.paychan_objects += 1
        elif et == "FeeSettings":
            if "ReserveBaseDrops" in r:
                h.reserve_base = _int(r["ReserveBaseDrops"], "ReserveBaseDrops")
                h.reserve_inc = _int(r["ReserveIncrementDrops"], "ReserveIncrementDrops")
            else:
                h.reserve_base = _int(r["ReserveBase"], "ReserveBase")
                h.reserve_inc = _int(r["ReserveIncrement"], "ReserveIncrement")
    return h


class BinaryDecoder:
    def __init__(self, defs=None):
        d = defs or L.Defs()
        self.defs = d
        self.f_type = d.fid("LedgerEntryType")
        self.f_account = d.fid("Account")
        self.f_balance = d.fid("Balance")
        self.f_amount = d.fid("Amount")
        self.f_owner = d.fid("OwnerCount")
        self.f_rb = d.fid("ReserveBase")
        self.f_ri = d.fid("ReserveIncrement")
        self.f_rbd = d.fid("ReserveBaseDrops")
        self.f_rid = d.fid("ReserveIncrementDrops")

    def holdings(self, items):
        """items: iterable of (key_bytes, blob_bytes)."""
        h = Holdings()
        for _key, blob in items:
            try:
                f = L.parse(blob)
            except L.CodecError as e:
                raise SnapshotError(f"undecodable object: {e}") from e
            code = L.u16(f[self.f_type])
            et = self.defs.entry_names.get(code, f"?{code}")
            h.count(et)
            if et == "AccountRoot":
                raw = f[self.f_account]
                n, j = L.read_vl(raw, 0)
                owner = L.u32(f[self.f_owner]) if self.f_owner in f else 0
                h.accounts.append((account_address(raw[j : j + n]), native_amount(f[self.f_balance]), owner))
            elif et == "Escrow":
                raw = f[self.f_amount]
                if len(raw) == 8 and not raw[0] & 0xA0:
                    h.escrow += native_amount(raw)
                    h.escrow_objects += 1
            elif et == "PayChannel":
                held = native_amount(f[self.f_amount]) - native_amount(f[self.f_balance])
                if held < 0:
                    raise SnapshotError("PayChannel Balance above Amount")
                h.paychan += held
                h.paychan_objects += 1
            elif et == "FeeSettings":
                if self.f_rbd in f:
                    h.reserve_base = native_amount(f[self.f_rbd])
                    h.reserve_inc = native_amount(f[self.f_rid])
                else:
                    h.reserve_base = L.u32(f[self.f_rb])
                    h.reserve_inc = L.u32(f[self.f_ri])
        return h


def total_coins_of_header_hex(hx):
    blob = bytes.fromhex(hx)
    if len(blob) != 118:
        raise SnapshotError(f"binary header of {len(blob)} bytes")
    return int.from_bytes(blob[4:12], "big")


def entry_bytes(repo, entry, key="blob", path_key="path"):
    """Stored bytes of an inventory entry: the git blob at the pin, or the committed fresh file on disk."""
    sha = entry.get(key)
    if sha:
        return subprocess.run(["git", "-C", repo, "cat-file", "blob", sha], capture_output=True, check=True).stdout
    with open(os.path.join(repo, entry[path_key]), "rb") as fh:
        return fh.read()


def load_holdings(repo, entry, decoder=None):
    """(Holdings, binary items or None, header dict or None) of one inventory entry."""
    lines = read_lines(entry_bytes(repo, entry))
    if entry["format"] == "json":
        rows = [json.loads(x) for x in lines[1:] if x.strip()]
        return holdings_from_json_rows(rows), None, json.loads(lines[0])
    items = binary_items(lines)
    hdr = json.loads(entry_bytes(repo, entry, "header_blob", "header_path"))
    return (decoder or BinaryDecoder()).holdings(items), items, hdr


def read_lines(data):
    """Text lines of raw file bytes (gunzipped when the gzip magic is present)."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return io.StringIO(data.decode("utf-8")).read().splitlines()


def state_root(items):
    """Rebuilt SHAMap root (hex, upper) of binary state items [(key, blob)]."""
    return L.root_of({k: L.leaf_hash(k, d) for k, d in items}).hex().upper()


def binary_items(lines):
    rows = [json.loads(x) for x in lines if x.strip()]
    items = [(bytes.fromhex(r["index"]), bytes.fromhex(r["data"])) for r in rows]
    keys = [k for k, _ in items]
    if len(set(keys)) != len(keys):
        raise SnapshotError("duplicate object index")
    return items


# ---------------------------------------------------------------- metrics


def gini(sorted_vals):
    """Exact-ratio Gini coefficient of ascending non-negative ints (0 for empty/zero sums)."""
    n, s = len(sorted_vals), sum(sorted_vals)
    if n == 0 or s == 0:
        return 0.0
    weighted = sum((i + 1) * v for i, v in enumerate(sorted_vals))
    return (2 * weighted - (n + 1) * s) / (n * s)


def metrics(h, total_coins):
    bals = sorted(b for _, b, _ in h.accounts)
    held = sum(bals)
    desc = bals[::-1]
    base, inc = h.reserve_base, h.reserve_inc
    if base is None:
        raise SnapshotError("no FeeSettings reserve values")
    locked = sum(min(b, base + inc * oc) for _, b, oc in h.accounts)
    m = {
        "total_coins": total_coins,
        "accounts": len(bals),
        "account_held": held,
        "escrow_held": h.escrow,
        "escrow_objects": h.escrow_objects,
        "paychan_held": h.paychan,
        "paychan_objects": h.paychan_objects,
        "reserve_base": base,
        "reserve_inc": inc,
        "reserve_locked": locked,
        "circulating": held - locked,
        "gini": round(gini(bals), 6),
        "hhi": round(sum((b * 10_000) * b for b in bals) / (held * held), 3) if held else 0.0,
        "median_balance": bals[(len(bals) - 1) // 2] if bals else 0,
    }
    for n in TOP_N:
        m[f"top{n}_share"] = round(sum(desc[:n]) / held, 6) if held else 0.0
    for lo, hi in BANDS:
        name = f"band_{lo}_{hi if hi is not None else 'inf'}"
        sel = [b for b in bals if b >= lo * DROPS and (hi is None or b < hi * DROPS)]
        m[name + "_accounts"] = len(sel)
        m[name + "_drops"] = sum(sel)
    return m


def delta(prev, cur, prev_h, cur_h):
    """Change between two consecutive verified snapshots."""
    pa = {a: b for a, b, _ in prev_h.accounts}
    ca = {a: b for a, b, _ in cur_h.accounts}
    created = sorted(set(ca) - set(pa))
    deleted = sorted(set(pa) - set(ca))
    common = set(pa) & set(ca)
    moved = sum(abs(ca[a] - pa[a]) for a in common)
    return {
        "burned": prev["total_coins"] - cur["total_coins"],
        "accounts_created": len(created),
        "accounts_deleted": len(deleted),
        "created_balance": sum(ca[a] for a in created),
        "deleted_balance": sum(pa[a] for a in deleted),
        "changed_accounts": sum(1 for a in common if ca[a] != pa[a]),
        "abs_balance_change": moved,
        "gini_change": round(cur["gini"] - prev["gini"], 6),
        "top10_share_change": round(cur["top10_share"] - prev["top10_share"], 6),
    }
