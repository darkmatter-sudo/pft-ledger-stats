
// ---- review-only edge cases for PR #964 (darkmatter-sudo review, AI-assisted); appended by mutants.sh ----
mod review_edge_pr964 {
    use super::*;

    // E1 boundary: a member exactly AT the K = 300 budget (2_904 points) is kept and rescales to exactly the
    // K = 1 budget (512 points) - still kept; one thousandth of a point over (2_904_001) must stay strictly over
    // after the downward rescale (ceil -> 512_001) and drop on its next zero-cost event.
    #[test]
    fn review_edge_e1_exact_budget_boundary_survives_downward_rescale() {
        let base = PeerChargeConfig::default();
        let k300 = base.for_coin_keys(300);
        let k1 = base.for_coin_keys(1);
        assert_eq!((k300.drop_threshold, k1.drop_threshold), (2_904, 512));

        let mut at = PeerChargeTracker::new(k300);
        for _ in 0..2_904 {
            assert_eq!(at.charge(PeerCharge::Valid, 1_000), ChargeResult::Keep);
        }
        assert_eq!(at.score, 2_904_000);
        at.update_config(k1, 1_000);
        assert_eq!(at.score, 512_000);
        assert_eq!(at.charge(PeerCharge::Requested, 1_000), ChargeResult::Keep);

        let mut over = PeerChargeTracker::new(k300);
        over.last_ms = 1_000;
        over.score = 2_904_001;
        over.update_config(k1, 1_000);
        assert_eq!(over.score, 512_001);
        assert_eq!(over.charge(PeerCharge::Requested, 1_000), ChargeResult::ShouldDrop);
    }

    // E2 K removal to 1 on a live transport: K = 300 -> 0 clamps to K = 1 (threshold 512, decay 128/s) and the
    // member's in-budget score is rescaled with ceil (601_000 * 512 / 2_904 -> 105_962); a two-step removal
    // (300 -> 150 -> 1) ends within one thousandth of the one-step value and never below it.
    #[test]
    fn review_edge_e2_k_removal_to_one_rescales_and_clamps() {
        let mut a = server(0, TransportConfig::default());
        let mut member = server(1, TransportConfig::default());
        a.set_view_members(BTreeSet::from([id(0), id(1)]));
        let (addr, _) = connect(&mut a, &mut member);
        a.set_active_coin_keys(300);
        assert_eq!(a.peers[&addr].charges.config().drop_threshold, 2_904);
        a.peers.get_mut(&addr).unwrap().charges.config.decay_per_sec = 0;
        a.peers.get_mut(&addr).unwrap().charges.score = 601_000;
        let k0 = a.peers[&addr].charges.config(); // K = 300, decay frozen: start of the two-step comparison

        a.set_active_coin_keys(0);
        assert_eq!(a.active_coin_keys(), 1);
        assert_eq!(a.effective_charges().drop_threshold, 512);
        assert_eq!(a.effective_charges().decay_per_sec, 128);
        assert_eq!(a.peers[&addr].charges.config().drop_threshold, 512);
        let one_step = a.peers[&addr].charges.score;
        assert_eq!(one_step, 105_962);

        let base = PeerChargeConfig::default();
        let mut two = PeerChargeTracker::new(k0);
        two.last_ms = 1_000;
        two.score = 601_000;
        let mut k150 = base.for_coin_keys(150);
        k150.decay_per_sec = 0;
        let mut k1 = base.for_coin_keys(1);
        k1.decay_per_sec = 0;
        two.update_config(k150, 1_000);
        two.update_config(k1, 1_000);
        assert!(two.score >= one_step && two.score <= one_step + 1, "two-step {} vs one-step {}", two.score, one_step);
    }

    // E3 restart: a freshly started transport (no memory of the previous process) given the same view, coin
    // participants and K must grant a connected non-view coin holder the K-scaled allowance and an unrelated
    // stranger the base allowance, whichever order the setters run in.
    #[test]
    fn review_edge_e3_restart_setter_order_parity() {
        for coin_first in [true, false] {
            let mut a = server(0, TransportConfig::default());
            let mut holder = server(1, TransportConfig::default());
            let mut stranger = server(2, TransportConfig::default());
            let (holder_addr, _) = connect(&mut a, &mut holder);
            let (stranger_addr, _) = connect(&mut a, &mut stranger);
            a.set_view_members(BTreeSet::from([id(0)]));
            if coin_first {
                a.set_coin_participants(BTreeSet::from([id(1)]));
                a.set_active_coin_keys(300);
            } else {
                a.set_active_coin_keys(300);
                a.set_coin_participants(BTreeSet::from([id(1)]));
            }
            assert_eq!(a.active_coin_keys(), 300, "coin_first={coin_first}");
            assert!(!a.is_member(id(1)), "coin_first={coin_first}");
            assert_eq!(a.peers[&holder_addr].charges.config().drop_threshold, 2_904, "coin_first={coin_first}");
            assert_eq!(a.peers[&stranger_addr].charges.config().drop_threshold, 512, "coin_first={coin_first}");
        }
    }
}
