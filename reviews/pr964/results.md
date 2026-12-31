# PR #964 review: result tables

Rebuilt by `tables_pr964.py` from these inputs:

- `map.tsv` sha256 `f122e879254db746d2700722208508ffd5f013da04041a41214d0b64203b892a`
- `logs/redgreen.tsv` sha256 `c96a1be1862b7269d25177b6c95215c69b26bc283924ba7195ec7fc522d3cd90`
- `logs/counts.tsv` sha256 `85ee363feaba0486430d5b49985e3b43fb80487f99c8a8cf5c896c06d2e5b013`
- `logs/06-mutants.log` sha256 `ec6ddf99b7a0b418089320574850b0994c377ef2c670dd692adac06a9708a18d`

## Item map

| Item | Source | Kind | Role | Function / test | Head file:line | Target | At base |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | production | `gets_scaled_charges` | `crates/network/src/cobalt_v2.rs:584` | - | no (new) |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | production | `set_view_members` | `crates/network/src/cobalt_v2.rs:588` | - | yes |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | production | `set_coin_participants` | `crates/network/src/cobalt_v2.rs:619` | - | no (new) |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | production | `set_active_coin_keys` | `crates/network/src/cobalt_v2.rs:647` | - | yes |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | production | `meter_stranger` | `crates/network/src/cobalt_v2.rs:358` | - | yes |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | test (body) | `followup_955_1_only_members_get_k_scaled_allowance` | `crates/network/src/cobalt_v2/tests.rs:2680` | postfiat-network --lib | no (new) |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | test (body (updated)) | `connection_point_allowances_scale_with_active_coin_keys_removal_and_restart` | `crates/node/src/cobalt_v2_runtime.rs:4975` | postfiat-node --lib | yes |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | test (companion r1 point 2) | `review_964_point2_coin_holder_outside_view_keeps_k_scaled_allowance` | `crates/network/src/cobalt_v2/tests.rs:2832` | postfiat-network --lib | no (new) |
| 1 | #955 #1 COB-20 K-scaled allowance only for members | production | test (companion r2 point 2a) | `review_964_r2_point2a_non_view_coin_holder_remembers_penalty_across_disconnect` | `crates/network/src/cobalt_v2/tests.rs:2926` | postfiat-network --lib | no (new) |
| 2 | #955 #2 COB-20 multi-subset holder + 5-round catch-up burst | test-only | test (body) | `followup_955_2_multi_subset_and_five_round_catchup_exceeds_old_512_limit` | `crates/network/src/cobalt_v2/tests.rs:2754` | postfiat-network --lib | no (new) |
| 3 | #955 #3 COB-20 downward K removal rescales scores | production | production | `update_config` | `crates/network/src/cobalt_v2.rs:210` | - | yes |
| 3 | #955 #3 COB-20 downward K removal rescales scores | production | production | `rescale_for_config` | `crates/network/src/cobalt_v2.rs:231` | - | no (new) |
| 3 | #955 #3 COB-20 downward K removal rescales scores | production | test (body) | `followup_955_3_downward_k_removal_rescales_honest_member_score_proportionally` | `crates/network/src/cobalt_v2/tests.rs:2896` | postfiat-network --lib | no (new) |
| 4 | #956 #1 COB-11 may_vote U_cap >= 255*P coupling per due PQ setting | production | production | `eval_pq_block_transition` | `crates/consensus_cobalt/src/v2/blocks.rs:378` | - | no (new) |
| 4 | #956 #1 COB-11 may_vote U_cap >= 255*P coupling per due PQ setting | production | production | `unknown_due_changes` | `crates/consensus_cobalt/src/v2/blocks.rs:416` | - | no (new) |
| 4 | #956 #1 COB-11 may_vote U_cap >= 255*P coupling per due PQ setting | production | production | `unknown_effective_changes` | `crates/consensus_cobalt/src/v2/blocks.rs:575` | - | yes |
| 4 | #956 #1 COB-11 may_vote U_cap >= 255*P coupling per due PQ setting | production | production | `may_vote` | `crates/consensus_cobalt/src/v2/blocks.rs:1071` | - | yes |
| 4 | #956 #1 COB-11 may_vote U_cap >= 255*P coupling per due PQ setting | production | test (body) | `followup_956_1_may_vote_abstains_on_pq_quota_coupling_violation` | `crates/consensus_cobalt/src/v2/blocks_tests.rs:2223` | postfiat-consensus-cobalt --lib | no (new) |
| 4 | #956 #1 COB-11 may_vote U_cap >= 255*P coupling per due PQ setting | production | test (companion r1 point 3) | `review_964_point3_illegal_pq_step_and_pair_remembered_across_later_blocks_and_replay` | `crates/consensus_cobalt/src/v2/blocks_tests.rs:2604` | postfiat-consensus-cobalt --lib | no (new) |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | production | `setting_transition_allowed_with_in_force` | `crates/consensus_cobalt/src/v2/slots.rs:348` | - | no (new) |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | production | `advance_in_force` | `crates/consensus_cobalt/src/v2/slots.rs:2815` | - | no (new) |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | production | `tick_batch` | `crates/consensus_cobalt/src/v2/slots.rs:3087` | - | yes |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | production | `pq_in_force_context` | `crates/consensus_cobalt/src/v2/slots.rs:2246` | - | no (new) |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | production | `mark_block_final_at` | `crates/consensus_cobalt/src/v2/slots.rs:2878` | - | no (new) |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | production | `genesis` | `crates/consensus_cobalt/src/v2/blocks.rs:77` | - | yes |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | test (body) | `followup_956_2_sequential_4_to_8_to_16_applies_identically_in_one_or_two_blocks` | `crates/consensus_cobalt/src/v2/blocks_tests.rs:2411` | postfiat-consensus-cobalt --lib | no (new) |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | test (body) | `followup_956_2_slots_engine_checks_pq_proof_step_against_in_force_value` | `crates/consensus_cobalt/src/v2/slots_tests.rs:5702` | postfiat-consensus-cobalt --lib | no (new) |
| 5 | #956 #2 COB-11 PQ proof step checked against the value in force | production | test (companion r2 point 1) | `review_964_r2_point1_single_open_change_per_pq_setting_and_restart_parity` | `crates/consensus_cobalt/src/v2/slots_tests.rs:6112` | postfiat-consensus-cobalt --lib | no (new) |
| 6 | #956 #3 COB-11 invalid ratified setting sets rules_known = false | production | production | `apply` | `crates/consensus_cobalt/src/v2/slots.rs:454` | - | yes |
| 6 | #956 #3 COB-11 invalid ratified setting sets rules_known = false | production | test (body) | `followup_956_3_out_of_range_ratified_setting_sets_rules_known_false` | `crates/consensus_cobalt/src/v2/slots_tests.rs:5887` | postfiat-consensus-cobalt --lib | no (new) |
| 6 | #956 #3 COB-11 invalid ratified setting sets rules_known = false | production | test (companion r2 point 3) | `review_964_r2_point3_slot_state_apply_sets_rules_known_false_on_illegal_pq_step_and_out_of_range` | `crates/consensus_cobalt/src/v2/slots_tests.rs:6387` | postfiat-consensus-cobalt --lib | no (new) |
| 7 | #957 #1 apply_post_c_block skips trust-view decode when empty | production | production | `apply_post_c_block` | `crates/consensus_cobalt/src/v2/start_state.rs:1689` | - | yes |
| 7 | #957 #1 apply_post_c_block skips trust-view decode when empty | production | test (body) | `followup_957_1_apply_post_c_block_skips_trust_view_decode_when_empty` | `crates/consensus_cobalt/src/v2/handover_tests.rs:5252` | postfiat-consensus-cobalt --lib | no (new) |

## Red-green (each PR test alone: base with only the PR test files spliced in, and head)

| Item | Kind | Result | Base | Head | Test |
| --- | --- | --- | --- | --- | --- |
| 1 | production | ASSERT-RED | FAIL | PASS | `cobalt_v2::tests::followup_955_1_only_members_get_k_scaled_allowance` |
| 2 | test-only | GREEN-AT-BASE (test-only item) | PASS | PASS | `cobalt_v2::tests::followup_955_2_multi_subset_and_five_round_catchup_exceeds_old_512_limit` |
| 3 | production | ASSERT-RED | FAIL | PASS | `cobalt_v2::tests::followup_955_3_downward_k_removal_rescales_honest_member_score_proportionally` |
| 1 | production | COMPILE-RED | COMPILE-RED | PASS | `cobalt_v2::tests::review_964_point2_coin_holder_outside_view_keeps_k_scaled_allowance` |
| 1 | production | COMPILE-RED | COMPILE-RED | PASS | `cobalt_v2::tests::review_964_r2_point2a_non_view_coin_holder_remembers_penalty_across_disconnect` |
| - | other PR test | COMPILE-RED | COMPILE-RED | PASS | `cobalt_v2::tests::review_964_r2_point2a_shared_ip_prevents_penalty_laundering_and_unbanning` |
| 4 | production | ASSERT-RED | FAIL | PASS | `v2::blocks_tests::followup_956_1_may_vote_abstains_on_pq_quota_coupling_violation` |
| 5 | production | GREEN-AT-BASE | PASS | PASS | `v2::blocks_tests::followup_956_2_sequential_4_to_8_to_16_applies_identically_in_one_or_two_blocks` |
| 4 | production | ASSERT-RED | FAIL | PASS | `v2::blocks_tests::review_964_point3_illegal_pq_step_and_pair_remembered_across_later_blocks_and_replay` |
| - | other PR test | COMPILE-RED | COMPILE-RED | PASS | `v2::blocks_tests::review_964_r3_point1_two_pq_changes_same_result_in_one_or_two_blocks_and_next_ten_votes` |
| 5 | production | COMPILE-RED | COMPILE-RED | PASS | `v2::slots_tests::followup_956_2_slots_engine_checks_pq_proof_step_against_in_force_value` |
| 6 | production | ASSERT-RED | FAIL | PASS | `v2::slots_tests::followup_956_3_out_of_range_ratified_setting_sets_rules_known_false` |
| - | other PR test | COMPILE-RED | COMPILE-RED | PASS | `v2::slots_tests::review_964_point1_mark_block_final_activates_queued_yes_without_prune_halt` |
| 5 | production | COMPILE-RED | COMPILE-RED | PASS | `v2::slots_tests::review_964_r2_point1_single_open_change_per_pq_setting_and_restart_parity` |
| - | other PR test | COMPILE-RED | COMPILE-RED | PASS | `v2::slots_tests::review_964_r2_point2b_removed_coin_key_loses_allowance_on_final_block_before_prune` |
| 6 | production | ASSERT-RED | FAIL | PASS | `v2::slots_tests::review_964_r2_point3_slot_state_apply_sets_rules_known_false_on_illegal_pq_step_and_out_of_range` |
| 7 | production | COMPILE-RED | COMPILE-RED | PASS | `v2::handover_tests::followup_957_1_apply_post_c_block_skips_trust_view_decode_when_empty` |
| 1 | production | COMPILE-RED | COMPILE-RED | PASS | `cobalt_v2_runtime::tests::connection_point_allowances_scale_with_active_coin_keys_removal_and_restart` |
| - | other PR test | COMPILE-RED | COMPILE-RED | PASS | `cobalt_v2_runtime::tests::review_964_r2_point2b_runtime_drops_removed_coin_key_allowance_on_final_block_before_prune` |
| - | other PR test | GREEN-AT-BASE | PASS | PASS | `review_964_r3_point1_two_pq_changes_in_one_or_two_blocks_vote_next_ten_across_restart` |

Summary: ASSERT-RED 6, COMPILE-RED 11, GREEN-AT-BASE 3.

## Test counts at head

| suite | binary | filter | listed | passed | failed | timing_only | pr_claim | added_after_claim | removed_after_claim | wall_s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| net | head-network-lib | cobalt_v2:: | 57 | 57 | 0 | 0 | 54 | 4 | 1 | 12 |
| net-all | head-network-lib | - | 80 | 79 | 1 | 1 | - | 0 | 0 | 12 |
| cobalt | head-cobalt-lib | v2:: | 303 | 303 | 0 | 0 | 290 | 14 | 1 | 222 |
| cobalt-all | head-cobalt-lib | - | 413 | 413 | 0 | 0 | - | 0 | 0 | 232 |
| runtime | head-node-lib | cobalt_v2_runtime | 54 | 54 | 0 | 0 | 49 | 5 | 0 | 23 |
| blocks | head-node-blocks | - | 18 | 18 | 0 | 0 | 17 | 1 | 0 | 24 |
| catchup | head-node-catchup | - | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 15 |
| six_process | head-node-six_process | - | 7 | 7 | 0 | 0 | 7 | 0 | 0 | 90 |

## Review-only edge tests and mutants

| Edge test | At head | Fails under (control) |
| --- | --- | --- |
| E1 `review_edge_e1_exact_budget_boundary_survives_downward_rescale` | PASS | M1 M2 M3 |
| E2 `review_edge_e2_k_removal_to_one_rescales_and_clamps` | PASS | M1 M2 M6 |
| E3 `review_edge_e3_restart_setter_order_parity` | PASS | M4 M5 |

| Mutant | What | Killed by PR tests | Killed by edge tests | Survives |
| --- | --- | --- | --- | --- |
| M1 | update_config: no downward rescale when K shrinks (score kept as-is) | 4 | 2 | no |
| M2 | update_config: downward rescale rounds the remainder down (floor) instead of up (div_ceil) | 3 | 2 | no |
| M3 | charge: drop at score == threshold (>= instead of >) | 6 | 1 | no |
| M4 | set_coin_participants: only view members get the K-scaled allowance | 0 | 1 | PR suite |
| M5 | set_active_coin_keys: a K change rescales view members only (non-view coin participants skipped) | 0 | 1 | PR suite |
| M6 | set_active_coin_keys: K = 0 is not clamped to 1 | 1 | 1 | no |
| M7 | rescale_for_config: carried IP penalty rescaled only downward (upward transfer keeps the raw score) | 1 | 0 | no |
