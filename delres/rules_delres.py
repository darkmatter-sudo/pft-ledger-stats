#!/usr/bin/env python3
"""Prove every rule delres models against the pinned postfiatd source (read-only, stdlib only).

Fetches each cited file anonymously from raw.githubusercontent.com at lib_delres.RULES_SHA and checks
that the cited line range contains the quoted text (whitespace-normalised). Prints the file sha256,
one RULE line per citation with the matched line numbers, and exits 0 iff every citation matches.
--src DIR reads a local checkout instead (must be at RULES_SHA; checked with `git rev-parse`).

Usage: ./rules_delres.py [--src DIR] [--json F]
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_delres as L  # noqa: E402

RAW = "https://raw.githubusercontent.com/postfiatorg/postfiatd/{sha}/{path}"
DA = "src/xrpld/app/tx/detail/DeleteAccount.cpp"
TR = "src/xrpld/app/tx/detail/Transactor.cpp"
AS = "src/xrpld/app/tx/detail/applySteps.cpp"
RU = "src/libxrpl/protocol/Rules.cpp"
PR = "include/xrpl/protocol/Protocol.h"
LF = "include/xrpl/protocol/LedgerFormats.h"
BI = "src/libxrpl/protocol/BuildInfo.cpp"

# (id, file, first line, last line, text that must appear in that range, what delres does with it)
CITES = [
    ("version", BI, 39, 39, 'versionString = "1.0.9"', "source = the 1.0.9 build the nodes run"),
    ("order_sign", AS, 205, 205, "T::checkSign(ctx)", "BLOCKED_NO_SIGNER checked first"),
    ("order_fee", AS, 212, 213, "T::checkFee( ctx, calculateBaseFee(ctx.view, ctx.tx))", "then BLOCKED_FEE"),
    ("order_preclaim", AS, 221, 221, "return T::preclaim(ctx);", "then DeleteAccount::preclaim"),
    ("pseudo", TR, 718, 723, "isPseudoAccount(sle)) // Pseudo-accounts can't sign", "pseudo-account -> NO_SIGNER"),
    (
        "master_disabled",
        TR,
        857,
        859,
        "if (isMasterDisabled && idAccount == idSigner) { return tefMASTER_DISABLED;",
        "NO_SIGNER",
    ),
    (
        "regular_key",
        TR,
        845,
        847,
        "if ((*sleAccount)[~sfRegularKey] == idSigner) { return tesSUCCESS;",
        "RegularKey signs",
    ),
    (
        "multisign",
        TR,
        902,
        910,
        "view.read(keylet::signers(id)); // If the signer list doesn't exist",
        "SignerList signs",
    ),
    (
        "fee_is_increment",
        DA,
        70,
        72,
        "// The fee required for AccountDelete is one owner reserve. return calculateOwnerReserveFee(view, tx);",
        "fee",
    ),
    ("increment", TR, 366, 366, "return view.fees().increment;", "fee = ReserveIncrement"),
    ("fee_balance", TR, 426, 426, "if (balance < feePaid)", "BLOCKED_FEE: Balance < increment"),
    (
        "deletable",
        DA,
        205,
        224,
        "case ltOFFER: return offerDelete; case ltSIGNER_LIST: return removeSignersFromLedger; case ltTICKET: return removeTicketFromLedger; case ltDEPOSIT_PREAUTH: return removeDepositPreauthFromLedger; case ltNFTOKEN_OFFER: return removeNFTokenOfferFromLedger; case ltDID: return removeDIDFromLedger; case ltORACLE: return removeOracleFromLedger; case ltCREDENTIAL: return removeCredentialFromLedger; case ltDELEGATE: return removeDelegateFromLedger; default: return nullptr;",
        "DELETABLE (9 types)",
    ),
    ("nft_gate", DA, 268, 268, "if (ctx.view.rules().enabled(featureNonFungibleTokensV1))", "NFT checks gated"),
    (
        "nft_v1_1",
        RU,
        150,
        154,
        "if (feature == featureNonFungibleTokensV1 || feature == fixNFTokenNegOffer || feature == fixNFTokenDirV1) { if (impl_->enabled(featureNonFungibleTokensV1_1)) return true;",
        "V1_1 implies V1",
    ),
    (
        "nft_issued",
        DA,
        272,
        274,
        "if ((*sleAccount)[~sfMintedNFTokens] != (*sleAccount)[~sfBurnedNFTokens]) return tecHAS_OBLIGATIONS;",
        "BLOCKED_NFT_ISSUED",
    ),
    (
        "nft_owned",
        DA,
        277,
        284,
        "Keylet const first = keylet::nftpage_min(account); Keylet const last = keylet::nftpage_max(account);",
        "BLOCKED_NFT_OWNED",
    ),
    (
        "too_soon",
        DA,
        293,
        295,
        "constexpr std::uint32_t seqDelta{255}; if ((*sleAccount)[sfSequence] + seqDelta > ctx.view.seq()) return tecTOO_SOON;",
        "BLOCKED_TOO_SOON",
    ),
    (
        "too_soon_nft",
        DA,
        308,
        312,
        "if (ctx.view.rules().enabled(fixNFTokenRemint) && ((*sleAccount)[~sfFirstNFTokenSequence].value_or(0) + (*sleAccount)[~sfMintedNFTokens].value_or(0) + seqDelta > ctx.view.seq())) return tecTOO_SOON;",
        "BLOCKED_TOO_SOON_NFT",
    ),
    (
        "obligation",
        DA,
        351,
        352,
        "if (!nonObligationDeleter(nodeType)) return tecHAS_OBLIGATIONS;",
        "BLOCKED_OBLIGATION",
    ),
    (
        "too_big",
        DA,
        356,
        357,
        "if (++deletableDirEntryCount > maxDeletableDirEntries) return tefTOO_BIG;",
        "BLOCKED_TOO_BIG",
    ),
    ("max_entries", PR, 69, 69, "maxDeletableDirEntries = 1000;", "limit 1000"),
    ("disable_master_flag", LF, 131, 131, "lsfDisableMaster = 0x00100000,", "flag value"),
    (
        "deliver",
        DA,
        414,
        418,
        "// Transfer any XRP remaining after the fee is paid to the destination: (*dst)[sfBalance] = (*dst)[sfBalance] + mSourceBalance;",
        "recoverable = Balance - fee",
    ),
]


def norm(s):
    return " ".join(s.split())


def fetch(path, src):
    if src:
        with open(os.path.join(src, path), "rb") as fh:
            return fh.read()
    with urllib.request.urlopen(RAW.format(sha=L.RULES_SHA, path=path), timeout=30) as r:
        return r.read()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if a.src:
        head = subprocess.run(["git", "-C", a.src, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        if head != L.RULES_SHA:
            raise SystemExit(f"--src is at {head}, not {L.RULES_SHA}")
    print(
        f"SOURCE postfiatorg/postfiatd@{L.RULES_SHA} via {'local checkout' if a.src else 'raw.githubusercontent.com'}"
    )
    files, out, bad = {}, [], 0
    for path in sorted({c[1] for c in CITES}):
        files[path] = fetch(path, a.src)
        n = len(files[path].splitlines())
        print(f"FILE {path} sha256={hashlib.sha256(files[path]).hexdigest()} lines={n}")
    for rid, path, lo, hi, text, use in CITES:
        lines = files[path].decode().splitlines()
        ok = norm(text) in norm(" ".join(lines[lo - 1 : hi]))
        bad += not ok
        out.append({"id": rid, "file": path, "lines": [lo, hi], "ok": ok, "use": use})
        print(f"RULE {rid} {'ok' if ok else 'FAIL'} {path}:{lo}-{hi} -> {use}")
    print(f"RESULT {'PASS' if not bad else 'FAIL'} citations={len(CITES)} failed={bad}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"sha": L.RULES_SHA, "citations": out}, fh, sort_keys=True, indent=1)
            fh.write("\n")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
