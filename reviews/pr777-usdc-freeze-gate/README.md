# PR #777 review: nav-proof-watch `usdc_issuer_freeze` gate

Independent Linux review of [postfiatorg/postfiatl1v2 PR #777](https://github.com/postfiatorg/postfiatl1v2/pull/777)
by kwandoletcher, "nav-proof-watch: fail the exit check when the USDC issuer has frozen the pfUSDC vault"
(fixes #774). Prepared by an AI coding agent operated by darkmatter-sudo.

| pin | commit |
|---|---|
| PR head | `32ba6859ad2a6409b9b1c7bdee79bf939ee5cc98` |
| merge base | `2449b304bb087eac56c1e31291bc5eea5d4d7a68` |
| main at request time (ls-remote) | `5119754781f4fbdc0f1d84fe2acfde0b76fee4fb` (nothing under `tools/nav-proof-watch` changed since the merge base) |

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner: pins, trial merge onto main, red/green unittest suite on Python 3.10 (host) and 3.12 (`python:3.12-slim`, `--network none`), Keccak selectors, harness at base/head/merged, mutants; ends `RESULT fails=N` |
| `keccak.py` | stdlib-only Keccak-256, checked against published vectors and the selectors the tool already used, then derives `isBlacklisted(address)` and `paused()` |
| `harness.py` | 51 real-child-process cases: `python exit_capacity.py` against fake routes / Ethereum JSON-RPC endpoints on 127.0.0.1; written wants for base and head; `compare` |
| `mutants.py` | 9 mutants of the PR's gate, each an exact text that occurs once in the head file |
| `live-reads.sh` | the two read-only `eth_call`s the PR adds, once each, against the tool's default RPC |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, anonymous l1v2 clone, cloned runner end to end, raw URLs and review URL HTTP 200 |
| `logs/01-review-run.log` | recorded run, `RESULT fails=0` (L2054), 42 `CHECK ok`, 0 `CHECK FAIL` |
| `logs/02-live-reads.log` | recorded live reads, `LIVE fails=0` |
| `SHA256SUMS` | every other file of this folder |

Run: `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (about 7 minutes).

## Clause → evidence (`logs/01-review-run.log` unless noted)

| card clause | evidence |
|---|---|
| pin base, head, current main | L2-4, L11 (`refs/pull/777/head` = head), L12 (API: open, not merged), L13-17, L22 (diff = 3 files, +3-1 / +44-1 / +71-2), L113 (main changed nothing under the tool) |
| head trial-merged onto main | L121 (clean merge), L122 (merged tree `09e366b1…`, local merge commit, parents main + head), L123, L136 |
| red/green on 3.10 and 3.12, exact counts and failing names | 3.10: L843-856; 3.12: L1567-1580. base Ran 30 OK; head and merged Ran 34 OK; red (base tool + head tests) Ran 34 `FAILED (failures=6, errors=2)`, failing = the 4 new tests + `test_selectors_match_cast_derivation`; errors are base `selector()` refusing `isBlacklisted(address)` and `KeyError: 'usdc_issuer_freeze'` (L856, L1580) |
| selectors with validated stdlib Keccak | L1583-1585 (vectors for `""`, `"abc"`), L1587-1590 (the 3 selectors already in the tool + ERC-20 `transfer`), L1591-1592 (`isBlacklisted(address)` = `0xfe575a87`, `paused()` = `0x5c975abb` = PR constants), L1596-1597 (3.10), L1612 (3.12) |
| ≥ 40 harness cases, base vs head | L1630 (51 cases), L1631-1633, L1787-1788 (`COMPARE cases=51 trees=3 mismatches=0`), L1789-1790 (3.12 head labels identical); every head record with exit code, verdict line and stderr: `CASE head` lines L1795-1845; base labels follow |
| ≥ 6 mutants, definitions + killing ids | L1911-1919 (definitions with head line numbers), L1929-2047 (per-mutant PR-test result, killing case ids, diff), L2048-2049 (`killed=9 of 9`) |
| optional live eth_calls | `logs/02-live-reads.log` L1-8: both answers one word of 0 → not blacklisted, not paused at 2026-12-16T07:30Z |
| run log ends `RESULT fails=0` | L2054 |

## Mutants (head `tools/nav-proof-watch/exit_capacity.py`)

| id | head line | change | PR tests (34) | harness cases that kill it |
|---|---|---|---|---|
| M1 | L271 | gate `pass` drops `not usdc_paused` | killed: `test_paused_usdc_token_fails_issuer_freeze_gate` | a03, c06, c12 (3/51) |
| M2 | L271 | gate `pass` drops `not vault_blacklisted` | killed: `test_blacklisted_vault_fails_issuer_freeze_gate` | a02, a16, a21, c01, c03, c04, c05, c10, d09 (9/51) |
| M3 | L126 | `read_bool` length check removed | killed: `test_unreadable_freeze_answer_exits_4` | a06, a08, b04, b05 (4/51) |
| M4 | L129 | `read_bool` value check `not in (0, 1)` → `< 0` | killed: `test_unreadable_freeze_answer_exits_4` | a07, a13, a14, b02 (4/51) |
| M5 | L214-215 | USDC `paused()` read with `bool(read_uint(...))` | **survives** | b02, b04, b05 (3/51) |
| M6 | L214 | USDC `paused()` asked of the vault | killed: `test_paused_usdc_token_fails_issuer_freeze_gate` | 28/51 (L2002) |
| M7 | L213 | `isBlacklisted` asked about the USDC address, not the vault | **survives** | 44/51 (L2016) |
| M8 | L100 | selector `0xfe575a87` → `0xfe575a88` | killed (9 tests) | 44/51 (L2030) |
| M9 | L126 | length check `!= 66` → `< 66` | **survives** | a08, b05 (2/51) |

## Findings (bounded by the recorded results)

1. **The PR does what it says.** A blacklisted vault or a paused USDC token fails `usdc_issuer_freeze` with exit 2
   (a02-a04, L1796-1798); the gate combines with every other gate and with a missing lane file as the docstring says
   (c01-c07, c12: exit 2 with the refused lane still named); an unreadable answer to either new call exits 4 with
   `ERROR: read failed` (a05-a14, a17-a20, b01-b07, d10). Both selectors match an independent Keccak. Live answers
   today: not blacklisted, not paused.
2. **Test gaps (M5, M7, M9 survive all 34 PR tests).** `test_unreadable_freeze_answer_exits_4` only feeds bad answers
   to `isBlacklisted`, so reading USDC `paused()` leniently (M5) passes; the fake `eth_call` ignores the calldata
   argument, so asking `isBlacklisted` about the wrong address (M7) passes; no case sends a too-long answer (M9).
   Suggested: the same subtests for USDC `paused()`, an assertion that the `isBlacklisted` calldata is the selector
   + the 32-byte padded vault, and a two-word answer.
3. **`read_bool` relies on `int(x, 16)`**, which strips whitespace and accepts `_` between digits. Two malformed
   66-character answers are therefore read instead of exiting 4: 63 hex digits + a trailing space is read as
   false and the run reports `VERIFIED` (a15, L1809); `0x` + 61 zeros + `_01` is read as true (a16, L1810). A
   standard JSON-RPC node returns canonical hex, so this needs a non-conforming RPC; a
   `re.fullmatch(r"0x[0-9a-fA-F]{64}", result)` check would close it.
4. **Pre-existing, outside the PR's diff (for consistency only):** the vault's own `paused()` is still read with
   `read_uint(...) == 1`, so a word of 2 counts as not paused (d04, L1838, same at base); the JSON-RPC `id` is not
   checked (a21). A read error exits 4 even when a measured gate already failed (c08: closed sell lane + unreadable
   `isBlacklisted` → 4 at head, 2 at base, L1830); this matches how the existing vault reads behave (d01-d03).

## Deviations

- Python 3.10 is the host interpreter; 3.12 is the `python:3.12-slim` image. The unittest suite (base, head, merged,
  red) and `keccak.py` ran on both; the harness ran at base, head and merged on 3.10 and at head on 3.12 (labels
  identical); mutants ran on 3.10 only.
- "merged" is a local trial merge (commit `cb031562…`, fixed identity and date, not pushed); its tree SHA is in L122.
- The 200-byte Keccak input is a multi-block determinism check, not a published vector; the published vectors are
  `""` and `"abc"`, plus four known selectors.
