// PR #780 review-only edge tests (darkmatter-sudo review, not part of the PR).
// review-run.sh copies this file next to crates/execution/src/tests.rs and appends
//     mod pr780_edge { use super::*; include!("pr780_edge.rs"); }
// to tests.rs, so the PR's own fixtures (ar07_reserve_fixture, fee_claim_fixture,
// offer_planner_fixture, asset_in_block, ...) are used unchanged. The runner
// removes both again with `git checkout -f` + `git clean -fdx`.
// Every case prints one "PR780_CASE <id> ..." line with the raw values it asserts on.
// Expected results (head and red tree) are predeclared in review-run.sh.

// ---------- NAV reserve (fee_schedule_v1: cheap checks before the SP1 proof) ----------

struct NavRun {
    code: String,
    accepted: bool,
    charged: u64,
    burned: u64,
    minimum: u64,
    calls: usize,
    unchanged: bool,
}

/// The PR test's packet with public values bound to this fixture: every term
/// check passes, so only the proof bytes decide the outcome.
fn nav_terms_ok(f: &Ar07ReserveFixture) -> NavReserveSubmitOperation {
    let mut op = ar07_supply_nav_context_operation(f);
    let mut values = postfiat_types::NavReservePublicValuesV1::decode(&op.sp1_public_values).unwrap();
    values.pftl_genesis_hash = genesis_hash(&f.genesis);
    values.nav_asset_id.clone_from(&op.asset_id);
    values.proof_profile_id.clone_from(&op.proof_profile);
    op.sp1_public_values = values.encode().unwrap();
    op
}

/// One NavReserveSubmit (fee 40_000) executed and fee-claimed exactly as the
/// PR's fee_schedule_v1_reserve_checks_terms_before_proof_and_meters_only_the_fee_due
/// does it, with rejected-fee claims active from height 1.
fn nav_run(
    id: &str,
    v1_height: Option<u64>,
    height: u64,
    edit: impl Fn(&Ar07ReserveFixture, &mut NavReserveSubmitOperation),
) -> NavRun {
    let mut f = ar07_reserve_fixture();
    let payer = f.ledger.account_mut(&f.operator).unwrap();
    if let Some(auth) = &mut payer.root_authority {
        auth.spending.used = 3;
        auth.spending.limit = Some(40_003);
    } else {
        payer.public_key_hex = None;
    }
    let sequence = payer.sequence + 1;
    let mut op = ar07_supply_nav_context_operation(&f);
    edit(&f, &mut op);
    let tx = signed_asset_transaction(
        &f.genesis,
        &f.operator_key,
        NAV_RESERVE_SUBMIT_TRANSACTION_KIND,
        40_000,
        sequence,
        AssetTransactionOperation::NavReserveSubmit(op),
    );
    let rules = fee_claim_rules(Some(1)).with_fee_schedule_v1_activation_height(v1_height);
    let mut ledger = f.ledger.clone();
    crate::SP1_VERIFY_CALLS.set(0);
    let r = asset_in_block(&f.genesis, &mut ledger, &tx, height, rules);
    let run = NavRun {
        code: r.code.clone(),
        accepted: r.accepted,
        charged: r.fee_charged,
        burned: r.fee_burned,
        minimum: r.minimum_fee,
        calls: crate::SP1_VERIFY_CALLS.get(),
        unchanged: ledger == f.ledger,
    };
    eprintln!(
        "PR780_CASE {id} v1_height={v1_height:?} height={height} code={} accepted={} charged={} burned={} minimum_fee={} sp1_calls={} ledger_unchanged={}",
        run.code, run.accepted, run.charged, run.burned, run.minimum, run.calls, run.unchanged
    );
    run
}

fn assert_free_refusal(r: &NavRun) {
    assert!(!r.accepted, "{}", r.code);
    assert_eq!((r.charged, r.burned, r.minimum), (0, 0, 0), "{}", r.code);
    assert_eq!(r.calls, 0, "proof verified for {}", r.code);
    assert!(r.unchanged, "ledger changed for {}", r.code);
}

#[test]
fn n01_v1_price_above_floor_is_refused_free_before_proof() {
    let r = nav_run("n01", Some(5), 5, |_, op| op.nav_per_unit += 1);
    assert_eq!(r.code, "nav_reserve_nav_floor_mismatch");
    assert_free_refusal(&r);
}

#[test]
fn n02_v1_wrong_proof_profile_is_refused_free_before_proof() {
    let r = nav_run("n02", Some(5), 5, |_, op| op.proof_profile = "00".repeat(48));
    assert_eq!(r.code, "proof_profile_mismatch");
    assert_free_refusal(&r);
}

#[test]
fn n03_pre_v1_invalid_proof_is_verified_in_legacy_order() {
    let r = nav_run("n03", Some(6), 5, |f, op| {
        *op = nav_terms_ok(f);
        op.sp1_proof_bytes[8] ^= 1;
    });
    assert!(!r.accepted, "{}", r.code);
    assert_eq!(r.calls, 1);
}

#[test]
fn n04_pre_v1_price_mismatch_still_verifies_proof_first() {
    let r = nav_run("n04", Some(6), 5, |_, op| op.nav_per_unit -= 1);
    assert!(!r.accepted, "{}", r.code);
    assert_eq!(r.calls, 1);
}

#[test]
fn n05_v1_empty_proof_is_refused_without_groth16_call() {
    let r = nav_run("n05", Some(5), 5, |f, op| {
        *op = nav_terms_ok(f);
        op.sp1_proof_bytes.clear();
    });
    assert_ne!(r.code, "tec_invalid_proof");
    assert_free_refusal(&r);
}

#[test]
fn n06_v1_short_public_values_are_refused_free_before_proof() {
    let r = nav_run("n06", Some(5), 5, |f, op| {
        *op = nav_terms_ok(f);
        op.sp1_public_values.pop();
    });
    assert_free_refusal(&r);
}

#[test]
fn n07_v1_bad_proof_with_good_terms_burns_the_declared_fee_once() {
    let r = nav_run("n07", Some(5), 5, |f, op| {
        *op = nav_terms_ok(f);
        op.sp1_proof_bytes[8] ^= 1;
    });
    assert_eq!(r.code, "tec_invalid_proof");
    assert_eq!((r.charged, r.burned, r.calls), (40_000, 40_000, 1));
    assert!(r.minimum > 0);
}

// ---------- Issued payments (first balance record +10, existing +0) ----------

fn issued_ops(f: &FeeClaimFixture, id: &str) -> [AssetTransactionOperation; 2] {
    [
        AssetTransactionOperation::IssuedPayment(IssuedPaymentOperation {
            from: f.sender.clone(),
            issuer: f.sender.clone(),
            to: f.recipient.clone(),
            asset_id: id.to_string(),
            amount: 10,
        }),
        AssetTransactionOperation::IssuedPaymentV2(postfiat_types::IssuedPaymentV2Operation {
            from: f.sender.clone(),
            issuer: f.sender.clone(),
            to: f.recipient.clone(),
            asset_id: id.to_string(),
            amount: 10,
            memos: vec![],
        }),
    ]
}

/// `existing`: the recipient already holds a zero-balance line for the asset.
/// `v1`: rules carry the genesis fee-schedule profile (as in the PR test).
/// Returns (format index, quoted minimum, byte base, receipt) per payment format.
fn issued_run(id: &str, existing: bool, v1: bool) -> Vec<(usize, u64, u64, Receipt)> {
    let _pin = pin_historical_fixture();
    let mut genesis = Genesis::for_new_chain("issued-payment", 25);
    if !v1 {
        // execution also reads the genesis activation height (fee_schedule_v1_for_genesis), so a
        // pre-v1 case needs a genesis without it, not only rules without the account profile
        genesis.fee_schedule_v1_activation_height = None;
    }
    let f = fee_claim_fixture(10_000);
    let asset = AssetDefinition::new(&genesis.chain_id, &f.sender, "USD", 1, 6).unwrap();
    let asset_id = asset.asset_id.clone();
    let mut initial = f.ledger.clone();
    initial.asset_definitions.push(asset);
    if existing {
        initial
            .trustlines
            .push(TrustLine::new(f.recipient.clone(), f.sender.clone(), asset_id.clone(), 1_000, 0).unwrap());
    }
    let mut out = Vec::new();
    for (i, operation) in issued_ops(&f, &asset_id).into_iter().enumerate() {
        let sign = |fee| {
            signed_asset_transaction(&genesis, &f.sender_key, operation.transaction_kind(), fee, 1, operation.clone())
        };
        let base = (serde_json::to_vec(&sign(20)).unwrap().len() as u64).div_ceil(512);
        let mut rules = AssetExecutionCompatibility::strict()
            .with_require_memo_activation_height(Some(1))
            .with_asset_gate_v1_activation_height(None);
        if v1 {
            rules = rules.with_account_profile(&genesis);
        }
        let mut state = initial.clone();
        let quote = minimum_asset_transaction_fee_for_ledger_with_compatibility(&state, &sign(base), 3, rules);
        let tx = sign(quote);
        let r = asset_in_block(&genesis, &mut state, &tx, 3, rules);
        eprintln!(
            "PR780_CASE {id} format={} existing_line={existing} v1_rules={v1} genesis_v1={:?} byte_base={base} quoted_minimum={quote} code={} accepted={} minimum_fee={} burned={} state_expansion_fee={}",
            ["IssuedPayment", "IssuedPaymentV2"][i], genesis.fee_schedule_v1_activation_height, r.code, r.accepted, r.minimum_fee, r.fee_burned, r.state_expansion_fee
        );
        out.push((i, quote, base, r));
    }
    out
}

#[test]
fn p01_v1_existing_zero_balance_line_pays_no_record_charge() {
    for (_, quote, base, r) in issued_run("p01", true, true) {
        assert_eq!(quote, base);
        assert!(r.accepted, "{r:?}");
        assert_eq!((r.fee_burned, r.state_expansion_fee), (base, 0));
    }
}

#[test]
fn p02_v1_new_line_pays_exactly_ten_more_and_quote_matches_execution() {
    for (_, quote, base, r) in issued_run("p02", false, true) {
        assert_eq!(quote, base + 10);
        assert!(r.accepted, "{r:?}");
        assert_eq!((r.minimum_fee, r.fee_burned, r.state_expansion_fee), (quote, quote, 10));
    }
}

#[test]
fn p03_pre_v1_gate_off_new_line_has_no_record_charge() {
    for (_, quote, _, r) in issued_run("p03", false, false) {
        // legacy pricing, unchanged by the PR: the quote matches execution (V2 quotes 22 on both trees)
        assert_eq!(r.minimum_fee, quote);
        assert!(r.accepted, "{r:?}");
        assert_eq!(r.state_expansion_fee, 0);
        assert_eq!(r.fee_burned, quote);
    }
}

// ---------- Orders (estimate uses execution's eligibility, limits and offer ID) ----------

fn order_estimate(
    id: &str,
    quotes: &[(u64, u64)],
    taker: u64,
    v1: bool,
    gate: bool,
) -> (OfferFeeEstimate, usize, usize) {
    let genesis = fixture_genesis("test");
    let (ledger, op) = offer_planner_fixture(quotes, taker);
    let key = ml_dsa_65_keygen_from_seed(&[0x78; 32]);
    let tx = signed_offer_transaction(
        &genesis,
        &key,
        OFFER_CREATE_TRANSACTION_KIND,
        1_000,
        1,
        OfferTransactionOperation::OfferCreate(op.clone()),
    );
    let rules = AssetExecutionCompatibility::strict()
        .with_fee_schedule_v1_activation_height(v1.then_some(1))
        .with_asset_gate_v1_activation_height(gate.then_some(1));
    let e = offer_fee_estimate_with_compatibility(&genesis, &ledger, &tx, 2, rules);
    let dex = DexMatchRules::at(&genesis, rules, 2);
    let count = |g| plan_offer_matches(&ledger, &op, 2, g, dex).map_or(0, |(p, _)| p.fills.len());
    let (eligible, every) = (count(true), count(false));
    eprintln!(
        "PR780_CASE {id} v1={v1} asset_gate={gate} quotes={quotes:?} taker={taker} cross={} residual={} state_expansion_fee={} match_fee={} planner_gate_on={eligible} planner_gate_off={every}",
        e.estimated_cross_count, e.will_create_residual_offer, e.state_expansion_fee, e.match_fee
    );
    (e, eligible, every)
}

#[test]
fn o01_v1_fully_crossed_order_has_no_record_charge() {
    let (e, _, _) = order_estimate("o01", &[(10, 10)], 10, true, false);
    assert_eq!(e.estimated_cross_count, 1);
    assert!(!e.will_create_residual_offer);
    assert_eq!(e.state_expansion_fee, 0);
}

#[test]
fn o02_v1_partly_crossed_order_stays_on_book_and_pays_ten() {
    let (e, _, _) = order_estimate("o02", &[(5, 5)], 10, true, false);
    assert_eq!(e.estimated_cross_count, 1);
    assert!(e.will_create_residual_offer);
    assert_eq!(e.state_expansion_fee, OFFER_STATE_EXPANSION_FEE);
}

#[test]
fn o03_v1_empty_book_order_pays_ten() {
    let (e, _, _) = order_estimate("o03", &[], 10, true, false);
    assert_eq!(e.estimated_cross_count, 0);
    assert!(e.will_create_residual_offer);
    assert_eq!(e.state_expansion_fee, OFFER_STATE_EXPANSION_FEE);
}

#[test]
fn o04_v1_with_asset_gate_counts_only_eligible_makers() {
    let (e, eligible, _) = order_estimate("o04", &[(10, 10), (10, 10)], 20, true, true);
    assert_eq!(e.estimated_cross_count, eligible);
}

#[test]
fn o05_pre_v1_with_asset_gate_keeps_the_historical_every_maker_count() {
    let (e, _, every) = order_estimate("o05", &[(10, 10), (10, 10)], 20, false, true);
    assert_eq!(e.estimated_cross_count, every);
}
