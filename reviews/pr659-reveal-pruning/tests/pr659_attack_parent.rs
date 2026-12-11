// PR #659 review, red side: run at the first parent a7927494 (no pruning).
mod pr659_review {
    use super::*;

    include!("pr659_setup.rs");

    /// #376 on the parent: once the table is full, deciding every lock frees
    /// nothing, and a new valid reveal is refused for capacity at every
    /// later height (the chain cannot recover new obligations).
    #[test]
    fn pr659_attack_full_reveal_table_halts_new_reveals() {
        let net = net(4);
        let mut table = pr659_full_table(&net);
        let reveal = reveal_tx(&net.certificate(&table.next, 0..3));
        let message = refused(&mut table.ledger, &reveal, PR659_NEW_AT, pre());
        assert!(message.contains("ResourceLimitExceeded"), "{message}");
        pr659_decide_all(&net, &mut table);
        for compatibility in [pre(), post()] {
            let message = refused(&mut table.ledger, &reveal, PR659_NEW_AT, compatibility);
            assert!(message.contains("ResourceLimitExceeded"), "{message}");
        }
        println!(
            "PR659 parent: reveals={} fences={} new reveal at {} -> ResourceLimitExceeded",
            table.ledger.fastpay_recovery_reveals.len(),
            table.ledger.fastpay_version_fences.len(),
            PR659_NEW_AT
        );
    }
}
