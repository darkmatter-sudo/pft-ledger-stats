# PR #967 review: Cobalt v2 operator guide against merged main

Source-level doc-vs-code review of
[postfiatorg/postfiatl1v2 PR #967](https://github.com/postfiatorg/postfiatl1v2/pull/967)
("docs(cobalt-v2): align operator procedure with merged main (#953, #955, #960, #962)", secondfmaster),
1 file, +74 -22, `docs/operations/cobalt-v2-operator.md`.

**Scope, stated up front.** Source-level only: `git ls-tree`, `git cat-file`, `git grep` and `git diff` at the
pins. No Rust build, no test run, no node, key, wallet or RPC. Every verdict comes from source text at a pinned
commit. The only write to postfiatl1v2 is one AI-disclosed COMMENT review. `pins.sh` reads the PR state with
`gh pr view`, which is read-only public data. Everything else is plain `git` on a clone.

| Pin | Commit |
| --- | --- |
| PR head (reviewed, card pin) | `b0223ea76f157c931f1dcaae453e6783e06567e7` |
| base (card pin, = merged `main`, = merge base) | `e066ca43528ac9e77a64a7e3576026af0212b0f9` |
| unmerged PR #964 head (exclusion check) | `1eec6da47d508b86de22c053d0563ce799e37740` |
| guide sha256 at base / head | `38bdbafb…13ae06` / `7c68f4fa…1dfab5` (`logs/01-review-run.log`:41-42) |
| checker code (frozen before the recorded run) | `3121ffb025c0e41ccd6e63c7bf6a491973c16516` |
| recorded run + verdict table committed | `13e0842b0b78420b2ab42bf8d5244a39ea913a90` |
| COMMENT review | [6574574062](https://github.com/postfiatorg/postfiatl1v2/pull/967#pullrequestreview-6574574062), state COMMENTED, commit_id `b0223ea7`, 2026-12-31T13:31:35Z (`data/review-6574574062.meta`) |

Pin drift: none at the recorded run. The live PR head equals the card head (`logs/01-review-run.log`:27). The
live #964 head equals its pin (:22). Main has 0 commits since the base (:40). Diffstat is 1 file +74 -22 (:37).

## Method

`docclaims.py` takes every `+` line of `git diff BASE HEAD -- docs/operations/cobalt-v2-operator.md` (74 lines),
skips code-fence markers and extracts every backticked token. One table row = one (guide line, token) pair.
Each token is auto-classified; `tokens.tsv` overrides the kind or argument for tokens that need context
(e.g. `0600` -> `options.mode(0o600)` in the coin store, `+8` -> `drop_threshold_per_coin_key = 8`). The checker
fails if an override is never used.

| kind | check at base `e066ca43` |
| --- | --- |
| `path` | file or directory exists |
| `value` (`NAME = VALUE`) | `const NAME` or struct-literal `NAME: expr` found, Rust expression evaluated (`64 * 1024 * 1024`, `24 * 60 * 60 * 1_000`, `u16::MAX`, `Duration::from_secs`) and compared with the guide's number (`64 MiB`, `393_216`, `0x43`) |
| `member` (`Type::m`, `Type.f`, `Type::m()`, `Outer(Inner::X)`, `Type { a, b }`, `Vec<T>`) | type defined; every member defined inside that type's struct/enum/impl block (`()` requires a `fn`) |
| `ident` | `fn/struct/enum/trait/type/const/static/mod` definition, a struct field or an enum variant (call sites never count) |
| `literal` | string/byte literal or code line, optionally restricted to one file |
| `frame` | wire frame name (`GET-MESSAGES`, `SHARE`, ...) named in `docs/specs/cobalt-v2.md` |
| `evidence` | benchmark figure on guide L83-90 found in `docs/evidence/cobalt-v2-load-2026-12-30.md` (with same-line context where a bare number would be ambiguous) |
| `notation` | spec math / operator guidance -> UNVERIFIABLE, listed below |

Every MISMATCH / NOT-FOUND token is re-checked at the #964 head (tag `PR964-ONLY` if it resolves only there).
Every code MATCH is also re-checked there (tag `STALE-AFTER-964` if it no longer holds once #964 lands).
`claims.tsv` adds 33 prose and behaviour claims, each with `git grep` checks at base (and at #964 where
relevant).

## Results

`logs/01-review-run.log`: 81 `CHECK ok`, 0 `CHECK FAIL`, `RESULT fails=0` (:2069).

| Item | Result | log |
| --- | --- | ---: |
| tokens on added/changed lines | 306 on 48 lines. An independent shell `grep -o` count is also 306 = table rows | 1308, 1631 |
| token verdicts | **288 MATCH, 0 MISMATCH, 0 NOT-FOUND, 18 UNVERIFIABLE** | 1309 |
| non-path MATCH rows without a base file:line | 0 | 1633 |
| tokens that resolve only at #964 (exclusion claim) | 0 | 1311 |
| MATCH tokens that stop holding at #964 | 1: L52 `PFT-Cobalt-v2\x04` | 1313 |
| struct fields written as `Type::field` | 3: L44 `TransportConfig::handshake_timeout`, L54 `NodeConfig::sync_interval`, L54 `NodeConfig::initial_now_ms` | 1312 |
| prose / behaviour claims | 33: **32 MATCH, 0 MISMATCH, 1 UNVERIFIABLE** (P29, alert thresholds are guidance) | 1933 |
| token controls (wrong constants, nonexistent identifier/method/field/path, wrong mode, missing figure, call syntax on a field, #964-only value, presence control) | 12/12 got the expected verdict | 2017 |
| claim controls (wrong value, wrong anchor, unchanged line, wrong absence) | 5/5 FAIL for the stated reason | 2059 |
| verdict table | `data/table.tsv`, 341 rows (306 tokens + 33 claims + 2 headers), sha256 `20a738a275aafaaf12ab9bce583a0a88296c43a9c80a0a06ebc1859ff8203dd2` | 2066-2067 |

The full claim-to-file:line table is `data/table.tsv`. It is the `TABLE` (log :1316-1622) and `CTABLE`
(:1898-1931) lines of the run. Format of a MISMATCH (from control K1, :1943-1945):

```text
### control K1 `START_PART_CHUNK_BYTES = 393_217` [value] wrong constant (real 393_216)
  doc  : START_PART_CHUNK_BYTES = 393_217  (= 393217)
  code : crates/consensus_cobalt/src/v2/start_state.rs:28: pub const START_PART_CHUNK_BYTES: usize = 393_216;  (= 393216)
```

**UNVERIFIABLE, listed explicitly** (18 tokens, log :1380, :1419, :1504-1619): L26 `C + 1`; L52 `main`; L60 `Z`,
`T`; L62 `T ≤ Z`; L64 `Z` (x2); L65 `main`; L66 `Z`; L76 `X` (x2), `0`, `-5,000`, `+20,000`; L77 `None`, `Z`;
L90 `3.50 MiB`, `main`. These are spec symbols, the branch name, Rust `Option::None` and the recommended alert
range. `3.50 MiB` is arithmetically right: `MAX_CHECK_BYTES = 4_795 + 56 * 65_535` = 3,674,755 B = 3.504 MiB
(claim P30). The evidence report labels the same CHECKs "3.67 MiB", which is 3.67 MB decimal. One claim row
(P29: the `-5,000` / `+20,000` ms alert thresholds) is guidance, not code.

**#964-dependent claims, listed explicitly.** None of the guide depends on #964-only code. P33 checks the PR's
exclusion claim: `final_block_x`, `rescale_for_config` and magic `\x05` are absent from the guide and from `main`,
and present at #964 head. One statement goes stale when #964 merges. L52 "Current `main` uses snapshot format 4:
magic `PFT-Cobalt-v2\x04`" is true at base `crates/storage/src/cobalt_v2_store.rs:14`, while #964 writes
`\x05` (`:15`) (P15). The "v4 snapshot" wording on L27, L53, L70 and L90 has the same dependency.

## Review posted

[COMMENT review 6574574062](https://github.com/postfiatorg/postfiatl1v2/pull/967#pullrequestreview-6574574062)
on `b0223ea7`. The body is `data/review-6574574062.md`, fetched anonymously from the API, with sha256 in
`data/review-6574574062.meta`. It reports no mismatch and makes three non-blocking suggestions: the #964
snapshot-format follow-up (L27/52/53/70/90), `Type.field` notation for the three fields, and the MiB/MB label
in the evidence report. It discloses that an AI coding agent operated by darkmatter-sudo prepared it.

## Files

| File | Purpose |
| --- | --- |
| `docclaims.py` | checker (Python 3 stdlib): `tokens`, `claims`, `controls`, `ccontrols` |
| `tokens.tsv` | per-token kind/argument overrides (whole-token or `L<line>:<token>`) |
| `claims.tsv` | 33 prose / behaviour claims with `REV~PATHSPECS~present/absent~ERE` checks |
| `controls.tsv`, `claim-controls.tsv` | deliberately wrong tokens (12) and claim rows (5) |
| `pins.sh` | records card pins, live PR heads (#967, #964), state, merge base, diffstat, main drift |
| `review-run.sh` | runs everything, checks expected counts, writes and hashes the verdict table |
| `fresh-clone.sh` | anonymous clone at a pinned commit, `sha256sum -c`, cloned run, table-hash compare, raw URLs, review URLs |
| `logs/01-review-run.log` | the recorded run |
| `data/table.tsv` | the verdict table of the recorded run |
| `data/review-6574574062.{md,meta}` | posted review body and its anonymous API metadata |

## Reproduce

```bash
git clone https://github.com/darkmatter-sudo/pft-ledger-stats && cd pft-ledger-stats
git checkout 13e0842b0b78420b2ab42bf8d5244a39ea913a90
git clone https://github.com/postfiatorg/postfiatl1v2 ../l1v2
bash reviews/pr967/review-run.sh ../l1v2 "$(mktemp -d)"     # RESULT fails=0, TABLE-SHA256 20a738a2...
```

Needs git, Python 3 and `gh` (read-only `gh pr view` in `pins.sh`).
