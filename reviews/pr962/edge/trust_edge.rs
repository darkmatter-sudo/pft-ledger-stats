
// ---- Review-only edge cases for PR #962 (darkmatter-sudo review; not part of the PR, never pushed upstream).
// Appended to crates/consensus_cobalt/src/v2/sync_tests.rs by the review scripts, so they run inside the
// v2::slots_tests::sync_tests module and reuse its helpers (node, fee, val, proof, frame, genesis, six, uniform).
mod review_edge_pr962 {
    use super::*;
    use crate::v2::sync::PruneOutcome;
    use crate::v2::wire::SignedTrustView;

    /// Proposes and proves slots 1..=n_slots on `n`, finalizes them at z = n_slots * STEP and runs the first
    /// (compacting) prune, which rebuilds the engine through rebuild_from_snapshot (TrustStored::AlreadyVerified).
    fn finalize(n: &mut SlotsEngine<'static>, n_slots: u64) -> (u64, Vec<(u64, Value)>, Digest) {
        let mut prev = START;
        let mut listed = Vec::new();
        for k in 1..=n_slots {
            let a = fee(k, prev, k);
            let d = a.digest().unwrap();
            let v = val(&a, k * STEP);
            n.propose(a).unwrap();
            proof(n, k, v);
            listed.push((k, v));
            prev = d;
        }
        let z = n_slots * STEP;
        let rebuilds = n.rebuild_count();
        assert!(n.mark_block_final_changed(z, listed.clone()).unwrap());
        assert_eq!(n.prune_finalized_outcome().unwrap(), PruneOutcome::Compacted);
        assert_eq!(n.rebuild_count(), rebuilds + 1, "the compacting prune must go through one rebuild");
        (z, listed, prev)
    }

    fn cold(stored: &StoredState, z: u64) -> Result<(SlotsEngine<'static>, Vec<Outbound>), Error> {
        SlotsEngine::from_stored_state_at(genesis(), &six().keys[0], &[], stored, &|_| true, z)
    }

    fn cold_plain(stored: &StoredState) -> Result<(SlotsEngine<'static>, Vec<Outbound>), Error> {
        SlotsEngine::from_stored_state(genesis(), &six().keys[0], &[], stored, &|_| true)
    }

    fn flip(bytes: &mut [u8], at: usize) {
        bytes[at] ^= 0x01;
    }

    /// The byte encodings node::cobalt_v2_runtime::encode_snapshot writes to disk for these fields.
    fn encoded(s: &StoredState) -> Vec<Vec<u8>> {
        let mut out = s.stored_frames.clone();
        out.extend(s.views.iter().map(TrustView::encode));
        out.extend(s.signed_views.values().map(SignedTrustView::encode));
        out.extend(s.known_keys.values().map(|pk| pk.to_vec()));
        out.extend(s.operator_yeses.iter().map(|a| a.encode().unwrap()));
        out
    }

    /// E1: tampered signatures. After an in-memory AlreadyVerified rebuild, live peer input is still verified:
    /// a vote whose ML-DSA-87 signature has one flipped bit is rejected with Error::Signature, costs at least one
    /// verification, changes nothing, and the untampered vote is then accepted. On disk, a flipped bit in the first
    /// or last signature byte of the first, a middle and the last stored frame is rejected by BOTH cold-load
    /// entries (from_stored_state and from_stored_state_at), whose second internal pass runs AlreadyVerified.
    #[test]
    fn review_edge_e1_tampered_signatures_rejected_after_already_verified_rebuild() {
        let mut n = node(0, uniform(0));
        let (z, _, prev) = finalize(&mut n, 10);

        // Live: slot 11 vote from peer 1, tampered then clean.
        let a = fee(11, prev, 11);
        let v = val(&a, 11 * STEP);
        n.propose(a).unwrap();
        let good = frame(1, 11, ValueFinish { round: 0, value: v });
        let mut bad = good.clone();
        let last = bad.len() - 1;
        flip(&mut bad, last);
        let state_before = n.stored_state();
        let verifies_before = n.sig_verify_count();
        assert!(matches!(n.receive(&bad), Err(Error::Signature(_))));
        assert!(n.sig_verify_count() > verifies_before, "live intake must run ML-DSA-87 verification");
        assert_eq!(n.stored_state(), state_before, "a rejected frame must change nothing");
        n.receive(&good).unwrap();
        assert!(n.stored_state().stored_frames.contains(&good));

        // Disk: control first, then single-bit flips.
        let stored = n.stored_state();
        assert!(cold(&stored, z).is_ok(), "control: the untampered snapshot must load");
        let frames = stored.stored_frames.len();
        assert!(frames >= 3);
        for idx in [0, frames / 2, frames - 1] {
            let len = stored.stored_frames[idx].len();
            for at in [len - ML_DSA_87_SIGNATURE_BYTES, len - 1] {
                let mut t = stored.clone();
                flip(&mut t.stored_frames[idx], at);
                assert!(matches!(cold(&t, z), Err(Error::Signature(_))), "at: frame {idx} byte {at}");
                assert!(matches!(cold_plain(&t), Err(Error::Signature(_))), "plain: frame {idx} byte {at}");
            }
        }
    }

    /// E2: tampered SignedTrustView restoration, for a PEER's stored view (the PR's own test covers the owner's).
    /// The peer view survives the AlreadyVerified rebuild unchanged; on cold load a flipped signature bit, a view
    /// carrying another validator's signature, and a valid view filed under another owner id are each rejected by both
    /// entries; the rebuilt engine rejects a live View frame with a flipped envelope-signature bit and keeps the
    /// stored peer view.
    #[test]
    fn review_edge_e2_tampered_peer_signed_view_rejected_on_restore() {
        let ids = &six().ids;
        let mut n = node(0, uniform(0));
        let peer_view = uniform(1).sign(&six().keys[1]).unwrap();
        n.receive(&frame(1, 0, View(peer_view.clone()))).unwrap();
        assert_eq!(n.signed_views()[&ids[1]], peer_view);
        let (z, _, _) = finalize(&mut n, 10);
        assert_eq!(n.signed_views()[&ids[1]], peer_view, "rebuild must keep the peer view");

        let stored = n.stored_state();
        assert_eq!(stored.signed_views[&ids[1]], peer_view);
        assert!(cold(&stored, z).is_ok(), "control: the untampered snapshot must load");

        // A: one flipped bit in the peer view's signature.
        let mut raw = peer_view.encode();
        let last = raw.len() - 1;
        flip(&mut raw, last);
        let forged = SignedTrustView::decode_approved_unchecked(&raw).unwrap();
        let mut a = stored.clone();
        a.signed_views.insert(ids[1], forged);
        assert!(matches!(cold(&a, z), Err(Error::Signature(_))));
        assert!(matches!(cold_plain(&a), Err(Error::Signature(_))));

        // B: validator 2's view carrying validator 1's signature, filed under validator 2. TrustView::sign refuses a
        // key that does not belong to the view's owner (WrongSigner), so the envelope is assembled from bytes:
        // validator 2's payload + the signature validator 1 made over its own view.
        assert!(stored.known_keys.contains_key(&ids[2]));
        assert_eq!(uniform(2).sign(&six().keys[1]).err(), Some(Error::WrongSigner));
        let mut raw = uniform(2).encode();
        let peer_raw = peer_view.encode();
        raw.extend_from_slice(&peer_raw[peer_raw.len() - ML_DSA_87_SIGNATURE_BYTES..]);
        let cross = SignedTrustView::decode_approved_unchecked(&raw).unwrap();
        let mut b = stored.clone();
        b.signed_views.insert(ids[2], cross);
        assert!(matches!(cold(&b, z), Err(Error::Signature(_))));
        assert!(matches!(cold_plain(&b), Err(Error::Signature(_))));

        // C: validator 1's valid view filed under validator 2's id.
        let mut c = stored.clone();
        c.signed_views.insert(ids[2], peer_view.clone());
        assert_eq!(cold(&c, z).err(), Some(Error::InvalidView));
        assert_eq!(cold_plain(&c).err(), Some(Error::InvalidView));

        // Live, on the rebuilt engine.
        let mut live = frame(1, 0, View(peer_view.clone()));
        let end = live.len() - 1;
        flip(&mut live, end);
        assert!(matches!(n.receive(&live), Err(Error::Signature(_))));
        assert_eq!(n.signed_views()[&ids[1]], peer_view);
    }

    /// E3: byte-identical no-op pruning on a 50-pruned-slot store. Five rounds of repeated finalization (empty and
    /// full listing) and prune leave every on-disk byte encoding, the whole StoredState, the full memory snapshot,
    /// the rebuild count and the verify count unchanged. After a cold restart from that snapshot the first prune
    /// is also Unchanged and the restored state is byte-identical.
    #[test]
    fn review_edge_e3_noop_prune_is_byte_identical_on_50_pruned_slots() {
        let mut n = node(0, uniform(0));
        let (z, listed, _) = finalize(&mut n, 50);
        let before = n.stored_state();
        assert_eq!(before.pruned_slots.len(), 50);
        let bytes = encoded(&before);
        let memory = n.full_memory_snapshot();
        let rebuilds = n.rebuild_count();
        let verifies = n.sig_verify_count();
        for _ in 0..5 {
            assert!(!n.mark_block_final_changed(z, []).unwrap());
            assert!(!n.mark_block_final_changed(z, listed.clone()).unwrap());
            assert_eq!(n.prune_finalized_outcome().unwrap(), PruneOutcome::Unchanged);
        }
        let after = n.stored_state();
        assert_eq!(encoded(&after), bytes);
        assert_eq!(after, before);
        assert_eq!(n.full_memory_snapshot(), memory);
        assert_eq!(n.rebuild_count(), rebuilds);
        assert_eq!(n.sig_verify_count(), verifies);

        let (mut restored, sends) = cold(&before, z).unwrap();
        assert!(sends.is_empty());
        assert_eq!(restored.prune_finalized_outcome().unwrap(), PruneOutcome::Unchanged);
        assert_eq!(encoded(&restored.stored_state()), bytes);
        assert_eq!(restored.full_memory_snapshot(), memory);
    }
}
