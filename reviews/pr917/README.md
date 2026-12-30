# PR #917 review: Live Validator Set Changes v1 spec vs code

Independent, reproducible check of
[postfiatorg/postfiatl1v2 PR #917](https://github.com/postfiatorg/postfiatl1v2/pull/917)
("docs(spec): Live Validator Set Changes v1 proposal", secondfmaster). The PR adds
`docs/specs/validator-set-changes-live-v1.md` (134 lines), links it from `consensus-v2.md` and
adds it to `mkdocs.yml`. This folder checks whether every path, identifier, `COB-n`/`FPAY-n`
reference, relative link and external anchor the spec cites exists and says what the spec says,
and quotes main for the three code premises the spec rests on.

Upstream stays read-only: the only write to postfiatl1v2 is one COMMENT review on the PR.

| Pin | Commit |
| --- | --- |
| PR head (reviewed) | `b2ecdc7eea459f160d63d2613bf5a8c2c7fbc6c2` |
| PR base (= merge base) | `92479fca1eb020d0905900b002ed02da64ea7578` |
| main at review request | `b722f82c7d06a129113a1abfabc52b151c3fbfac` |

## Files

| File | What it does |
| --- | --- |
| `check_spec.py` | Citation checker (Python stdlib + `git`). One row per citation, see below. |
| `facts_main.py` | Quotes main with `file:line` for the three code premises and classifies each FOUND / NOT FOUND. Locates code by pattern, never by a fixed line number. |
| `tests/test_check_spec.py`, `tests/fixtures/` | Fixture repo (built as a throwaway git repo per run) with valid and undefined IDs, a range, broken paths/identifiers, broken links, a duplicate-heading anchor, and recorded external links with a moved anchor, a past-EOF anchor and an HTTP 404. |
| `mutants.py` | Seven named source mutants of `check_spec.py`, each run against the fixture tests. |
| `review-run.sh` | The recorded run: pins, checker at head and main, offline replay, facts, tests, mutants, `mkdocs build --strict` at head, CI check-runs. |
| `fresh-clone.sh` | Anonymous fresh clone of this repo at a pinned commit, `sha256sum -c`, then tests, mutants, checker and facts re-run offline and compared byte for byte with `logs/out/`. |

## What the checker reports

| Kind | Rule | Result |
| --- | --- | --- |
| `PATH` | backticked `a/b.ext` | `FOUND` if `git cat-file -e REV:path`, else `NOT FOUND` |
| `IDENT` | backticked identifier, 3+ chars | `FOUND crates/...:line (N files in crates/)` from `git grep -w -F` at REV; `NOT FOUND IN crates/` when it only occurs outside `crates/` |
| `EXT` | token in the text of an external link, or after a backticked `owner/repo` in the same paragraph/item | not searched (it names another project) |
| `TERM` | table-row token, or token with spaces/punctuation (`C(H)`, `H + 1`) | not searched (spec vocabulary) |
| `ID` | `COB-n`, `FPAY-n`; `` `COB-1`–`COB-21` `` expands inclusively | `DEFINED file:line "title"` only for a `**COB-n. Title.**` definition line in `cobalt-v2.md` / `fastpay-v2.md`; a mention is not a definition |
| `LINK` | relative markdown link | path must exist at REV; `#anchor` must match a heading slug (Python-Markdown `toc` default, as mkdocs uses; duplicates get `_1`, `_2`) |
| `URL` | external link | HTTP status (GET, 3 tries). GitHub `blob/...#Lx-Ly`: the raw file must have at least `y` lines and the cited symbol (last `::` part of the link text) must occur in `Lx-Ly` |

**Topic check (lexical, a hint only).** For a single `COB-n`/`FPAY-n` citation, the citing sentence
and the definition section are reduced to words of 5+ letters minus stop words; `MATCH` = 3 or more
shared words, `WEAK` = 1-2, `NONE` = 0. Range citations are `RANGE` (scope statements, no topic).
`WEAK`/`NONE` rows were then read by hand; the review states the reading, not the score.

Fetch records: `--record FILE` stores, per URL, status, tries, byte count, body sha256 and for
anchored blobs the line count and the cited line range; `--offline FILE` replays them with no
network, which is how `fresh-clone.sh` reproduces the output.

## Mutants

| Name | Change |
| --- | --- |
| `range_exclusive_end` | `COB-a`–`COB-b` drops `b` |
| `anchor_check_skipped` | relative `#anchor` never checked |
| `anchor_symbol_ignored` | external `#Lx-Ly` accepted without the symbol |
| `definition_accepts_mentions` | any `COB-n.` mention counts as a definition |
| `path_always_found` | every cited path reported FOUND |
| `ident_scope_any_dir` | identifier hits outside `crates/` count as code |
| `slug_dedupe_off` | duplicate headings lose their `_1` slug |

A mutant counts as killed only if the suite fails with assertion failures and no errors; each
failing test is printed with its assertion message.

## Reproduce

```sh
git clone https://github.com/postfiatorg/postfiatl1v2.git l1v2
reviews/pr917/review-run.sh l1v2 /tmp/pr917-scratch /tmp/pr917-out      # network: see script header
reviews/pr917/fresh-clone.sh <pft-ledger-stats commit> /tmp/pr917-fresh  # offline re-check
```

Requirements: Python 3.10+, git, curl, Docker with the local image `python:3.12-slim` (for
`mkdocs build --strict`, run as in the PR's `docs-build` workflow with `--require-hashes`).

## Results (recorded run `logs/01-review-run.log`, RESULT fails=0, 21 CHECK ok)

Checker output: `logs/out/check-head.txt`, `logs/out/check-main.txt` (rows as JSON in
`rows-*.json`, fetch records `fetch-*.json`). Both runs: 32 `ID` DEFINED (the range
`COB-1`–`COB-21` = 21 rows plus 11 single citations), 0 UNDEFINED; 4 `PATH` FOUND; 10 `IDENT`
rows FOUND (5 distinct identifiers), 1 NOT FOUND IN crates/; 4 relative `LINK` OK; 7 `URL` OK,
1 FAIL; `FINDINGS 6` (log L129-L136, L235-L242). HEAD and MAIN differ only in `ID` definition
line numbers, because main edited `cobalt-v2.md` and `fastpay-v2.md` after the PR base (e.g.
`COB-21` L321 → L333, `FPAY-24` L263 → L282; log L247-L296).

| # | Spec line (head) | Finding | Evidence |
| --- | --- | --- | --- |
| 1 | L50, L97, ref L134 | `[comet-pex]` → `cometbft/cometbft` `v0.38.17/p2p/pex/reactor.go` returns HTTP 404; the file at that tag is `p2p/pex/pex_reactor.go` | log L123, L229 |
| 2 | L81-L82 | `COB-11` (Amendments) and `FPAY-24` (Ready) are cited for "committees commit only to cryptographic identities and public keys"; neither defines what a committee commits to. The definition that does is `fastpay-v2.md` Appendix A, "Committee" row (main L505, head L465): chain, epoch, member IDs (FPAY-33, COB-21) and block public keys, digest of the settings, no endpoint | log L91, L93 (`topic=WEAK`); `git show b722f82c:docs/specs/fastpay-v2.md \| sed -n 505p` |
| 3 | L64 | `FPAY-24` (Ready words) cited for per-block verification with `C(H)`; the per-block committee rule is `FPAY-27` (Handover) and `COB-17` step 5, already cited. L34's use of `FPAY-24` (pending successor committee) fits on reading | log L68, L85 |
| 4 | L88 | `SIGHUP` reload: no `SIGHUP` in `crates/` at head or main (only `scripts/release-replay-check:82`); option 1 needs a new signal path | log L98, L204 |
| 5 | L58-L60 | "No tip-count gate" premise **found**: `validate_rpc_catch_up_domain` rejects a source whose tip `validator_count` differs (`rpc_cli.rs:5962`, non-profile chains, or the same height on profile chains), called at `rpc_cli.rs:5275`, `5417`, `5613`. The transport catch-up tip record has no `validator_count` (`validator_catch_up.rs:101-109`) and its `status` answer starts from the local template (`:515`, built at `:1322`), so this gate effectively applies to RPC-sourced catch-up | log L316, L326-L328, L330-L341, L342 |
| 6 | L17, L31-L35 | `topology_file` startup-only premise **found** for the validator loop: one read (`validator_loop.rs:2376`) feeds `PeerWorkers::start` (`:2501`). Exception: background certified-send maintenance passes the path (`:2458`) and re-reads the file each pass while its outbox exists (`certified_delivery_quorum.rs:526` → `:535` → `:253`, `:259`), so a hot reload must keep both consumers consistent | log L344-L359 |
| 7 | L31-L33 | Listener allow-list startup-only premise **not found**: each serve pass re-reads `topology_file` (`transport_runtime.rs:1342`) and rebuilds the per-peer address table from `topology.peers` (`:1392-1394`, "once per pass"); passes repeat on the same listener (`validator_loop.rs:4461`, `:4467`) after `DEFAULT_NODE_SERVE_CONNECTIONS_PER_PASS` = 100,000 connections (`:145`). It is per pass, not startup-only; a reload could use that boundary | log L361-L371 |

Not findings: every path, `PeerWorkers`, `profile_link_key` (`transport_protocol.rs:84`),
`active_validator_count`, `verify_blocks`, all 4 relative links, the 3 rippled line anchors
(symbols `onValidatorListMessage`, `acquire` found in range; `Manifest.cpp` has no symbol to check),
Sui, Issue #925 and the PR link.

**mkdocs and CI.** `mkdocs build --strict` at head: exit 0, page
`specs/validator-set-changes-live-v1/index.html` built, 0 WARNING lines (log L409, L684-L690;
full build log `logs/out/mkdocs-head.txt`). CI at head (log L693-L713): `build` (docs-build)
success; `test` failure (job 162148964627, Rust test
`concurrent_unrelated_issuers_never_receive_each_others_receipt`); the same `test` job is success at
base (L732) and main (L761), and the PR changes only two markdown files and `mkdocs.yml`
(log L23-L26), so that failure is not caused by this diff.
Per-test lines for that job at head (`... FAILED`), base and main (`... ok`), with the check-run
status/conclusion lines and the diff's Rust file count (0): `ci-test-lines.sh`, recorded in `logs/04-ci-test-lines.log`.

**Tests and mutants.** 14 fixture tests OK (log L378-L381); 7/7 named mutants killed, each by
assertion failures with no errors (log L383-L405).

## Clause table

| Card clause | Evidence |
| --- | --- |
| S1 checker at pinned head and main: paths, identifiers, COB/FPAY definitions and topic matches, relative links, fetched external anchors, file:line or NOT FOUND and HTTP results | `check_spec.py`; log L32-L137 (head), L138-L243 (main), L245-L246 (offline replay identical) |
| S2 main quoted with file:line: tip validator-count gating / topology_file startup-only / listener allow-list startup-only | `facts_main.py`; log L298-L373 (three `PREMISE` lines L342, L359, L371; same at head L373) |
| S3 mkdocs --strict at head and its CI check-runs | log L407-L690, L692-L768; `logs/out/mkdocs-head.txt`, `logs/out/checks-*.json` |
| S3 fixtures: valid and undefined IDs, broken links, moved anchors | `tests/fixtures/repo/docs/specs/spec.md` L3-L17, `tests/fixtures/fetch.json`; tests `test_valid_id_defined_with_line_and_title`, `test_undefined_id_mention_is_not_a_definition`, `test_links`, `test_moved_anchor` |
| S3 at least three named killed mutants | `mutants.py` `MUTANTS`; log L384-L405 (7 killed) |
| S4 checker, .gitignore, README, fetch records, redacted logs, head/main outputs, docs/test/mutant logs | this folder; `logs/out/` |
| S4 SHA256SUMS | `SHA256SUMS` (every file in this folder except itself and the fresh-clone transcript) |
| S4 fresh anonymous-clone offline rerun | `fresh-clone.sh`; transcript `logs/03-fresh-clone.log` (committed on top of the pinned commit, log only) |
| S5 one AI-disclosed COMMENT review with pinned-SHA file:line findings | https://github.com/postfiatorg/postfiatl1v2/pull/917#pullrequestreview-6556958687 (state COMMENTED, commit `b2ecdc7eea459f160d63d2613bf5a8c2c7fbc6c2`, 2026-12-30T07:36:28Z); body as posted `logs/02-review-posted.md`, API record `logs/out/review-6556958687.json` |

## History

- Recorded run 01 (not published) passed every CHECK, but its mkdocs step wrote only stdout to
  `mkdocs-head.txt`, so the printed WARNING count read an almost empty file. Fixed in
  `review-run.sh` (stderr captured, plus a CHECK that the file holds the full build log) and
  re-recorded as `logs/01-review-run.log`.
