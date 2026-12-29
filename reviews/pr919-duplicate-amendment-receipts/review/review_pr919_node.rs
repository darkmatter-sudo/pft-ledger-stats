//! Review-only node cases for PR #919 (not part of the PR), a child module of
//! governance_bft_quorum so it reuses that file's chain helpers.
//! N1: maintainer point 1, refused -> accepted -> repeated on the file store,
//!     crash recovery of the repeated block (expected today: conflicting journal receipt).
//! N2: maintainer point 2, the PR's replay/fresh-duplicate block test on a
//!     node whose transactional store is active from height 1 (atomic commit,
//!     reopen; the file-store delta journal is only recorded as INFO).

use super::*;

/// Journal for the last committed block, as the PR's replay test builds it.
fn last_block_journal(c: &C, governance: GovernanceState, delta: Vec<Receipt>) -> OrderedCommitDeltaJournal {
    let block = c.store.read_blocks().unwrap().blocks.pop().unwrap();
    OrderedCommitDeltaJournal {
        schema: "postfiat-ordered-commit-delta-journal-v1".into(),
        height: block.header.height,
        ledger: None,
        governance: Some(governance),
        shielded: None,
        bridge: None,
        receipt_delta: delta,
        ordered_batch_id: block.header.batch_id.clone(),
        archive_entry: c.store.read_batch_archive().unwrap().batches.pop().unwrap(),
        block,
        validator_registry: None,
    }
}

#[test]
fn review_pr919_n1_file_store_refused_accepted_repeated_recovery() {
    let c = chain("review-n1", 6);
    schedule_gate(&c, 1);
    let (other, h1) = signed_amendment_batch(&c, RULE, 600, 5, FIVE, "other").unwrap();
    assert!(apply_batch_file(&c, other).unwrap()[0].accepted);
    let (raw, h2) = signed_amendment_batch(&c, RULE, 500, 5, FIVE, "original").unwrap();
    let first = apply_batch_file(&c, raw).unwrap();
    assert!(first[0].accepted);
    let x = first[0].tx_id.clone();
    let state = c.store.read_governance().unwrap();
    let parent = c.root.join("before-duplicate");
    super::super::fastpay_payment_safety::copy_fastpay_node_dir(&c.dir, &parent);
    let (fresh, h3) = signed_amendment_batch(&c, RULE, 500, 5, FIVE, "duplicate").unwrap();
    let second = apply_batch_file(&c, fresh).unwrap();
    assert_eq!(second[0].code, "duplicate_amendment");
    println!("N1 heights other={h1} original={h2} duplicate={h3} tx_id={x}");
    let journal = last_block_journal(&c, state, second);

    // Control: the PR's own sequence (accepted -> repeated) recovers.
    let control = c.root.join("control");
    super::super::fastpay_payment_safety::copy_fastpay_node_dir(&parent, &control);
    let control = NodeStore::new(&control);
    let r = apply_ordered_commit_delta_journal(&control, &journal);
    println!("N1 control accepted->repeated recovery: {:?}", r.as_ref().map(|_| "ok").map_err(|e| e.to_string()));
    assert!(r.is_ok());

    // Seed the refused first occurrence: block h1 also carries tx X, and X's
    // rejected receipt precedes its acceptance in the append log. No governance
    // kind in this harness yields a retryable refusal, so it is written directly.
    let seeded = c.root.join("seeded");
    super::super::fastpay_payment_safety::copy_fastpay_node_dir(&parent, &seeded);
    let seeded = NodeStore::new(&seeded);
    let mut blocks = seeded.read_blocks().unwrap();
    let b1 = blocks.blocks.iter_mut().find(|b| b.header.height == h1).unwrap();
    b1.receipt_ids.push(x.clone());
    seeded.write_blocks(&blocks).unwrap();
    let mut rows = seeded.read_receipts().unwrap();
    let at = rows.iter().position(|r| r.tx_id == x).unwrap();
    let accepted = rows.remove(at);
    seeded.write_receipts(&rows).unwrap();
    seeded.append_receipt_record(&Receipt::rejected(&x, "precondition_failed", "wait")).unwrap();
    seeded.append_receipt_record(&accepted).unwrap();
    let materialized = seeded.read_receipts().unwrap();
    let occurrences = materialized.iter().filter(|r| r.tx_id == x).count();
    let carried = seeded.read_blocks().unwrap().blocks.iter().flat_map(|b| b.receipt_ids.clone()).filter(|id| *id == x).count();
    println!("N1 seeded: materialized receipts for X = {occurrences} ({:?}), blocks carrying X before h{h3} = {carried}",
        materialized.iter().filter(|r| r.tx_id == x).map(|r| r.code.as_str()).collect::<Vec<_>>());
    match apply_ordered_commit_delta_journal(&seeded, &journal) {
        Ok(_) => println!("N1 refused->accepted->repeated recovery: Ok"),
        Err(e) => println!("N1 refused->accepted->repeated recovery: Err: {e}"),
    }
}

#[test]
fn review_pr919_n2_transactional_store_replay_and_fresh_duplicate() {
    let root = unique_test_dir("postfiat-gov-bft-review-n2");
    let dir = root.join("validator-0");
    let mut genesis = Genesis::for_new_chain("gov-bft-review-n2", 6);
    genesis.ordered_history_v2_activation_height = Some(1);
    crate::lifecycle_queries::init_with_genesis(dir.clone(), "validator-0".to_owned(), genesis).unwrap();
    let c = initialized_chain(root, dir, 6);
    schedule_gate(&c, 1);
    let (raw, slot) = signed_amendment_batch(&c, RULE, 500, 5, FIVE, "original").unwrap();
    let first = apply_batch_file(&c, raw.clone()).unwrap();
    assert!(first[0].accepted);
    let txn = c.store.transactional_store().map(|s| s.meta().unwrap().finalized_height);
    println!("N2 transactional store active after h{slot}: {:?}", txn.as_ref().map_err(|e| e.to_string()));
    assert_eq!(txn.unwrap(), slot);
    let state = c.store.read_governance().unwrap();
    // The raw old batch must still be refused. On this store the refusal comes
    // from the ordered-batch uniqueness check, not from "already applied".
    let height = tip(&c);
    let refused = apply_batch_file(&c, raw).unwrap_err();
    println!("N2 raw replay of the h{slot} batch refused at apply: {refused}");
    assert_eq!(tip(&c), height);
    assert_eq!(c.store.read_governance().unwrap(), state);
    let parent = c.root.join("before-duplicate");
    super::super::fastpay_payment_safety::copy_fastpay_node_dir(&c.dir, &parent);
    let (fresh, next) = signed_amendment_batch(&c, RULE, 500, 5, FIVE, "duplicate").unwrap();
    assert_eq!(next, slot + 1);
    let second = apply_batch_file(&c, fresh).unwrap();
    println!("N2 h{next} receipt: accepted={} code={}", second[0].accepted, second[0].code);
    assert_eq!(second[0].code, "duplicate_amendment");
    assert_eq!(c.store.read_governance().unwrap(), state);
    let expected = [first[0].clone(), second[0].clone()];
    let got = c.store.read_receipts().unwrap();
    println!("N2 read_receipts: {:?}", got.iter().map(|r| r.code.as_str()).collect::<Vec<_>>());
    assert_eq!(got, expected);
    let reopened = NodeStore::new(&c.dir);
    assert_eq!(reopened.read_receipts().unwrap(), expected);
    // The transactional store commits a block atomically; the ordered-commit
    // delta journal is the file store's crash path and does not apply here.
    let journal = last_block_journal(&c, state, second);
    let copy = NodeStore::new(&parent);
    let r = apply_ordered_commit_delta_journal(&copy, &journal);
    println!("N2 INFO file-store journal replay onto the pre-duplicate transactional copy: {:?}",
        r.as_ref().map(|_| "ok").map_err(|e| e.to_string()));
    let untouched = copy.read_receipts().unwrap();
    println!("N2 pre-duplicate copy still reads: {:?}", untouched.iter().map(|r| r.code.as_str()).collect::<Vec<_>>());
    assert_eq!(untouched, [first[0].clone()]);
    println!("N2 RESULT ok");
}
