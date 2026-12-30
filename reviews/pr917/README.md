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
