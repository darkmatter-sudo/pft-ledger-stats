
// ---- Review-only edge case E4 for PR #962 (darkmatter-sudo review; not part of the PR, never pushed upstream).
// Appended after edge/trust_edge.rs by m8-kill.sh. It targets mutant M8 (mutate.py), which drops
// `&& !has_prunable_checks` from the Unchanged fast path of prune_finalized_outcome (sync.rs:780-781 at head) and
// survived the PR suite and E1-E3. Live intake drops a CHECK at or below pruned_checks_through (slots.rs:3856-3860),
// but cold recovery keeps and indexes it, so the guard is reachable through a restored log.
mod review_edge_pr962_e4 {
    use super::*;
    use crate::v2::sync::PruneOutcome;

    fn expired_checks(n: &SlotsEngine<'static>, through: u64) -> usize {
        n.stored_messages()
            .iter()
            .filter(|f| matches!(parse(f).unwrap().body, Check { time, .. } if time <= through))
            .count()
    }

    /// E4: a restored log that still holds a signed CHECK at or below pruned_checks_through is compacted by the
    /// next prune (the CHECK is dropped), not reported Unchanged; the prune after that is a no-op.
    #[test]
    fn review_edge_e4_restored_expired_check_is_compacted_not_unchanged() {
        let mut n = node(0, uniform(0));
        let a = fee(1, START, 1);
        let v = val(&a, STEP);
        n.propose(a).unwrap();
        proof(&mut n, 1, v);
        assert!(n.mark_block_final_changed(STEP, [(1, v)]).unwrap());
        n.prune_finalized_outcome().unwrap();
        let mut stored = n.stored_state();
        assert_eq!(stored.pruned_checks_through, Some(STEP), "setup: CHECKs through STEP are pruned");
        assert_eq!(stored.final_block_z, Some(STEP), "setup: final block z persisted");

        // Live intake ignores a CHECK at or below pruned_checks_through.
        let late = frame(1, 0, check(STEP, &[]));
        assert!(n.receive(&late).unwrap().is_empty());
        assert_eq!(expired_checks(&n, STEP), 0, "setup: live intake must not store the expired CHECK");

        // The same validly signed frame in a stored log is kept by cold recovery.
        stored.stored_frames.push(late);
        let (mut r, _) = SlotsEngine::from_stored_state_at(genesis(), &six().keys[0], &[], &stored, &|_| true, STEP)
            .expect("setup: cold recovery accepts a signed CHECK at or below pruned_checks_through");
        assert_eq!(expired_checks(&r, STEP), 1, "setup: the restored log holds the expired CHECK");

        assert_eq!(
            r.prune_finalized_outcome().unwrap(),
            PruneOutcome::Compacted,
            "a restored CHECK at or below pruned_checks_through must be compacted, not skipped as Unchanged"
        );
        assert_eq!(expired_checks(&r, STEP), 0, "the expired CHECK is dropped by the prune");
        assert_eq!(r.prune_finalized_outcome().unwrap(), PruneOutcome::Unchanged);
    }
}
