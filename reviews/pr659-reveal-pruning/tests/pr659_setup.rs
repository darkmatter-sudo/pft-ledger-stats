// Out-of-tree review tests for postfiatorg/postfiatl1v2 PR #659 vs issue #376.
// Shared setup, included (via pr659_attack_parent.rs or pr659_review_tests.rs)
// inside `owned_transfer_recovery_tests::recovery_v2`, so it reuses that
// module's helpers: net, order, certificate, reveal_tx, decision_tx, run,
// refused, pre, post.

/// Second object Alice owns, so a new order can be revealed while `OBJECT`
/// is held by the first lock.
const PR659_SECOND: &str = "pr659-second-object";

/// Height of the first reveal, of its decision, and of the later block that
/// tries to reveal a new order.
const PR659_REVEAL_AT: u64 = 92;
const PR659_DECIDE_AT: u64 = 93;
const PR659_NEW_AT: u64 = 102;

struct Pr659Table {
    ledger: LedgerState,
    /// The one real order (spends `OBJECT` v1), revealed at 92.
    first: postfiat_types::OwnedTransferOrderV3,
    /// A new order on `PR659_SECOND` v1, revealed at 102.
    next: postfiat_types::OwnedTransferOrderV3,
}

/// The #376 state: the reveal table holds exactly MAX_FASTPAY_RECOVERY_REVEALS
/// rows. Row 0 is a real reveal executed through `run`; rows 1.. are copies
/// with their own lock ID and their own (absent) input, as in the upstream
/// `duplicate_reveal_at_full_table` test. Signing 4,096 real certificates is
/// not needed: capacity counts rows.
fn pr659_full_table(net: &Net) -> Pr659Table {
    let mut ledger = net.ledger.clone();
    ledger.owned_objects.push(postfiat_types::OwnedObject {
        owner_address: None,
        id: PR659_SECOND.to_string(),
        version: 1,
        owner_pubkey_hex: net.alice.1.clone(),
        value: 100,
        asset: "PFT".to_string(),
    });
    let first = net.order(&net.bob, 0, 90, 91, 93);
    let receipt = run(
        &mut ledger,
        &reveal_tx(&net.certificate(&first, 0..3)),
        PR659_REVEAL_AT,
        pre(),
    );
    assert!(receipt.accepted, "{receipt:?}");
    assert_eq!(ledger.fastpay_recovery_reveals.len(), 1);
    let template = ledger.fastpay_recovery_reveals[0].clone();
    while ledger.fastpay_recovery_reveals.len() < postfiat_types::MAX_FASTPAY_RECOVERY_REVEALS {
        let index = ledger.fastpay_recovery_reveals.len();
        let mut row = template.clone();
        row.lock_id = format!("{index:096x}");
        row.order_digest = format!("{index:096x}");
        row.certificate_digest = format!("{index:096x}");
        if let postfiat_types::FastPayCertificateV1::Transfer(value) = &mut row.certificate {
            value.order.inputs[0].id = format!("pr659-filler-{index}");
        }
        ledger.fastpay_recovery_reveals.push(row);
    }
    let mut next = net.order(&net.bob, 5, 100, 101, 103);
    next.inputs[0].id = PR659_SECOND.to_string();
    next.recovery.lock_id = postfiat_types::fastpay_transfer_lock_id_v1(&next);
    Pr659Table {
        ledger,
        first,
        next,
    }
}

/// Decide every lock in the table: the real one through a real decision
/// transaction at 93, the copies by a terminal fence cloned from the real
/// fence with the copy's lock ID and input (as `both_full_tables_...` does).
fn pr659_decide_all(net: &Net, table: &mut Pr659Table) {
    let decision = decision_tx(
        &net.signed(&table.first, &net.alice.0),
        PR659_DECIDE_AT,
        Vec::new(),
    );
    let receipt = run(&mut table.ledger, &decision, PR659_DECIDE_AT, pre());
    assert!(receipt.accepted, "{receipt:?}");
    assert_eq!(table.ledger.fastpay_version_fences.len(), 1);
    let template = table.ledger.fastpay_version_fences[0].clone();
    assert_eq!(template.lock_id, table.first.recovery.lock_id);
    let copies: Vec<_> = table.ledger.fastpay_recovery_reveals[1..]
        .iter()
        .map(|row| (row.lock_id.clone(), row.certificate.inputs()[0].id.clone()))
        .collect();
    for (lock_id, input) in copies {
        let mut fence = template.clone();
        fence.lock_id = lock_id;
        fence.inputs[0].id.clone_from(&input);
        fence.next_versions[0].id = input;
        table.ledger.fastpay_version_fences.push(fence);
    }
    // Deciding a lock does not free its reveal row: this is #376.
    assert_eq!(
        table.ledger.fastpay_recovery_reveals.len(),
        postfiat_types::MAX_FASTPAY_RECOVERY_REVEALS
    );
    assert_eq!(
        table.ledger.fastpay_version_fences.len(),
        postfiat_types::MAX_FASTPAY_RECOVERY_REVEALS
    );
}
