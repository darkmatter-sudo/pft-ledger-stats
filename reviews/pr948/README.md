# PR #948 review: Cobalt V2 validator reconnection and standing connections

Independent, reproducible Linux review of
[postfiatorg/postfiatl1v2 PR #948](https://github.com/postfiatorg/postfiatl1v2/pull/948)
("fix(cobalt-v2): reconnect lost validators and keep standing connections (COB-5, COB-20)", goodalexander).
The PR changes five files (+1031 -51): redial backoff for configured peers, a reset rule tied to how long a
connection stood, a 60 s delay after an identity mismatch, cancellation of every path to a removed member, a
per-connection digest history so only a repeated live vote is charged as a duplicate (COB-20 (3)), and a rule
that an outbound handshake never replaces a standing connection (COB-5 (1)).

Everything ran in throwaway, memory- and CPU-capped Docker containers with `--network none`. No live node, key,
wallet or RPC was touched. Upstream stays read-only: the only write to postfiatl1v2 is one COMMENT review on the PR.
The PR was squash-merged as `921b5f79f2a6b4b89acb73aa4835e0ac3d39a187` (parent = the main pin below) while this
review ran; `fresh-clone.sh` checks that the merge carries the five files byte for byte as reviewed.

| Pin | Commit |
| --- | --- |
| PR head (reviewed) | `23a9c76efaefd4336d278494edcaf428932c8f29` |
| PR base (= merge base) | `a961448956be9e422aa243d193bc9ca163aeee83` |
| main at review request | `b4da46a620cb6511a2dbaa021102fcc1ea825009` |
| squash merge on main | `921b5f79f2a6b4b89acb73aa4835e0ac3d39a187` |

## Files

| File | What it does |
| --- | --- |
| `build.sh` | Pins and five-file diff check, toolchain from `rust-toolchain.toml` (1.95.0), `cargo fetch --locked`, then base and head test-binary builds with `--locked --offline`, `CARGO_BUILD_JOBS=1`, `--memory 4500m --memory-swap 4500m --cpus 3`; in-container cgroup readback; exit code, wall time and SHA256 per binary. |
| `tests.sh` | A: head transport and runtime suites, counted and run in full. B: base-red/head-green (PR test items spliced into base). C: review-only edge tests at head. D: review-only redial test at base. Test containers `--cpus 2`, same memory cap. |
| `splice.py` | Copies named test items from the head test module into the base copy (used by B, C, D). |
| `edge/network_edge.rs`, `edge/runtime_edge.rs`, `edge/base_redial.rs` | Review-only tests, not part of the PR. |
| `run.sh` | The whole `cobalt_v2_six_process` test file, `--test-threads 1`, 10x `--cpus 2` and 10x `--cpus 4` interleaved, same memory cap, 1800 s timeout per run. |
| `fresh-clone.sh` | Anonymous clone of this repo at a pinned commit: `sha256sum -c SHA256SUMS`, run table recount, anonymous postfiatl1v2 clone (pins, diff, squash merge, every head line cited below), every file of this folder as a pinned raw URL, review state. |
| `logs/01-build.log`, `logs/build/` | Recorded build stage and per-build cargo output. |
| `logs/02-tests.log`, `logs/tests/` | Recorded test stage (A-D) and per-build cargo output. |
| `logs/03-run.log`, `logs/results.tsv`, `logs/tests.txt`, `logs/runs/` | Recorded six-process runs: summary, one row per run, the 7 tests in the file, one redacted transcript per run. |
| `SHA256SUMS` | Checksums of every other file in this folder. |

The three logs are one recorded chain (2026-12-30 11:55Z-14:04Z) from a frozen copy of commit
`c0f2a842213b007f524f81fbb6202756bea564d4`; each log header lists SHA256 prefixes of the scripts it ran, and
they match the committed files (`build.sh=617f2840a9ce9f07`, `tests.sh=949a9f17278cfc60`, `run.sh=1fbb157adacbb71e`).
Each log ends `RESULT fails=0` (`01-build.log:98`, `02-tests.log:185`, `03-run.log:66`).

## Results

### Resource caps (read back inside the containers)

| Cap | Script | Readback |
| --- | --- | --- |
| build: memory 4500m, swap 0, 3 CPUs, `CARGO_BUILD_JOBS=1`, `--network none` | `build.sh` | `01-build.log:43-44` `memory.max=4718592000 memory.swap.max=0 cpu.max=300000 100000` |
| tests: memory 4500m, swap 0, 2 CPUs, `--network none` | `tests.sh` | `02-tests.log:7` `4718592000 0 200000 100000` |
| six-process: memory 4500m, swap 0, 2 or 4 CPUs, `--network none`, 1800 s timeout | `run.sh` | `03-run.log:14`, `:16` (cpus 2), `:19` (cpus 4), `:57-58` |

### Builds (`01-build.log`)

| Build | Line | rc | wall |
| --- | --- | --- | --- |
| head postfiat-network lib tests | 48 | 0 | 380 s |
| head postfiat-node lib tests | 54 | 0 | 1723 s |
| head `cobalt_v2_six_process` | 60 | 0 | 363 s |
| base postfiat-network lib tests | 66 | 0 | 9 s |
| base postfiat-node lib tests | 72 | 0 | 367 s |

### Suite counts vs the PR's claim (`02-tests.log`)

| Suite | Claimed | Listed | Run |
| --- | --- | --- | --- |
| `cobalt_v2::tests::` (transport) | 49 | 49 (`:11`) | `ok. 49 passed; 0 failed` (`:13`) |
| `cobalt_v2_runtime::tests::` (runtime) | 48 | 48 (`:16`) | `ok. 48 passed; 0 failed` (`:18`) |

### Base-red / head-green (`02-tests.log:102-149`)

21 PR tests (plus 2 helpers) were spliced into base. 14 do not compile at base (they use new APIs such as
`ConfiguredPeer`, `REDIAL_INTERVAL`, `disconnect_id`), 6 compile and FAIL at base, 1 passes at base. All 21 pass
at head. Every compile error was checked to lie inside a spliced test item (`:61`, `:83`).

| Repair | Test | Base | Head | Line |
| --- | --- | --- | --- | --- |
| redial backoff | `retries_double_until_a_connection_stands_for_a_timeout` | COMPILE-RED | PASS | 145 |
| redial backoff | `one_handshake_slot_rotates_across_due_peers` | COMPILE-RED | PASS | 147 |
| redial backoff | `periodic_sync_redials_a_lost_member_and_resumes_the_interrupted_request` | COMPILE-RED | PASS | 149 |
| redial backoff | review-only `review_base_redial_lost_dialed_member_comes_back_without_a_new_connect` | FAIL `cobalt_v2_runtime.rs:4147` "dialer did not redial the lost member within 8 s" | PASS (`:170`) | 180-181 |
| COB-5 (1) | `later_higher_id_dial_does_not_close_the_confirmed_lower_id_connection` | FAIL `tests.rs:2193` | PASS | 108 |
| COB-5 (1) | `pinned_dial_is_unique_by_identity_even_at_a_different_address` | FAIL `tests.rs:2210` | PASS | 111 |
| COB-5 (1) | `anonymous_reverse_dial_cannot_evict_a_confirmed_higher_id_listener` | FAIL `tests.rs:2274` | PASS | 117 |
| COB-5 (1) | `closed_socket_is_retired_before_a_ready_dial_is_admitted` | PASS (green at base) | PASS | 120 |
| COB-20 (3) | `duplicate_charge_preserves_the_ordinary_coin_point_and_non_coin_penalty` | FAIL `tests.rs:405` | PASS | 105 |
| COB-20 (3) | `first_live_check_batch_after_catch_up_is_ordinary_but_repeats_are_penalized` | FAIL `tests.rs:2247` | PASS | 114 |
| COB-20 (3) | `signing_a_live_check_again_still_costs_the_duplicate_price` | FAIL `cobalt_v2_runtime.rs:4154` | PASS | 126 |
| COB-20 (3) | `live_vote_history_remembers_a_full_rotation_and_evicts_the_oldest` | COMPILE-RED | PASS | 103 |
| identity mismatch | `a_different_identity_at_the_listener_delays_the_next_attempt` | COMPILE-RED | PASS | 143 |
| member removal | `removal_by_id_cancels_a_dial_and_an_inbound_waiting_for_confirmation` | COMPILE-RED | PASS | 122 |
| member removal | `pending_address_distinguishes_expected_learned_and_confirmed_ids` | COMPILE-RED | PASS | 124 |
| member removal | `removal_by_old_inbound_socket_survives_redial` | COMPILE-RED | PASS | 129 |
| member removal | `removal_by_id_stops_anonymous_dial_to_configured_listener` | COMPILE-RED | PASS | 131 |
| member removal | `removal_rejects_a_listener_occupied_by_an_unidentified_or_different_dial` | COMPILE-RED | PASS | 133 |
| member removal | `removal_by_pending_address_cancels_other_paths_for_a_nonmember` | COMPILE-RED | PASS | 135 |
| member removal | `removal_on_pruning_the_last_active_view_stops_retries` | COMPILE-RED | PASS | 137 |
| member removal | `configured_peer_survives_inbound_loss_until_removed_by_either_address` | COMPILE-RED | PASS | 139 |
| member removal | `configured_addresses_are_unique_and_never_target_self` | COMPILE-RED | PASS | 141 |

### Review-only edge tests (`02-tests.log:152-180`, files in `edge/`)

| Test | Clause | Head |
| --- | --- | --- |
| `review_edge_n1_resigned_vote_is_a_repeat_but_a_changed_last_payload_byte_is_new` | digest cache: a re-signed vote is a repeat, a changed last payload byte is new | PASS (`:160`) |
| `review_edge_n2_history_is_per_connection` | digest cache: history is per connection | PASS (`:162`) |
| `review_edge_r1_reset_boundary_is_exactly_one_timeout` | reset: a connection that stood exactly `peer_timeout` resets the delay to 2 s | PASS (`:164`) |
| `review_edge_r2_second_loss_without_a_connection_does_not_push_the_retry_back` | reset / backoff | PASS (`:166`) |
| `review_edge_r3_mismatch_delay_stays_capped_until_a_connection_stands` | identity mismatch | PASS (`:168`) |
| `review_base_redial_lost_dialed_member_comes_back_without_a_new_connect` | redial backoff (base APIs only) | PASS at head (`:170`), FAIL at base (`:180-181`) |

### Six-process runs (`03-run.log`, `results.tsv`, `runs/`)

Each run executes the whole file (7 tests, `tests.txt`) in a fresh container.

| CPUs | Runs | Pass | Fail | Median wall | Line |
| --- | --- | --- | --- | --- | --- |
| 2 | 10 | 10 | 0 | 202 s | `03-run.log:61` |
| 4 | 10 | 10 | 0 | 138.5 s | `03-run.log:62` |

No test failed in any run, so there are no failure lines to quote (`03-run.log:63` lists none).

## Clause audit (head `23a9c76e` line numbers)

R = `crates/node/src/cobalt_v2_runtime.rs`, N = `crates/network/src/cobalt_v2.rs`,
H = `crates/network/src/cobalt_v2/handshake.rs`. `fresh-clone.sh` re-reads every cited line from an anonymous clone.

| Clause | Head implementation | Tests / result |
| --- | --- | --- |
| backoff | `ConfiguredPeer` R326; `REDIAL_INTERVAL` 2 s R335, `MAX_REDIAL_INTERVAL` 60 s R336; `attempted()` doubles and clamps to 2..60 s R342; `due()` R361 (no connection and `delay` elapsed since `last_attempt`) | `retries_double...` (base COMPILE-RED, head PASS, `02-tests.log:145`); review-only base_redial (base FAIL, head PASS, `:180`) |
| reset | `lost()` sets `last_attempt = now` R349 and resets `delay` to 2 s only if the connection stood >= `peer_timeout` R350-351, else keeps `max(delay, 2 s)` R353; called from `retain_connected` R968 | edge R1 (exact boundary, `:164`), R2 (second loss without a connection, `:166`) |
| identity mismatch | transport records `(addr, expected)` for a pinned handshake that fails `PermissionDenied` N749-751, cleared at the start of each `authenticate` N722; runtime drains them in `redial_missing` R928 and sets that listener's delay to 60 s R932 | `a_different_identity_at_the_listener_delays_the_next_attempt` (base COMPILE-RED, `:143`); edge R3 (`:168`) |
| member removal | `refresh_members` drops non-members from `configured_peers` R786 and disconnects both the listener R790 and the identity R791; `disconnect(addr)` maps an inbound or recent socket to its member R838 and removes the configured peer R848; transport `disconnect_id` cancels dials and pending handshakes by expected OR learned remote id N653 (needs H87/H91 `pub(super)`) | `removal_*` x5 and `configured_*` x2 runtime (base COMPILE-RED, `:129-141`); `removal_by_id_cancels...` and `pending_address...` network (base COMPILE-RED, `:122-124`) |
| digest cache | per-connection `live_votes` history N299; key = first 16 bytes of SHA3-256 over the frame minus the ML-DSA-87 signature bytes N318-320, so a re-signed vote is a repeat; FIFO bound `RECENT_LIVE_VOTES` 4096 N31, N324; only a repeated LIVE copy keeps the `Duplicate` charge, other duplicates become `Requested` N958; computed only for live votes N1128 | `live_vote_history...` (base COMPILE-RED, `:103`), `duplicate_charge...`, `first_live_check_batch...`, `signing_a_live_check_again...` (base FAIL, `:105`, `:114`, `:126`); edge N1, N2 (`:160`, `:162`) |
| standing handshake | COB-5 (1): an authenticated OUTBOUND handshake never replaces a standing connection for the same id N781; `dial()` returns `WouldBlock` only when the occupant is the expected id, else `AddrInUse` N596-599; the handshake pool counts only client handshakes N615; `authenticate` runs after reads so closed sockets are retired first N1159; the runtime treats `WouldBlock` as "no attempt, no rotation turn" R895, R951; rotation after `last_dialed` R945 | `later_higher_id...`, `pinned_dial_unique...`, `anonymous_reverse_dial...` (base FAIL, `:108`, `:111`, `:117`); `closed_socket_is_retired_before_a_ready_dial_is_admitted` green at base (`:120`, review point 2) |

## Review points (observations, not blockers)

1. The identity-mismatch delay can be skipped on a sync error: `poll` returns at `self.sync(&new)?` R1225 before
   `redial_missing` R1226, and the next `poll_for` clears `identity_mismatches` in `authenticate` N722 before
   refilling it, so a mismatch recorded in that poll never sets the 60 s delay; that peer keeps its normal backoff.
   Low impact (needs a sync error in the same poll); draining the mismatches before `sync` would close it.
2. `closed_socket_is_retired_before_a_ready_dial_is_admitted` passes at base too, so it does not guard the
   reordering at N1157-1159; a variant that fails at base would pin that change.
3. Redial backoff had only compile-red evidence (every PR backoff test uses `ConfiguredPeer`/`REDIAL_INTERVAL`); the
   review-only base-compatible test shows the behaviour itself: base never redials a lost dialed member within 8 s,
   head does.

## Deviations and limits

- Test time: the recorded chain took 2 h 9 min (11:55Z-14:04Z, builds included; the 20 six-process runs sum to
  3452 s in `results.tsv`). All build and test work for this review, including unpublished development runs,
  ran between 09:39Z and 14:04Z on 2026-12-30, inside the ~6 h budget.
- Development runs before the recorded chain found harness problems (a shared target dir linking a stale base
  library, compile errors outside spliced items); fixed in `e822c45`, `eac841f` and `c0f2a84` before recording.
  Only the recorded chain is published.
- Builds run at `-j1` (`CARGO_BUILD_JOBS=1`): the node crate's lib and lib-test compiled in parallel exceed the
  4500m memory cap.
- COMPILE-RED tests show that base lacks the API, not the behaviour; where a behavioural red was possible with base
  APIs it is given (6 ASSERT-RED tests plus the review-only redial test).
- `fresh-clone.sh` does not rebuild (builds take ~45 min at `-j1`); it checks the published logs by checksum and
  re-reads every pin and cited head line from anonymous clones.

## Reproduce

```bash
git clone https://github.com/postfiatorg/postfiatl1v2.git l1
bash build.sh l1 scratch out            # >= 20 GiB free, local image rust:1.95.0-bookworm
bash tests.sh l1 scratch out tests-out
bash run.sh out/bin run-out 10
bash fresh-clone.sh <pft-ledger-stats commit> [<review id>]
```
