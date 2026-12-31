
// ---- Review-only edge cases for PR #955 (darkmatter-sudo review; not part of the PR, never pushed upstream).
// Appended to crates/network/src/cobalt_v2/tests.rs by mutants.sh, so they run inside the cobalt_v2::tests module.
mod review_edge {
    use super::*;

    const MIB: usize = 1024 * 1024;

    /// E1: a weight exactly equal to the base threshold is not "strictly fatal" (one charge from a zero score
    /// reaches but does not exceed the threshold), so scaling must leave it unchanged and non-fatal.
    #[test]
    fn review_edge_e1_weight_equal_to_base_threshold_stays_non_fatal_after_scaling() {
        let base = PeerChargeConfig {
            malformed: 512,
            ..PeerChargeConfig::default()
        };
        for k in [1, 2, 4, 300] {
            let c = base.for_coin_keys(k);
            assert_eq!(c.malformed, 512, "K={k}");
            assert_eq!(
                PeerChargeTracker::new(c).charge(PeerCharge::Malformed, 0),
                ChargeResult::Keep,
                "K={k}"
            );
        }
    }

    /// E2: one RemoveCoinKey step (K=300 -> 299) shrinks the allowance by 8 points only; a peer that spent a
    /// full 4-round honest burst (2,400 points) at K=300 is kept after the shrink and fades out within 4 s.
    #[test]
    fn review_edge_e2_single_key_removal_keeps_a_peer_inside_the_honest_burst() {
        let d = PeerChargeConfig::default();
        let mut t = PeerChargeTracker::new(d.for_coin_keys(300));
        for _ in 0..2_400 {
            assert_eq!(t.charge(PeerCharge::Valid, 0), ChargeResult::Keep);
        }
        t.update_config(d.for_coin_keys(299), 0);
        assert_eq!(t.config().drop_threshold, 2_896);
        assert_eq!(t.charge(PeerCharge::Valid, 0), ChargeResult::Keep);
        t.update_config(d.for_coin_keys(299), 4_000);
        assert_eq!(t.score, 0);
    }

    /// E3: answer-byte metering (bytes_per_point is not scaled) gets the same K-scaled allowance. Quantified for
    /// 64 MiB answers: K=1 keeps 2 and drops the 3rd; K=300 keeps 11 (704 MiB) and drops the 12th, and the
    /// sustained paced rate grows from 128 to 726 points/s (32 MiB/s -> 181.5 MiB/s per peer).
    #[test]
    fn review_edge_e3_answer_byte_allowance_scales_with_k() {
        let d = PeerChargeConfig::default();
        for (k, kept) in [(1usize, 2usize), (300, 11)] {
            let mut t = PeerChargeTracker::new(d.for_coin_keys(k));
            for i in 0..kept {
                assert_eq!(
                    t.charge(PeerCharge::AnswerBytes(64 * MIB), 0),
                    ChargeResult::Keep,
                    "K={k} answer {i}"
                );
            }
            assert_eq!(
                t.charge(PeerCharge::AnswerBytes(64 * MIB), 0),
                ChargeResult::ShouldDrop,
                "K={k}"
            );
        }
        let k300 = d.for_coin_keys(300);
        assert_eq!(k300.decay_per_sec * d.bytes_per_point, 726 * 256 * 1024);
    }

    /// E4: extreme configs never overflow (tests build with overflow checks): K=usize::MAX, a full-u64 score
    /// and the largest elapsed time decay to zero, and a fatal charge still drops afterwards.
    #[test]
    fn review_edge_e4_extreme_k_decay_and_charge_do_not_overflow() {
        let c = PeerChargeConfig::default().for_coin_keys(usize::MAX);
        let mut t = PeerChargeTracker::new(c);
        assert_eq!(t.charge(PeerCharge::Valid, 0), ChargeResult::Keep);
        t.update_config(PeerChargeConfig::default().for_coin_keys(1), u64::MAX);
        assert_eq!(t.score, 0);
        assert_eq!(t.charge(PeerCharge::Valid, u64::MAX), ChargeResult::Keep);
        let mut t = PeerChargeTracker::new(c);
        assert_eq!(t.charge(PeerCharge::Oversized, 0), ChargeResult::ShouldDrop);
    }

    /// E5: scaling is always derived from the unscaled base, never compounded: K=300 then back to K=1 restores
    /// exactly the base effective config, and repeated K changes do not drift.
    #[test]
    fn review_edge_e5_k_round_trip_restores_the_base_config_exactly() {
        let mut a = server(0, TransportConfig::default());
        let base = a.effective_charges();
        assert_eq!(base, PeerChargeConfig::default());
        for k in [300, 4, 300, 2, 1] {
            a.set_active_coin_keys(k);
            assert_eq!(a.effective_charges(), PeerChargeConfig::default().for_coin_keys(k));
        }
        assert_eq!(a.effective_charges(), base);
    }

    /// E6: a remembered stranger score decays at the old rate until the K change, not at the new rate
    /// retroactively (update_config decays first). 1,000 points at K=1 (128/s), K -> 300 at 2 s, read at 3 s:
    /// 1,000 - 2*128 - 1*726 = 18 points left.
    #[test]
    fn review_edge_e6_update_config_decays_at_the_old_rate_up_to_the_switch() {
        let d = PeerChargeConfig::default();
        let mut t = PeerChargeTracker::new(d.for_coin_keys(1));
        for _ in 0..1_000 {
            t.charge(PeerCharge::Valid, 0);
        }
        t.update_config(d.for_coin_keys(300), 2_000);
        assert_eq!(t.score, (1_000 - 256) * 1_000);
        t.update_config(d.for_coin_keys(300), 3_000);
        assert_eq!(t.score, 18_000);
    }
}
