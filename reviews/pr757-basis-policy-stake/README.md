# PR #757 review: basis_policy counts a Solana stake account once

Independent Linux review of [postfiatorg/postfiatl1v2 PR #757](https://github.com/postfiatorg/postfiatl1v2/pull/757)
("basis_policy: count a Solana stake account once, at its balance", by kwandoletcher).

| pin | SHA |
|---|---|
| PR head | `8c9bc2715afef59bde0275a6829edc62eede07cd` |
| PR base | `63184dc808215fb108003bd3d9ef7b85c7ad0b47` |
| main | `2449b304bb087eac56c1e31291bc5eea5d4d7a68` |
| trial merge head into main (local, unpublished) | tree `da82d4d5d01bdcabd6b39d5913aadadb776d5f8b` |

Everything is stdlib Python and bash. No node is built or run: the PR changes only Python.

## Result

The fix is correct. A stake account's `getBalance` already includes its delegated stake. Base adds the
two and values a staked leg at about twice its size. Head values it once, at the balance, and refuses
`delegated_lamports > balance_lamports` with the same strict `>` as the on-chain reader. Measured:

- **PR tests**: under Python 3.10.12 (host) and 3.12.15 (`python:3.12-slim`, `--network none`), head and
  head+main: `test_basis_policy` Ran 5 OK, navcoin basis test passes. The head tests run against the base
  code fail exactly the 4 tests the PR names, and the plain-wallet test passes. The PR's corrected navcoin
  fixture also fails on the base code (AssertionError).
- **Live mainnet account** (2 finalized reads, `solana/`): balance 5,893,894,424, delegation
  5,893,013,933, so `delegation <= lamports` holds. Base values it at 11.786908357 SOL, head at
  5.893894424 SOL. A 1:1 short fails at base and passes at head, both through each tree's own
  `stake_summary()` -> `normalize_observation()` -> `evaluate()`.
- **51 synthetic observation sets** through `evaluate()` at base, head and the trial merge: every
  outcome matches an independent model; the merge output is byte-identical to head. Change classes:
  22 verdict flips, 7 newly refused, 7 value changes, 9 unchanged (plain wallets, empty), 6 errors.
- **Policy identity**: `policy_descriptor`, `policy_hash`, `_position_for` and the constants are
  byte-identical at base and head. 3 descriptors give the same digest at both, and it matches an
  independent SHA3-384 computation.
- **Mutants**: 9 of 9 killed. 4 are killed only by this harness, so the PR tests miss them:
  M4 (`>=`), M5 (refuse only at balance 0), M6 (first observation only) and M9 (`> balance + 1`).

## Findings (none blocking)

1. Test gaps (M4/M5/M6/M9 survive the PR tests). The refusal is tested only at `balance_lamports: 0`.
   There is no test for delegation == balance, for delegation one lamport over a non-zero balance, or
   for more than one observation. Suggested cases: c01 (`[100e9, 100e9]` accepted), d02
   (`[100e9, 100e9+1]` refused), d04 (refusal in the 2nd of 2 observations), e01 (stake + wallet summed).
2. Live drift, as the PR warns: since the PR's slots (balance slot +429,059) the balance and the
   delegation each grew by 552,799 lamports. Balance minus delegation is still 880,491. The PR's own
   numbers reproduce arithmetically: (5893341625 + 5892461134)/1e9 = 11.785802759.
3. On this account, balance minus delegation (880,491) is below `meta.rentExemptReserve` (2,282,880). The
   PR's synthetic fixtures use `delegated = balance - 2,282,880`, so they do not have this shape. That
   does not matter for this PR, because the only rule is `delegation <= balance`. It is recorded only so
   that nobody adds a `delegation <= balance - reserve` check, which this live account would fail.
4. Already present at base and not changed by the PR, so out of scope here: `evaluate()` neither
   de-duplicates observations nor checks them against `descriptor.legs.solana_accounts` (e03 counts
   the same address twice; e04 accepts an address that is not listed).

## Card clauses -> evidence (`logs/01-review-run.log`, recorded run, `RESULT fails=0`)

| card step | what | log lines |
|---|---|---|
| 1 pins | ls-remote head/main, PR state open, merge-base = base, base ancestor of main | L8-L15 |
| 1 diff | numstat: 3 files (+19-4, +100, +4-2), nothing else | L16-L19 |
| 1 trial merge | clean merge into pinned main, tree da82d4d5, merge - main = same 3 files | L25-L31 |
| 1 hashes | SHA-256 of the 3 PR files + solana.py + reader lib.rs at base/head/main/merge | L35-L57 |
| 2 tests 3.10 | base/red/head/merge EXIT lines + checks | L63-L144 |
| 2 tests 3.12 | same in python:3.12-slim | L145-L227 |
| 2 red detail | 4 FAIL names, navcoin AssertionError at test_navcoin.py:331 | L228-L233 |
| 2 Solana | 2 reads HTTP 200, inputs, delegation <= lamports, old/new value, drift, pipelines | L235-L266 |
| 3 harness | 51 CASE lines (inputs, base/head outcome, MATCH, class), COMPARE | L268-L328 |
| 3 refusal rules | head basis_policy.py:84-91, :106; base :88-91; reader lib.rs:115-118; boundary c01-c03 | L330-L358 |
| 3 policy hash | SRC identical, HASH base=head=independent | L359-L372 |
| 3 mutants | definitions M1-M9, MUTANT_RESULT with failing PR tests and differing case ids | L374-L394 |

`logs/02-fresh-clone.log` is the anonymous fresh-clone rerun of the pinned commit: SHA256SUMS,
review-run.sh from the clone, raw URLs and review URL HTTP 200.

## Files

| file | role |
|---|---|
| `review-run.sh` | the whole review: `review-run.sh <postfiatl1v2 clone> <empty scratch dir>` |
| `solana-reads.sh` | the two keyless finalized mainnet reads (run once, 2026-12-16T04:39:59Z / 04:40:01Z) |
| `solana/` | raw response bodies + `reads.txt` (HTTP code, bytes, sha256 per read) |
| `solana_check.py` | offline recompute from `solana/` + per-tree pipeline |
| `harness.py` | 51 cases; `run <tree>` (actual) and `wants` (independent model) |
| `compare.py` | CASE lines, MATCH/MISMATCH, change classes |
| `policyhash.py` | descriptor/hash code identity + digests + independent SHA3-384 |
| `mutants.py` | M1-M9 definitions and `apply` |
| `fresh-clone.sh` | anonymous clone of a pinned commit, checksums, full rerun, URL checks |

Reproduce: `git clone https://github.com/postfiatorg/postfiatl1v2 l1v2 && bash review-run.sh l1v2 "$(mktemp -d)"`
(needs git, python3, curl; docker with `python:3.12-slim` for the 3.12 pass).

## Deviations

- The card says "four changed files", but the PR changes three. I hashed those three plus
  `python/postfiat_rpc/solana.py`, which produces the observations, and the reader's `src/lib.rs`, which
  holds the cited rule. Both are identical at base, head and main.
- Base has no `test_basis_policy.py`, so on base the five tests run as the **red** tree: base code
  with head's two test files. Base's own navcoin test is run on base.
- The Solana reads were made once by `solana-reads.sh` (exactly two requests). `review-run.sh` and
  the fresh-clone rerun recompute from the committed raw bodies, so the live values are those of slots
  482075683 / 482075689. They differ from the PR's slots (see finding 2).
- The trial merge is a local commit with a fixed identity and date. It is not published, so compare
  its tree SHA.
- The harness and mutants run under the host Python 3.10 only. The PR tests run under 3.10 and 3.12.
  As in the PR, the full `pytest python/tests` suite was not run.
- This review was prepared by an AI coding agent operated by darkmatter-sudo.
