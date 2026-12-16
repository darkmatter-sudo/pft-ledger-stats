// PR #780 review-only edge tests for the FastLane deposit row (darkmatter-sudo review,
// not part of the PR). review-run.sh copies this file next to
// crates/execution/src/train_a_regression_tests.rs and appends
//     mod pr780_edge_deposit { use super::*; include!("pr780_edge_deposit.rs"); }
// so the PR's fastlane_permit_fixture / test_key / test_genesis are used unchanged.
// Removed again with `git checkout -f` + `git clean -fdx`.

fn wrap(signed: &SignedFastLaneDepositV1) -> postfiat_types::FastLanePrimaryTransactionV1 {
    postfiat_types::FastLanePrimaryTransactionV1 {
        operation: postfiat_types::FastLanePrimaryOperationV1::Deposit { signed: signed.clone() },
    }
}

/// The fixture deposit with `fee_pft` set and, when `resign`, signed again by the
/// fixture holder (test_key(31)) exactly as fastlane_permit_fixture signs it.
fn with_fee(signed: &SignedFastLaneDepositV1, fee: u64, resign: bool) -> SignedFastLaneDepositV1 {
    let mut out = signed.clone();
    out.deposit.fee_pft = fee;
    if resign {
        out.signature = crate::tests::fixture_context_sign(
            &test_key(31).keypair,
            FASTLANE_DEPOSIT_CONTEXT_V1,
            &out.deposit.signing_bytes().unwrap(),
            true,
        );
    }
    out
}

/// Smallest fee whose own signed deposit meets deposit_floor_v1 (the floor
/// depends on the serialized size, which depends on the fee digits).
fn exact_floor(signed: &SignedFastLaneDepositV1) -> u64 {
    let mut fee = 1;
    loop {
        let floor = crate::fastlane_primary::deposit_floor_v1(&wrap(&with_fee(signed, fee, true))).unwrap();
        if fee >= floor {
            return floor.max(1);
        }
        fee = floor;
    }
}

fn v1_rules() -> AssetExecutionCompatibility {
    AssetExecutionCompatibility::strict()
        .with_account_profile(&test_genesis())
        .with_fee_schedule_v1_activation_height(Some(1))
}

fn run(id: &str, signed: &SignedFastLaneDepositV1) -> (Result<(), FastLaneBridgeError>, bool) {
    let f = fastlane_permit_fixture(8);
    let mut ledger = f.ledger.clone();
    let r = execute_fastlane_deposit_with_compatibility(&mut ledger, signed, &f.chain_domain, &f.rule, 6, v1_rules())
        .map(|_| ());
    let floor = crate::fastlane_primary::deposit_floor_v1(&wrap(signed));
    eprintln!(
        "PR780_CASE {id} fee_pft={} deposit_floor_v1={floor:?} result={r:?} ledger_unchanged={}",
        signed.deposit.fee_pft,
        ledger == f.ledger
    );
    (r, ledger == f.ledger)
}

#[test]
fn d01_v1_deposit_one_below_its_floor_is_refused_before_signature_work() {
    let f = fastlane_permit_fixture(8);
    let floor = exact_floor(&f.signed_deposit);
    let (r, unchanged) = run("d01", &with_fee(&f.signed_deposit, floor - 1, true));
    assert_eq!(r, Err(FastLaneBridgeError::InsufficientFee));
    assert!(unchanged);
}

#[test]
fn d02_v1_deposit_at_its_floor_is_accepted() {
    let f = fastlane_permit_fixture(8);
    let floor = exact_floor(&f.signed_deposit);
    let (r, unchanged) = run("d02", &with_fee(&f.signed_deposit, floor, true));
    assert_eq!(r, Ok(()));
    assert!(!unchanged);
}

#[test]
fn d03_v1_deposit_at_floor_with_a_stale_signature_is_still_refused() {
    let f = fastlane_permit_fixture(8);
    let floor = exact_floor(&f.signed_deposit);
    let (r, unchanged) = run("d03", &with_fee(&f.signed_deposit, floor, false));
    assert!(r.is_err());
    assert_ne!(r, Err(FastLaneBridgeError::InsufficientFee));
    assert!(unchanged);
}

#[test]
fn d04_root_algorithm_without_everyday_witness_prices_no_approval_atom() {
    use postfiat_types::root_accounts::ROOT;
    let f = fastlane_permit_fixture(8);
    let mut signed = f.signed_deposit.clone();
    signed.algorithm_id = ROOT.algorithm_id().into();
    signed.signature = vec![7; 16];
    let tx = wrap(&signed);
    let quote = |approval| {
        crate::signed_fee_v1(
            serde_json::to_vec(&tx),
            crate::TxFamily::FastPayDeposit,
            &signed.algorithm_id,
            approval,
            crate::TRANSFER_ACCOUNT_CREATION_FEE,
            false,
        )
        .unwrap()
    };
    let floor = crate::fastlane_primary::deposit_floor_v1(&tx).unwrap();
    eprintln!(
        "PR780_CASE d04 deposit_floor_v1={floor} signed_fee_v1(approval=false)={} signed_fee_v1(approval=true)={}",
        quote(false),
        quote(true)
    );
    assert_eq!(floor, quote(false));
    assert_eq!(quote(true), quote(false) + 1);
}
