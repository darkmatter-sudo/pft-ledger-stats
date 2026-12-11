// PR #659 review, green side: run at the merge commit 13437877.
mod pr659_review {
    use super::*;

    include!("pr659_setup.rs");

    /// Pruning governed to start at this height (the new reveal's block).
    const PR659_ACTIVATION: Option<u64> = Some(PR659_NEW_AT);

    /// #376 at the merge commit. Before activation the halt is unchanged;
    /// at the activation block the decided locks are pruned, the table is
    /// empty and a new valid reveal is accepted.
    #[test]
    fn pr659_attack_full_reveal_table_recovers_after_activation() {
        let net = net(4);
        let mut table = pr659_full_table(&net);
        let reveal = reveal_tx(&net.certificate(&table.next, 0..3));
        let message = refused(&mut table.ledger, &reveal, PR659_NEW_AT, pre());
        assert!(message.contains("ResourceLimitExceeded"), "{message}");
        pr659_decide_all(&net, &mut table);

        // Pre-activation: pruning is a no-op, the reveal is still refused.
        begin_fastpay_pruning_block(&mut table.ledger, None, PR659_NEW_AT, &[]);
        prune_finalized_fastpay_records(&mut table.ledger, None, PR659_NEW_AT, &[]);
        for compatibility in [pre(), post()] {
            let message = refused(&mut table.ledger, &reveal, PR659_NEW_AT, compatibility);
            assert!(message.contains("ResourceLimitExceeded"), "{message}");
        }

        // Activation block: every decided lock is collected.
        begin_fastpay_pruning_block(&mut table.ledger, PR659_ACTIVATION, PR659_NEW_AT, &[]);
        assert!(table.ledger.fastpay_recovery_reveals.is_empty());
        assert!(table.ledger.fastpay_version_fences.is_empty());
        assert_eq!(ensure_fastpay_new_lock_capacity(&table.ledger), Ok(()));
        let receipt = run(&mut table.ledger, &reveal, PR659_NEW_AT, post());
        assert!(receipt.accepted, "{receipt:?}");
        assert_eq!(table.ledger.fastpay_recovery_reveals.len(), 1);
        assert_eq!(
            table.ledger.fastpay_recovery_reveals[0].lock_id,
            table.next.recovery.lock_id
        );
        println!(
            "PR659 merge: after activation at {} reveals={} fences={} new reveal accepted",
            PR659_NEW_AT,
            table.ledger.fastpay_recovery_reveals.len(),
            table.ledger.fastpay_version_fences.len()
        );
    }

    /// Issue #376 safety rule: a reveal whose lock has no decision (no fence)
    /// and whose inputs are not spent is never pruned, even when the prune
    /// pass runs over other, decided locks in the same block.
    #[test]
    fn pr659_safety_undecided_unfenced_reveal_is_retained() {
        let net = net(4);
        let mut table = pr659_full_table(&net);
        pr659_decide_all(&net, &mut table);
        // Drop the real lock's fence and put back the input its decision
        // consumed: row 0 is now an undecided reveal on a live, unspent input.
        let first_lock = table.first.recovery.lock_id.clone();
        table
            .ledger
            .fastpay_version_fences
            .retain(|fence| fence.lock_id != first_lock);
        let original = net
            .ledger
            .owned_objects
            .iter()
            .find(|object| object.id == OBJECT)
            .cloned()
            .unwrap();
        assert_eq!(original.version, 1);
        table
            .ledger
            .owned_objects
            .retain(|object| object.id != OBJECT);
        table.ledger.owned_objects.push(original);
        let undecided = table.ledger.fastpay_recovery_reveals[0].clone();
        assert_eq!(undecided.lock_id, first_lock);
        assert!(!table.ledger.fastpay_version_fences.is_empty());

        prune_finalized_fastpay_records(&mut table.ledger, PR659_ACTIVATION, PR659_NEW_AT, &[]);
        assert_eq!(
            table.ledger.fastpay_recovery_reveals,
            vec![undecided.clone()]
        );
        assert!(table.ledger.fastpay_version_fences.is_empty());
        // A later block with no fences left keeps it too.
        prune_finalized_fastpay_records(&mut table.ledger, PR659_ACTIVATION, PR659_NEW_AT + 1, &[]);
        assert_eq!(table.ledger.fastpay_recovery_reveals, vec![undecided]);
    }

    /// A reveal whose lock was decided is pruned at the first block at or
    /// after activation; a decision taken in the same block is kept until a
    /// later block (direct-effects rule).
    #[test]
    fn pr659_safety_decided_lock_reveal_is_pruned() {
        let net = net(4);
        let mut table = pr659_full_table(&net);
        pr659_decide_all(&net, &mut table);
        let effects = table.ledger.fastpay_version_fences.clone();
        prune_finalized_fastpay_records(
            &mut table.ledger,
            PR659_ACTIVATION,
            PR659_NEW_AT,
            &effects,
        );
        assert_eq!(
            table.ledger.fastpay_version_fences.len(),
            postfiat_types::MAX_FASTPAY_RECOVERY_REVEALS
        );
        prune_finalized_fastpay_records(&mut table.ledger, PR659_ACTIVATION, PR659_NEW_AT, &[]);
        assert!(table.ledger.fastpay_recovery_reveals.is_empty());
        assert!(table.ledger.fastpay_version_fences.is_empty());
        assert!(table.ledger.fastpay_mint_version.is_some());
    }

    /// Issue #376 second rule: a reveal of an UNDECIDED lock whose input
    /// (id, version) was spent by another lock's terminal fence can never
    /// apply, so it is pruned with that fence.
    #[test]
    fn pr659_safety_reveal_on_spent_input_is_pruned() {
        let net = net(4);
        let mut table = pr659_full_table(&net);
        pr659_decide_all(&net, &mut table);
        let mut orphan = table.ledger.fastpay_recovery_reveals[0].clone();
        orphan.lock_id = "ab".repeat(48);
        orphan.order_digest = "ab".repeat(48);
        orphan.certificate_digest = "ab".repeat(48);
        assert_eq!(
            orphan.certificate.inputs()[0],
            postfiat_types::OwnedObjectRef {
                id: OBJECT.to_string(),
                version: 1
            }
        );
        assert!(!table
            .ledger
            .fastpay_version_fences
            .iter()
            .any(|fence| fence.lock_id == orphan.lock_id));
        table.ledger.fastpay_recovery_reveals[1] = orphan;
        prune_finalized_fastpay_records(&mut table.ledger, PR659_ACTIVATION, PR659_NEW_AT, &[]);
        assert!(table.ledger.fastpay_recovery_reveals.is_empty());
    }

    /// Before activation (unset, or height below the governed start) the
    /// prune hooks leave the serialized ledger byte-identical, and a replay
    /// from those bytes reaches the same bytes after the same blocks.
    #[test]
    fn pr659_safety_pre_activation_replay_is_byte_identical() {
        let net = net(4);
        let mut table = pr659_full_table(&net);
        pr659_decide_all(&net, &mut table);
        let bytes = serde_json::to_vec(&table.ledger).unwrap();
        let mut replay: LedgerState = serde_json::from_slice(&bytes).unwrap();
        let later = Some(PR659_NEW_AT + 10);
        for state in [&mut table.ledger, &mut replay] {
            for (activation, height) in [(None, PR659_NEW_AT), (later, PR659_NEW_AT)] {
                begin_fastpay_pruning_block(state, activation, height, &[]);
                prune_finalized_fastpay_records(state, activation, height, &[]);
                assert_eq!(serde_json::to_vec(&*state).unwrap(), bytes);
            }
        }
        assert!(!std::str::from_utf8(&bytes)
            .unwrap()
            .contains("fastpay_mint_version"));
    }
}
