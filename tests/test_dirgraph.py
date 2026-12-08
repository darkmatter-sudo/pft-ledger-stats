import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "dirgraph"))
import audit_dirgraph as A  # noqa: E402
import controls_dirgraph as C  # noqa: E402
import lib_dirgraph as L  # noqa: E402
import pack_dirgraph as P  # noqa: E402

LIVE = os.path.join(os.path.dirname(__file__), "fixtures", "dirgraph", "8733429")
DEFS = L.ls.Defs()


@pytest.fixture(scope="module")
def live():
    rows, header = A.load(LIVE)
    snap = L.Snapshot(rows, DEFS)
    return rows, header, snap


# ---------------------------------------------------------------- live-snapshot vectors
# object indexes below were assigned by the node (ledger 8733429); the keylet code must reproduce them


def test_live_integrity(live):
    rows, header, _ = live
    checks = A.integrity(LIVE, rows, header)
    assert [(n, ok) for n, ok, _ in checks] == [
        ("pin", True),
        ("paged_eq_unique", True),
        ("state_sha256", True),
        ("account_hash_recomputed", True),
        ("public_header", True),
    ]
    assert L.account_hash(rows) == "944C2CD8D2D264BFCDD15850839E54AA468F64BF81E961794D2B7D39ECC839A8"


def test_live_account_keylet(live):
    acct = bytes.fromhex("4AA67031C6B3433C74333108FDDBD62972EF2E83")
    k = L.k_account(acct)
    assert L.h(k) == "00B9448B7A25BE9161962B661A04CA83890D7DF3F7AC68F6D416D854469C1D09"
    assert live[2].objs[k]["OwnerCount"] == 16


def test_live_owner_dir_and_page_keylets(live):
    owner = bytes.fromhex("13FC9C69EC6FDD693BB38B3CA7F66B655AC34321")
    root = L.k_owner_dir(owner)
    assert L.h(root) == "6F3F35D019A057123B8950026ED2D30D936618967BDEE1E911AF52C7AD228DC5"
    p1 = L.k_page(root, 1)
    assert L.h(p1) == "14ACC1BE185121BA31BE42100B48B5E02A09C95A2BD214044F2240DFF653ED0C"
    objs = live[2].objs
    assert objs[root]["IndexNext"] == 1 and objs[root]["IndexPrevious"] == 1
    assert objs[p1]["RootIndex"] == root and L.k_page(root, 0) == root


def test_live_book_keylet(live):
    root = bytes.fromhex("A95FCD272FE7871168B72272414F316649650B386901AE6557071AFD498D0000")
    d = live[2].objs[root]
    assert d["ExchangeRate"] == 6271010681299730432
    assert L.classify_dir(root, d, None) == ("book", True)
    assert (
        L.book_base(
            d["TakerPaysCurrency"], d["TakerGetsCurrency"], d["TakerPaysIssuer"], d["TakerGetsIssuer"]
        )
        == root[:24]
    )
    # swapping the pays/gets sides gives a different book
    assert (
        L.book_base(
            d["TakerGetsCurrency"], d["TakerPaysCurrency"], d["TakerGetsIssuer"], d["TakerPaysIssuer"]
        )
        != root[:24]
    )


def test_live_nft_buys_keylet(live):
    nft = bytes.fromhex("00090000344349AE7EBB939727FF087D4053F3517D18F63C9E6E73E50000004A")
    assert L.h(L.k_nft_dir(nft, False)) == "6D3683D67C3D950DAC6170AD5272DC152BF57639C1D4E2BC14C0AD6A4DAEC81F"
    assert L.k_nft_dir(nft, True) != L.k_nft_dir(nft, False)


def test_live_audit_clean_and_counts(live):
    v, st, _ = L.audit(live[2], L.fees_of(live[2]))
    assert v == []
    assert st["directories"] == 51 and st["directory_pages"] == 52 and st["entries"] == 104
    assert st["by_kind"] == {"book": 3, "nft_buys": 2, "nft_sells": 40, "owner": 6}
    assert st["owner_count_total"] == st["owner_count_computed"] == 343


def test_decode_roundtrip_every_live_object(live):
    rows = live[0]
    x = C.Objs(rows, DEFS)
    assert x.rows() == rows


# ---------------------------------------------------------------- negative controls on the live snapshot


@pytest.mark.parametrize("name", [c[0] for c in C.CONTROLS])
def test_control(live, name):
    rows, header, _ = live
    r = C.run_one(rows, header["account_hash"], name, DEFS)
    assert r["got"] == r["expected"], r["rows"]
    assert r["detected"]


def test_at_least_eight_mutation_controls():
    assert sum(1 for c in C.CONTROLS if c[2] is not None) >= 8
    assert len({c[0] for c in C.CONTROLS}) == len(C.CONTROLS)
    assert {r for c in C.CONTROLS for r in c[1]} <= set(L.REASONS)


# ---------------------------------------------------------------- fixture graphs built from scratch

A1, A2 = bytes([1]) * 20, bytes([2]) * 20


def obj(typ, **fields):
    f = {DEFS.fid("LedgerEntryType"): DEFS.entry_types[typ].to_bytes(2, "big"), DEFS.fid("Flags"): bytes(4)}
    for name, (kind, val) in fields.items():
        fid = DEFS.fid(name)
        if kind == "u32":
            f[fid] = val.to_bytes(4, "big")
        elif kind == "u64":
            f[fid] = val.to_bytes(8, "big")
        elif kind == "acct":
            f[fid] = C.vl(20) + val
        elif kind == "h":
            f[fid] = val
        elif kind == "vec":
            body = b"".join(val)
            f[fid] = C.vl(len(body)) + body
    return L.ls.serialize(f)


def native(drops):
    return (drops | (1 << 62)).to_bytes(8, "big")


def graph(n_offers=3, owner_count=None, page_size=2):
    """Account A1 owning n_offers offers in a book, its owner dir paged page_size per page."""
    rows = {}
    rows[L.k_account(A2)] = obj(
        "AccountRoot",
        Account=("acct", A2),
        OwnerCount=("u32", 0),
        Balance=("h", native(50_000_000)),
        Sequence=("u32", 1),
    )
    pays, gets = bytes(20), bytes(19) + b"\x01"
    base = L.book_base(pays, gets, bytes(20), A2)
    book = base + (7).to_bytes(8, "big")
    offers = [L.sha512half(b"offer", bytes([i])) for i in range(n_offers)]
    oroot = L.k_owner_dir(A1)
    pages = [offers[i : i + page_size] for i in range(0, n_offers, page_size)] or [[]]
    last = len(pages) - 1
    for n, ents in enumerate(pages):
        f = {"RootIndex": ("h", oroot), "Indexes": ("vec", ents)}
        if n == 0:
            f["Owner"] = ("acct", A1)
            if last:
                f.update(IndexNext=("u64", 1), IndexPrevious=("u64", last))
        else:
            if n < last:
                f["IndexNext"] = ("u64", n + 1)
            if n > 1:
                f["IndexPrevious"] = ("u64", n - 1)
        rows[L.k_page(oroot, n)] = obj("DirectoryNode", **f)
    rows[book] = obj(
        "DirectoryNode",
        RootIndex=("h", book),
        Indexes=("vec", offers),
        ExchangeRate=("u64", 7),
        TakerPaysCurrency=("h", pays),
        TakerPaysIssuer=("h", bytes(20)),
        TakerGetsCurrency=("h", gets),
        TakerGetsIssuer=("h", A2),
    )
    for i, k in enumerate(offers):
        rows[k] = obj(
            "Offer",
            Account=("acct", A1),
            OwnerNode=("u64", i // page_size),
            BookNode=("u64", 0),
            BookDirectory=("h", book),
            Sequence=("u32", i + 1),
        )
    oc = n_offers if owner_count is None else owner_count
    rows[L.k_account(A1)] = obj(
        "AccountRoot",
        Account=("acct", A1),
        OwnerCount=("u32", oc),
        Balance=("h", native(5_000_000)),
        Sequence=("u32", 9),
    )
    return [{"index": L.h(k), "data": L.h(v)} for k, v in sorted(rows.items())]


def reasons(rows):
    v, st, _ = L.audit(L.Snapshot(rows, DEFS), (10_000_000, 2_000_000))
    return {r["reason"] for r in v}, st


def test_fixture_three_page_ring_clean():
    got, st = reasons(graph(n_offers=5, page_size=2))
    assert got == set()
    assert st["pages_per_dir"] == {1: 1, 3: 1} and st["entries"] == 10
    assert st["owner_count_total"] == st["owner_count_computed"] == 5
    assert st["below_reserve"] == 1  # A1: 5 PFT < 10 + 5 x 2


def test_fixture_owner_count_and_missing_owner():
    assert reasons(graph(owner_count=2))[0] == {"owner_count_mismatch"}
    rows = [r for r in graph() if r["index"] != L.h(L.k_account(A1))]
    assert reasons(rows)[0] == {"owner_missing"}


def test_fixture_empty_dir_has_no_entries():
    got, st = reasons(graph(n_offers=0))
    assert got == set() and st["by_kind"] == {"book": 1, "owner": 1} and st["entries"] == 0


def test_fixture_middle_page_removed():
    rows = graph(n_offers=5, page_size=2)
    mid = L.h(L.k_page(L.k_owner_dir(A1), 1))
    got, _ = reasons([r for r in rows if r["index"] != mid])
    assert got == {"page_missing", "not_listed", "root_prev_mismatch", "orphan_page"}


def test_fixture_trust_line_reserve_flags():
    low, high = sorted([A1, A2])
    cur = bytes(12) + b"USD" + bytes(5)
    tl = L.sha512half(b"tl")

    def amt(iss):
        return bytes([0x80]) + bytes(7) + cur + iss

    for flags, want_low, want_high in (
        (0, 0, 0),
        (L.LSF_LOW_RESERVE, 1, 0),
        (L.LSF_LOW_RESERVE | L.LSF_HIGH_RESERVE, 1, 1),
    ):
        o = {
            "type": "RippleState",
            "Flags": flags,
            "LowLimit": {"issuer": low, "currency": cur},
            "HighLimit": {"issuer": high, "currency": cur},
        }
        got = dict(L.reserve_units(tl, o))
        assert got.get(low, 0) == want_low and got.get(high, 0) == want_high
    assert L._value(6, amt(low)) == {"currency": cur, "issuer": low}


def test_unknown_owned_type_is_unreconciled_not_mismatch():
    o = {"type": "Oracle", "Owner": A1, "OwnerNode": 0}
    assert L.reserve_units(b"x" * 32, o) is None


def test_vl_lengths():
    for n in (0, 20, 192, 193, 1024, 12480):
        b = C.vl(n)
        assert L.ls.read_vl(b + bytes(n), 0) == (n, len(b))


def test_pack_is_reproducible(tmp_path):
    raw = tmp_path / "raw"
    (raw / "pages").mkdir(parents=True)
    rows = graph()
    text = "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)
    (raw / "state.jsonl").write_text(text)
    for n in ("header.json", "public-header.json", "MANIFEST.json"):
        (raw / n).write_text("{}\n")
    (raw / "pages" / "full-0000.json").write_text(
        json.dumps({"ledger_hash": "AB", "state": rows, "marker": None})
    )
    P.main([str(raw), str(tmp_path / "o1")])
    P.main([str(raw), str(tmp_path / "o2")])
    assert (tmp_path / "o1" / "SHA256SUMS").read_text() == (tmp_path / "o2" / "SHA256SUMS").read_text()
    with gzip.open(tmp_path / "o1" / "state.jsonl.gz", "rt") as fh:
        assert fh.read() == text
    assert json.loads((tmp_path / "o1" / "pages.json").read_text())["pages"][0]["objects"] == len(rows)
