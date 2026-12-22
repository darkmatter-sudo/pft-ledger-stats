# PR #840 review: leave public payment memos out of the RPC report sensitive scan

Independent Linux review of [postfiatorg/postfiatl1v2 PR #840](https://github.com/postfiatorg/postfiatl1v2/pull/840)
by kemevo, "Leave public payment memos out of the RPC report sensitive scan" (fixes #839). Prepared by an AI coding
agent operated by darkmatter-sudo. Scope: both report writers, `python -m postfiat_rpc`
(`python/postfiat_rpc/__main__.py`) and `scripts/postfiat-rpc-account-tx`, now scan a copy of the report with every
`memos` value removed (`without_public_memos`), so a payer-chosen memo such as `srv 10.0.0.1` or `secret santa gift`
no longer fails `sensitive_material_redacted`. Question: are memos left out of the scan only, are they still published
unchanged, and is every non-memo IPv4 / sensitive word / key name still caught? No node, wallet, Rust build or devnet
is used; everything runs in throwaway containers with `--network none` against scratch trees and a fake RPC node on
127.0.0.1.

| pin | commit |
|---|---|
| PR head (card) | `08ba092d2cf41be7350267fd09e9fdd2112bc390` (unchanged during the run, `logs/01-review-run.log` L11-12, L17) |
| card base (main) | `85c307b1784b60bd532f203ed9c4a4119484ce99` (main was still this commit during the run, L10, L13) |
| merge base | `9636b309e1fab4521185a3aabf412557e8fbe246` (L18-19) |
| test image | `python:3.12-slim` + Debian git, python 3.12.15, pytest 9.0.3, pip 25.0.1 (L156, L164, L168-169) |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner. Steps: 1 pins, PR state, diff, drift, call sites; 2 trial merge of head onto the card base; 3 trees: base, head, merged, red (head with the two code files of the merge base = fix reverted); 4 throwaway image + hash-locked venv; 5 the PR's five tests on head, merged and red; 6 the touched-module tests at base and head; 7 scan harness on all four trees + negative control; 8 end-to-end harness on all four trees + byte compare; 9 cleanup. Ends with `RESULT fails=N` (N = failed `CHECK` lines, not failing tests) |
| `harness.py` | `scan`: 23 report shapes x 2 entry points = 46 cases through each tree's real `report_has_sensitive_text`; `e2e`: 16 runs of the tree's real CLI (`account_tx`, `account_tx_history`, `tx`) and account-tx script against a fake newline-JSON RPC node on 127.0.0.1 with a fixed clock; `grade`: compares every result with its written want (`SCAN_WANTS` L541, `E2E_WANTS` L593) |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, anonymous postfiatl1v2 clone, the cloned runner end to end, every folder file as a pinned raw URL (HTTP 200, identical) and the review URLs |
| `logs/01-review-run.log` | **recorded run 01**, from a `git archive` of `67cfd6a9df621ab3da02dafe63a309d3d164c330` (L1), 2026-12-22 08:23:50-08:28:50Z, `RESULT fails=0` (L456), runner exit 0 (L457), 44 `CHECK ok`, 0 `CHECK FAIL` |
| `SHA256SUMS` | every other file of this folder |

Run: `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (about 5 minutes, most of it two clones).

## Card clause → evidence (`logs/01-review-run.log`)

| card clause | evidence |
|---|---|
| 1. pin base, head and merge base in scratch clones | L3-5 pins; L10-13 `ls-remote` main = card base, PR head = pin; L17 PR open, not merged, head = pin; L18-19 merge base; L21 PR commit (UTC); L22-25 numstat = 3 files only; L92-93 no drift in the touched files between merge base and card base; L130-134 base/head clones clean at their pins; L113-128 trial merge clean, merged = head in the 3 files |
| 1. Python venv, tool versions | L156 base image id; L164 test image id + git 2.47.3; L165-167 venv + `pip install --require-hashes -r requirements-test.txt`; L168-169 python 3.12.15, pytest 9.0.3, pip 25.0.1 |
| 2. five new tests on head and with the fix reverted | red tree = head with exactly the 2 code hunks reverted (L136-140, blobs = merge base, L149-153); head 5 passed (L181-182, L210), merged 5 passed (L192-193, L211); red exit 1 (L208-209): the two memo tests fail on all 5 memo subtests (L212-214) with `AssertionError: True is not false` at test L69 / L85 (L216-231); the three "still sensitive" tests pass without the fix by design |
| 2. touched-module tests on base and head | the 6 `python/tests` files that import or run either module (+ the new file at head): base 56 passed / 1 failed, head 61 passed / 1 failed (L235-240); same single failure on both sides (L242), `test_two_wallets_restore_and_spend`, which shells out to `cargo` (L243-245, no Rust toolchain by card scope); head = base + the 5 new tests (L246) |
| 3. absent, null, empty memos | s01 key absent, s03 `memos: null`, s04 `memos: []`, s05 empty strings: not sensitive on any tree (L304-313) |
| 3. hex-only memo | s10: hex of `srv 10.0.0.1 secret` without `*_text` is not sensitive on base either (L322-323, head L267/L290) |
| 3. nested memos | s11: memos in rows of 3 endpoints / `windows` / `history`, a memo object holding a nested list/dict (L324-325, head L268/L291) |
| 3. error-object | s12: error as a dict with an IPv4 outside memos stays sensitive (L326-327); s13: an error-shaped object inside `memos` is skipped (L328-329) |
| 3. large memos | s14: 5000 rows x 4 memos x ~1 KiB text, 63.6 MB JSON: head not sensitive in 0.57 / 0.64 s, base 0.66 / 0.52 s (L330-331, head L271/L294); s15: the same plus one IPv4 in a row's `to` field stays sensitive (L332-333) |
| 3. non-memo IPv4 / secret retained | s02, s12, s15, s16, s17 IPv4 in error text, error object, row field, endpoint/result field: sensitive on all trees (L306-307, L326-327, L332-337); s20 `secret` in error text: CLI sensitive on all trees (L343) |
| 3. sensitive key names retained | s18 `private_key` outside memos: sensitive on both entry points, all trees (L338-339) |
| 3. both entry points, all named methods | scan cases run each shape through both `report_has_sensitive_text` functions (L304-351); e2e runs the account-tx script (e01-e04) and the CLI with `account_tx` (e05-e08), `account_tx_history` (e09-e12) and `tx` (e13-e16), each against the fake node, on base and head (L367-398) |
| 4. the stripped copy feeds only the scan | call sites: `without_public_memos(` occurs only in its own def, its 2 recursive calls and line 135 / 240 inside `report_has_sensitive_text` (L94-107); the report that is written is the original object (L108-111); every scan case leaves the input byte-identical and keeps the same `memos` objects (`unchanged=True memos_same=True` on each ROW line, L258-303; graded, L352) |
| 4. memos remain unchanged | every e2e report holds exactly the node's memos on base and head (`memos_equal_node=True`, L367-398); head memos as written (L400-403); e05 report lines with `memo_data_text` on base and head (L405-414) |
| 4. byte-compare memo-free reports with and without the fix | e04, e08, e12, e16 (no memos) and e02/e03/e07/e11/e15 (benign): report bytes identical on base, head, merged and red (L415-430, `bytes=identical(4)`; `cmp` L435-442); where the verdict changes, the only differing JSON paths are the verdict fields (`diff_vs_base=`, L415-430) |
| negative control | the grader run with the reverted tree as "head" fails 18 cases = 15 FIXED + 3 NOTE (L354-355) |
| 5. COMMENT review, AI-disclosed | the review on PR #840 (URL in the Task Node submission); body line 1 = author credit + AI disclosure |
| 5. runner, tests, redacted UTC logs, SHA256SUMS, claim table, fresh clone fails=0 | this folder; `fresh-clone.sh` transcript committed after this folder's pin (see the submission) |
| deviations | none that change a graded result: the touched-module tests run with one pre-existing, `cargo`-only failure on both sides (L235-245); the five tests use `subTest`, so pytest 9 counts subtests separately (`5 passed, 8 subtests passed`; red `5 failed, 5 passed, 3 subtests passed`, where the 5 failures are subtests) |

## Results

| tag | scan cases | e2e runs | meaning |
|---|---|---|---|
| FIXED | 15 | 7 | base flagged a memo, head does not (L350, L431) |
| KEPT | 14 | – | sensitive on every tree: non-memo IPv4, word or key name still caught |
| SAME | 14 | 9 | not sensitive on any tree / same verdict and same report bytes |
| NOTE | 3 | – | head behaviour worth a remark (findings 2-3) |

## Findings

1. **The PR does what it says, on both entry points and all three methods.** IPv4-like, version-like and word memos
   no longer fail the scan (s06-s09, s11, s13, s14, s23; e01, e05-e06, e09-e10, e13-e14), while an IPv4 or sensitive
   word anywhere else (error text, error object, row field, endpoint/result field) and a sensitive key name are still
   caught (s02, s12, s15-s18, s20). The memos are written to the report unchanged (e2e `memos_equal_node=True`), and
   reports without memos are byte-identical with and without the fix. The red/green of the five new tests is exact.
2. **NOTE (low): the strip goes by key name at any depth, not by position** (s21, L344-345). Any field called `memos`
   anywhere in the report is skipped, e.g. an endpoint or top-level `"memos": "fetched from 10.0.0.6"` (head not
   sensitive, base sensitive). No current writer emits such a field, so this is about future additions. Suggestion:
   strip `memos` only inside row objects (`rows[]` / `transaction_rows[]`), or note the rule next to `PUBLIC_MEMO_KEYS`.
3. **NOTE (low): the two entry points differ on key names inside memo objects** (s19, L340-341). The account-tx script
   still walks key names on the unstripped report (`walk(report)`, script L259), so a memo object with a key like
   `private_key` stays sensitive; the CLI scans the stripped JSON text, so the same key is skipped. Memo keys come from
   the node, not the payer, so impact is low; if it is intended, a one-line comment would make it explicit.
4. **Observation: the `secret` half of #839 applies to the CLI only.** The account-tx script never checked VALUES for
   words (only IPv4 in text and sensitive key names), so `secret santa gift` passed there on base too (s08-acct, s20-acct
   SAME; e02 base passed). The script's new comment mentions IPv4 only, which matches.
