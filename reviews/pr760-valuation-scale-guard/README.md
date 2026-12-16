# PR #760 review: `valuation_scale` guard on the Aave and Hyperliquid legs

Independent Linux review of [postfiatorg/postfiatl1v2 PR #760](https://github.com/postfiatorg/postfiatl1v2/pull/760)
by kwandoletcher, "reserve-proof-types: refuse Aave and Hyperliquid legs unless valuation_scale is USD 1e8".
Prepared by an AI coding agent operated by darkmatter-sudo.

| pin | commit |
|---|---|
| PR head | `6d40281a8af1cbedbf15cab9655d1c3b2e88ecad` |
| merge base | `95e4ca6066e778f879a30d51b3b551742c8d67de` |
| main at request time (ls-remote) | `5119754781f4fbdc0f1d84fe2acfde0b76fee4fb` (nothing under `tools/nav-reserve-proof` changed since the merge base, L22) |

The guard under review (head `tools/nav-reserve-proof/crates/reserve-proof-types/src/lib.rs`):

```
671  const USD_E8_VALUATION_SCALE_V1: u64 = 100_000_000;
674  fn require_usd_e8_valuation_scale(
...
679      if context.valuation_scale != USD_E8_VALUATION_SCALE_V1 {
680          return Err(format!(
681              "source {source_id} {leg} values are USD at scale {USD_E8_VALUATION_SCALE_V1}; \
682               the context valuation_scale is {}",
788              require_usd_e8_valuation_scale(context, &entry.source_id, "Hyperliquid receipt")?;
872              require_usd_e8_valuation_scale(context, &entry.source_id, "Aave proof")?;
```

## Files

| file | what |
|---|---|
| `review-run.sh` | the runner: pins, trial merge onto main, red/green crate runs, `cargo fmt --check`, `--no-default-features` at head and base, edge tests at head and red, mutants; every cargo call in a throwaway `rust:1.95.0-bookworm` container with `--network none --offline`; ends `RESULT fails=N` |
| `tests/pr760_edge.rs` | 16 predeclared review-only cases (e01-e16, expectations in the header L9-24), included once into each adapter's `mod tests`, so 32 test instances |
| `mutants.py` | 10 mutants of the guard and its two call sites, each an exact text that must occur once in head `lib.rs` |
| `fresh-clone.sh` | anonymous clone of this repo at a pin, `sha256sum -c`, cloned runner end to end, every folder file as a pinned raw URL (HTTP 200, identical) |
| `logs/01-review-run.log` | recorded run, `RESULT fails=0` (L354), 75 `CHECK ok`, 0 `CHECK FAIL` |
| `SHA256SUMS` | every other file of this folder |

Run: `bash review-run.sh <postfiatl1v2 clone> <new empty dir>` (about 22 minutes with a warm cargo cache).

## Clause → evidence (`logs/01-review-run.log`)

| card clause | evidence |
|---|---|
| pin base, head, main | L9-12 (all present, merge-base(head, main) = base), L13-15 (the 3 PR commits), L16-21 (exactly `aave_v3.rs`, `hyperliquid_receipt.rs`, `lib.rs`, +195), L22 (0 files changed under the tool base → main) |
| red: base `lib.rs` + the PR's 4 new tests → 2 passed, 2 failed | L42 (red `lib.rs` sha256 = base), L43-47 (rc 101; unittests 92 passed / 2 failed; integration 3 + 4), L49-52 (`accepts_*_1e8` ok, `refuses_*_1e6` FAILED), L53-59 (panic text: ``called `Result::unwrap_err()` on an `Ok` value`` at aave_v3.rs:1992:22 and hyperliquid_receipt.rs:1727:22), L82-85 |
| head → 94 passed | L60-70 (rc 0; unittests 94, + `tests/yolo_nitro.rs` 3, `tests/yolo_target_proof.rs` 4 = 101, 0 failed; the 4 new tests ok), L86, L88-89 |
| head trial-merged onto main | L71-81 (merged commit `db5e5d9a…`, local; 101 passed, 0 failed), L87, L90 (same test names as head) |
| `cargo fmt --all -- --check` at head | L94-95 (rc 0; 208 output lines, all stable-rustfmt warnings for nightly-only options in `rustfmt.toml`; 0 diff lines) |
| `--no-default-features` at head and base | L96-102 (head 41 passed: unittests 34 + 3 + 4), L103-109 (base 41 passed, same split), L110-111 (same test names; none of the 4 new tests is compiled in) |
| ≥ 12 predeclared edge cases at head and base | L114-117 (inserted at head, rustfmt clean), L119 (head 32 passed, 0 failed), L123-124 (red 20 passed, 12 failed), L125-189 (per-case table with expectation), L190-214 (red panic text), L215-216 |
| ≥ 6 mutants, line numbers, killers, edge-only | L219-228 (definitions), L229-230 (unmutated head + edge baseline 133 passed), L231-341 (per-mutant diff, result and every killing test), L342-344 (`killed=10`, `killed_only_by_edge_tests=4`) |
| live nodes untouched | L4-8, L347-352 |
| run log ends `RESULT fails=0` | L354 |

## Edge cases (`tests/pr760_edge.rs`; each runs once per leg via the PR's `aave_guest_dispatch_case()` / `hyperliquid_guest_dispatch_case()`)

| id | case | expected | head (Aave / HL) | red: base `lib.rs` (Aave / HL) | log lines |
|---|---|---|---|---|---|
| e01 | scale 1e8 | accepted, both dimensions | ok / ok | ok / ok | L126, L158 |
| e02 | scale 1e8 − 1 | guard refuses | ok / ok | FAILED / FAILED | L128, L160 |
| e03 | scale 1e8 + 1 | guard refuses | ok / ok | FAILED / FAILED | L130, L162 |
| e04 | scale 1e9 | guard refuses | ok / ok | FAILED / FAILED | L132, L164 |
| e05 | scale 1 | guard refuses | ok / ok | FAILED / FAILED | L134, L166 |
| e06 | scale `u64::MAX` | guard refuses | ok / ok | FAILED / FAILED | L136, L168 |
| e07 | scale 1e6 + wrong `adapter_kind` | adapter-kind error first | ok / ok | ok / ok | L138, L170 |
| e08 | scale 1e6 + `adapter_schema_version` 2 | adapter-schema error first | ok / ok | ok / ok | L140, L172 |
| e09 | scale 1e8 + other `valuation_unit_id` | accepted (guard checks scale only) | ok / ok | ok / ok | L142, L174 |
| e10 | scale 1e6 | exact guard message | ok / ok | FAILED / FAILED | L144, L176 |
| e11 | scale 1e6 + quantity trust class Attested | trust-class error first | ok / ok | ok / ok | L146, L178 |
| e12 | scale 1e8 + `gross_assets` + 1 | adapter verifier refuses | ok / ok | ok / ok | L148, L180 |
| e13 | Controlled evidence, scale 1e6 | accepted (not guarded) | ok / ok | ok / ok | L150, L182 |
| e14 | Chainlink verifier, scale 1e8 | accepted | ok / ok | ok / ok | L152, L184 |
| e15 | Chainlink verifier, scale 1e6 | `PolicyMismatch` | ok / ok | ok / ok | L154, L186 |
| e16 | Chainlink verifier, other unit id | `PolicyMismatch` | ok / ok | ok / ok | L156, L188 |

## Mutants (head `lib.rs`; definitions L219-228, diffs and killers L231-341)

| id | head line | change | killed by PR's new tests | killed by edge tests | other | log |
|---|---|---|---|---|---|---|
| M1 | L788 | Hyperliquid call dropped | `guest_dispatch_refuses_hyperliquid_…_1e6` | HL e02-e06, e10 | – | L232-241 |
| M2 | L872 | Aave call dropped | `guest_dispatch_refuses_aave_…_1e6` | Aave e02-e06, e10 | – | L243-252 |
| M3 | L679 | `!=` → `<` | **none** | Aave + HL e03, e04, e06 | – | L254-263 **edge-only** |
| M4 | L679 | `!=` → `>` | both `refuses_*_1e6` | Aave + HL e02, e05, e10 | – | L265-276 |
| M5 | L671 | constant 1e8 → 1e7 | both `accepts_*_1e8` | Aave + HL e01, e09, e10, e12 | `verifies_full_aave_checkpoint_state_owner_and_guest_dispatch`, `registered_guest_dispatch_executes_hyperliquid_verifier` | L278-293 |
| M6 | L872 → L866 | Aave guard moved before kind/schema check | **none** | Aave e07, e08 | – | L295-301 **edge-only** |
| M7 | L788 → L780 | Hyperliquid guard moved before kind/schema check | **none** | HL e07, e08 | – | L303-309 **edge-only** |
| M8 | L872 | `?` → `let _ =` (Err discarded) | `guest_dispatch_refuses_aave_…_1e6` | Aave e02-e06, e10 | – | L311-321 |
| M9 | L788 | Hyperliquid leg labelled `"Aave proof"` | **none** | HL e10 | – | L323-327 **edge-only** |
| M10 | L788 | Hyperliquid guard only for `dimension == "valuation"` | `guest_dispatch_refuses_hyperliquid_…_1e6` | HL e02-e06, e10 | – | L329-341 |

Total 10/10 killed; M3, M6, M7, M9 are killed only by the edge tests (L342).

## Findings (bounded by the recorded results)

1. **The PR does what it says.** Red/green is exact: on base `lib.rs` only the two `refuses_*_1e6` tests fail
   (L43-59); at head and on the trial merge all 101 pass (L60-81). The guard refuses every non-1e8 scale tried
   (1e8 ± 1, 1e9, 1, `u64::MAX`) on both legs and both dimensions with the documented message (e02-e06, e10), and
   does not weaken the existing checks: kind/schema and trust-class errors still come first (e07, e08, e11), the
   adapter verifier still runs at 1e8 (e12), and non-adapter evidence is unaffected (e13).
2. **Test gaps in the PR's own tests (M3, M6, M7, M9 survive the PR's 4 new tests).** The refusal tests only use
   scale 1e6, so `!=` → `<` passes them (M3, L254-263); a refusal case above 1e8 (e.g. 1e9) would pin it. No test pins
   the guard after the adapter kind/schema check (M6, M7, minor) or the leg label in the message (M9, L323-327).
3. **Scope observation.** The guard checks the scale, not the unit: a context with a different `valuation_unit_id`
   at 1e8 is accepted on both legs (e09, L142/L174), while the Chainlink verifier binds both (e15, e16). Unit ids are
   opaque 48-byte values in this crate, so this is a suggestion, not a defect.

## Deviations

- Edge tests run inside each adapter's `mod tests` via one included file + a 2-line shim, because the PR's dispatch-case helpers are private to those modules.
- "Edge tests at merge base" = base `lib.rs` + the PR's test modules (the red tree), because the dispatch-case helpers only exist in the PR's tests.
- The card's "94 passed" is the `src/lib.rs` unittests binary; the crate total is 101 with the 7 integration tests (both reported).
- Red runs use `--no-fail-fast`, so a failing unittests binary does not hide the integration-test counts.
- `cargo fmt --check` on stable prints 208 warnings for nightly-only `rustfmt.toml` options; graded on rc 0 and 0 non-warning lines.
- The trial merge (`db5e5d9a…`) is local and not pushed.
- Runs were on the second operator host, where the pinned rust image was already present; nothing was pulled by the runner.
