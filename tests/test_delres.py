"""Tests for delres/ (AccountDelete eligibility + reserve census). Offline; hand-built ledger objects."""

import glob
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "delres"))
import controls_delres as CT  # noqa: E402
import lib_delres as L  # noqa: E402

ld = L.ld
BASE, INC = 10_000_000, 2_000_000
VIEW = 1_000_000
RULES = {"DeletableAccounts": True, "NonFungibleTokensV1": True, "fixNFTokenRemint": True, "LendingProtocol": False}


def acct(**kw):
    o = {"type": "AccountRoot", "Flags": 0, "Sequence": 10, "Balance": 50_000_000, "OwnerCount": 0}
    o.update(kw)
    return o


def cls(o, types=(), nft_pages=0, signers=False, rules=RULES, view=VIEW):
    return L.classify(o, list(types), nft_pages, signers, rules, (BASE, INC), view)


# ------------------------------------------------------------- classify: one rule at a time


def test_plain_account_eligible():
    assert cls(acct()) == ("ELIGIBLE", [], {"blocking": {}, "deletable_entries": 0})


def test_no_signer_master_disabled():
    assert cls(acct(Flags=L.LSF_DISABLE_MASTER))[0] == "BLOCKED_NO_SIGNER"


def test_master_disabled_with_regular_key_or_signer_list_is_signable():
    assert cls(acct(Flags=L.LSF_DISABLE_MASTER, RegularKey=b"\x01" * 20))[0] == "ELIGIBLE"
    assert cls(acct(Flags=L.LSF_DISABLE_MASTER), ["SignerList"], signers=True)[0] == "ELIGIBLE"


def test_other_flags_do_not_block_signing():
    assert cls(acct(Flags=0x00010000 | 0x00080000))[0] == "ELIGIBLE"


def test_pseudo_account_only_with_lending_protocol():
    assert cls(acct(AMMID=b"\x02" * 32))[0] == "ELIGIBLE"
    assert cls(acct(AMMID=b"\x02" * 32), rules={**RULES, "LendingProtocol": True})[0] == "BLOCKED_NO_SIGNER"


def test_fee_boundary():
    assert cls(acct(Balance=INC - 1))[0] == "BLOCKED_FEE"
    assert cls(acct(Balance=INC))[0] == "ELIGIBLE"


def test_nft_issued_and_gate():
    assert cls(acct(MintedNFTokens=2, BurnedNFTokens=1))[0] == "BLOCKED_NFT_ISSUED"
    assert cls(acct(MintedNFTokens=2, BurnedNFTokens=2))[0] == "ELIGIBLE"
    off = {**RULES, "NonFungibleTokensV1": False}
    assert cls(acct(MintedNFTokens=2, BurnedNFTokens=1), rules=off)[0] == "ELIGIBLE"


def test_nft_owned_and_gate():
    assert cls(acct(), nft_pages=1)[0] == "BLOCKED_NFT_OWNED"
    assert cls(acct(), nft_pages=1, rules={**RULES, "NonFungibleTokensV1": False})[0] == "ELIGIBLE"


def test_too_soon_boundary():
    assert cls(acct(Sequence=VIEW - 254))[0] == "BLOCKED_TOO_SOON"
    assert cls(acct(Sequence=VIEW - 255))[0] == "ELIGIBLE"


def test_too_soon_nft_boundary_and_gate():
    o = acct(FirstNFTokenSequence=VIEW - 257, MintedNFTokens=3, BurnedNFTokens=3)
    assert cls(o)[0] == "BLOCKED_TOO_SOON_NFT"  # VIEW-257 + 3 + 255 = VIEW + 1 > VIEW
    o = acct(FirstNFTokenSequence=VIEW - 258, MintedNFTokens=3, BurnedNFTokens=3)
    assert cls(o)[0] == "ELIGIBLE"  # == VIEW, not greater
    o = acct(FirstNFTokenSequence=VIEW - 257, MintedNFTokens=3, BurnedNFTokens=3)
    assert cls(o, rules={**RULES, "fixNFTokenRemint": False})[0] == "ELIGIBLE"


@pytest.mark.parametrize("t", sorted(L.DELETABLE))
def test_every_deletable_type(t):
    assert cls(acct(), [t])[0] == "ELIGIBLE"


@pytest.mark.parametrize(
    "t", ["RippleState", "Escrow", "PayChannel", "Check", "AMM", "MPToken", "MPTokenIssuance", "Vault", "?missing"]
)
def test_obligation_types(t):
    c, reasons, det = cls(acct(), ["Offer", t])
    assert (c, reasons, det["blocking"]) == ("BLOCKED_OBLIGATION", ["BLOCKED_OBLIGATION"], {t: 1})


def test_deletable_set_matches_source():
    # DeleteAccount.cpp:205-224 at RULES_SHA lists exactly these nine cases
    assert L.DELETABLE == {
        "Offer",
        "SignerList",
        "Ticket",
        "DepositPreauth",
        "NFTokenOffer",
        "DID",
        "Oracle",
        "Credential",
        "Delegate",
    }
    assert (L.SEQ_DELTA, L.MAX_DELETABLE_DIR_ENTRIES, L.LSF_DISABLE_MASTER) == (255, 1000, 0x00100000)


def test_too_big_boundary():
    assert cls(acct(), ["Ticket"] * 1000)[0] == "ELIGIBLE"
    c, reasons, det = cls(acct(), ["Ticket"] * 1001)
    assert (c, reasons, det["deletable_entries"]) == ("BLOCKED_TOO_BIG", ["BLOCKED_TOO_BIG"], 1001)


def test_directory_order_decides_obligation_vs_too_big():
    assert cls(acct(), ["Check"] + ["Ticket"] * 1001)[0] == "BLOCKED_OBLIGATION"
    assert cls(acct(), ["Ticket"] * 1001 + ["Check"])[0] == "BLOCKED_TOO_BIG"
    assert cls(acct(), ["Ticket"] * 1000 + ["Check"] + ["Ticket"])[0] == "BLOCKED_OBLIGATION"


def test_check_order_and_all_reasons():
    o = acct(
        Flags=L.LSF_DISABLE_MASTER,
        Balance=1,
        MintedNFTokens=1,
        Sequence=VIEW,
        FirstNFTokenSequence=VIEW,
    )
    c, reasons, _ = cls(o, ["RippleState"] + ["Ticket"] * 1001, nft_pages=2)
    assert c == "BLOCKED_NO_SIGNER"
    assert reasons == list(L.CLASSES[1:])
    c, reasons, _ = cls(acct(Balance=1, Sequence=VIEW), ["Check"])
    assert (c, reasons) == ("BLOCKED_FEE", ["BLOCKED_FEE", "BLOCKED_TOO_SOON", "BLOCKED_OBLIGATION"])
    c, _, _ = cls(acct(Sequence=VIEW, MintedNFTokens=1), nft_pages=1)
    assert c == "BLOCKED_NFT_ISSUED"
    c, _, _ = cls(acct(Sequence=VIEW), nft_pages=1)
    assert c == "BLOCKED_NFT_OWNED"
    c, _, _ = cls(acct(Sequence=VIEW, FirstNFTokenSequence=VIEW), ["Check"])
    assert c == "BLOCKED_TOO_SOON"
    c, _, _ = cls(acct(FirstNFTokenSequence=VIEW), ["Check"])
    assert c == "BLOCKED_TOO_SOON_NFT"


# ------------------------------------------------------------- helpers


def test_drops():
    assert L.drops((0x4000000000000000 | 123).to_bytes(8, "big")) == 123
    assert L.drops((123).to_bytes(8, "big")) == -123
    assert L.drops(7) == 7
    with pytest.raises(ValueError):
        L.drops((1 << 63).to_bytes(8, "big"))


def test_amendment_id_known_value():
    # DeletableAccounts amendment id (same on every XRPL-derived chain)
    assert L.amendment_id("DeletableAccounts").hex().upper() == (
        "30CD365592B8EE40489BA01AE2F7555CAC9C983145871DC82A42A31CF5BAE7D9"
    )


class Snap:
    def __init__(self, objs):
        self.objs = objs

    def of_type(self, t):
        return {k: o for k, o in self.objs.items() if o["type"] == t}


def a_id(n):
    return bytes([n]) * 20


def k(*parts):
    return ld.sha512half(b"test", *parts)


def world(extra=None, amend=("DeletableAccounts", "NonFungibleTokensV1_1", "fixNFTokenRemint")):
    """3 accounts: A plain, B owns 40 tickets on two pages + 1 trust line side, C has an Escrow."""
    A, B, C = a_id(1), a_id(2), a_id(3)
    objs = {
        k(b"fee"): {"type": "FeeSettings", "ReserveBase": BASE, "ReserveIncrement": INC},
        k(b"am"): {"type": "Amendments", "Amendments": [L.amendment_id(n) for n in amend]},
    }
    for a, bal, oc in ((A, 100 * INC, 0), (B, 100 * INC, 41), (C, 100 * INC, 1)):
        objs[ld.k_account(a)] = acct(Account=a, Balance=bal, OwnerCount=oc)
    tickets = [k(b"t", bytes([i])) for i in range(40)]
    for i, t in enumerate(tickets):
        objs[t] = {"type": "Ticket", "Account": B, "OwnerNode": i // 32}
    rs = k(b"rs")
    objs[rs] = {
        "type": "RippleState",
        "Flags": ld.LSF_LOW_RESERVE,
        "LowLimit": {"issuer": B},
        "HighLimit": {"issuer": A},
        "LowNode": 1,
        "HighNode": 0,
    }
    rb = ld.k_owner_dir(B)
    objs[rb] = {"type": "DirectoryNode", "Owner": B, "RootIndex": rb, "Indexes": tickets[:32], "IndexNext": 1}
    objs[ld.k_page(rb, 1)] = {"type": "DirectoryNode", "Owner": B, "RootIndex": rb, "Indexes": tickets[32:] + [rs]}
    ra = ld.k_owner_dir(A)
    objs[ra] = {"type": "DirectoryNode", "Owner": A, "RootIndex": ra, "Indexes": [rs]}
    esc = k(b"esc")
    objs[esc] = {"type": "Escrow", "Account": C, "Destination": A, "Amount": 5 * INC, "OwnerNode": 0}
    rc = ld.k_owner_dir(C)
    objs[rc] = {"type": "DirectoryNode", "Owner": C, "RootIndex": rc, "Indexes": [esc]}
    objs.update(extra or {})
    tc = 300 * INC + 5 * INC
    return Snap(objs), tc


def test_owner_entries_walks_pages_in_order():
    s, _ = world()
    e = L.owner_entries(s, a_id(2))
    assert len(e) == 41 and e[-1] == k(b"rs") and e[0] == k(b"t", b"\x00")
    assert L.owner_entries(s, a_id(9)) is None


def test_census_world():
    s, tc = world()
    rows, sm = L.census(s, VIEW - 1, tc)
    by = {r["account"]: r for r in rows}
    A, B, C = (ld.h(a_id(n)) for n in (1, 2, 3))
    # A: the trust line's high side is in A's directory without a reserve: still an obligation
    assert by[A]["class"] == "BLOCKED_OBLIGATION" and by[A]["blocking"] == "RippleState=1"
    assert by[B]["class"] == "BLOCKED_OBLIGATION" and by[B]["deletable_entries"] == 40
    assert by[C]["class"] == "BLOCKED_OBLIGATION" and by[C]["blocking"] == "Escrow=1"
    assert sm["ok"] == {"total_coins": True, "owner_count": True, "classes": True}
    assert sm["checks"]["total_coins"]["held_outside_accounts"] == {"Escrow.Amount": 5 * INC}
    assert by[B]["reserve"] == BASE + 41 * INC and by[B]["locked"] == BASE + 41 * INC
    assert sm["view_seq"] == VIEW


def test_census_eligible_recoverable_and_locked():
    s, tc = world()
    D = a_id(4)
    s.objs[ld.k_account(D)] = acct(Account=D, Balance=BASE + 7)
    rows, sm = L.census(s, VIEW - 1, tc + BASE + 7)
    r = next(x for x in rows if x["account"] == ld.h(D))
    assert (r["class"], r["recoverable"], r["locked"], r["reserve"]) == ("ELIGIBLE", BASE + 7 - INC, BASE, BASE)
    assert sm["classes"]["ELIGIBLE"] == {
        "accounts": 1,
        "balance": BASE + 7,
        "locked": BASE,
        "recoverable": BASE + 7 - INC,
        "blocking": {},
        "largest": [ld.h(D), BASE + 7],
    }
    assert sm["ok"]["total_coins"]
    # below-reserve account: locked is capped at the balance
    E = a_id(5)
    s.objs[ld.k_account(E)] = acct(Account=E, Balance=BASE - 1)
    rows, sm = L.census(s, VIEW - 1, tc + BASE + 7 + BASE - 1)
    r = next(x for x in rows if x["account"] == ld.h(E))
    assert (r["locked"], r["recoverable"]) == (BASE - 1, BASE - 1 - INC)


def test_census_reconciliation_failures():
    s, tc = world()
    assert not L.census(s, VIEW - 1, tc + 1)[1]["ok"]["total_coins"]
    s.objs[ld.k_account(a_id(1))]["OwnerCount"] = 1
    sm = L.census(s, VIEW - 1, tc)[1]
    assert not sm["ok"]["owner_count"] and sm["checks"]["owner_count"]["mismatched_accounts"] == [ld.h(a_id(1))]


def test_census_paychannel_held():
    s, tc = world({k(b"pc"): {"type": "PayChannel", "Account": a_id(1), "Amount": 9, "Balance": 4, "OwnerNode": 0}})
    sm = L.census(s, VIEW - 1, tc + 5)[1]
    assert sm["checks"]["total_coins"]["held_outside_accounts"]["PayChannel.Amount-Balance"] == 5
    assert sm["ok"]["total_coins"]


def test_census_untyped_object_fails_owner_count():
    s, tc = world({k(b"x"): {"type": "Bogus"}})
    sm = L.census(s, VIEW - 1, tc)[1]
    assert not sm["ok"]["owner_count"] and sm["checks"]["owner_count"]["types_without_rule"] == {"Bogus": 1}


def test_rules_of():
    s, _ = world()
    assert L.rules_of(s) == RULES
    s, _ = world(amend=("DeletableAccounts",))
    assert L.rules_of(s) == {**RULES, "NonFungibleTokensV1": False, "fixNFTokenRemint": False}
    s, _ = world(amend=("NonFungibleTokensV1",))
    assert L.rules_of(s)["NonFungibleTokensV1"] and not L.rules_of(s)["DeletableAccounts"]


def test_nft_pages_of():
    A = a_id(1)
    s, _ = world({A + b"\x00" * 11 + b"\x01": {"type": "NFTokenPage"}, A + b"\xff" * 12: {"type": "NFTokenPage"}})
    assert L.nft_pages_of(s) == {A: 2}


def test_signer_list_found_in_owner_dir():
    s, _ = world()
    sl = k(b"sl")
    s.objs[sl] = {"type": "SignerList", "Owner": a_id(1), "Flags": 0x00010000, "OwnerNode": 0}
    s.objs[ld.k_owner_dir(a_id(1))]["Indexes"].append(sl)
    assert L.has_signer_list(s, a_id(1), L.owner_entries(s, a_id(1)))
    assert not L.has_signer_list(s, a_id(2), L.owner_entries(s, a_id(2)))


# ------------------------------------------------------------- controls on the committed snapshot

SNAPS = sorted(glob.glob(os.path.join(HERE, "..", "delres", "data", "live-*", "snapshot")))


@pytest.mark.skipif(not SNAPS, reason="no committed delres snapshot yet")
def test_controls_on_committed_snapshot():
    res = CT.run(SNAPS[-1])
    assert [r["name"] for r in res if r["verdict"] != "ok"] == []
    assert len(res) == len(CT.controls(0, 0))


def test_census_classifies_for_the_ledger_after_the_pin():
    s, tc = world()
    D = a_id(4)
    s.objs[ld.k_account(D)] = acct(Account=D, Balance=BASE, Sequence=VIEW - 255)
    rows, _ = L.census(s, VIEW - 1, tc + BASE)  # view seq VIEW: VIEW-255 + 255 is not > VIEW
    assert next(r for r in rows if r["account"] == ld.h(D))["class"] == "ELIGIBLE"
    rows, _ = L.census(s, VIEW - 2, tc + BASE)
    assert next(r for r in rows if r["account"] == ld.h(D))["class"] == "BLOCKED_TOO_SOON"


def test_report_pft_is_exact():
    import report_delres as R

    assert R.pft(99999999964572536) == "99,999,999,964.572536"
    assert R.pft(1) == "0.000001" and R.pft(-2_000_001) == "-2.000001"


def test_every_mutant_applies_exactly_once():
    import mutants_delres as M

    root = os.path.join(HERE, "..")
    for name, path, old, _new in M.MUTANTS:
        with open(os.path.join(root, path), encoding="utf-8") as fh:
            assert fh.read().count(old) == 1, name
