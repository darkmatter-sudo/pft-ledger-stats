//! Review-only edge cases for PR #919 (not part of the PR): the transactional
//! store's receipt history rules (`validate_receipt_history`,
//! `validate_receipt_transition`). One `EDGE` line per case.

use super::*;

fn acc() -> Receipt {
    Receipt::accepted("amendment", "governance amendment applied")
}

fn dup() -> Receipt {
    Receipt::rejected(
        "amendment",
        "duplicate_amendment",
        "governance amendment already applied",
    )
}

fn pre() -> Receipt {
    Receipt::rejected("amendment", "precondition_failed", "wait")
}

fn history(receipts: &[Receipt]) -> StoredReceiptHistoryV1 {
    StoredReceiptHistoryV1 {
        schema: STORED_RECEIPT_HISTORY_SCHEMA.to_owned(),
        occurrences: receipts
            .iter()
            .enumerate()
            .map(|(i, r)| StoredReceiptOccurrenceV1 {
                domain_edit: false,
                finalized_height: i as u64 + 1,
                receipt: r.clone(),
            })
            .collect(),
    }
}

fn row(bad: &mut usize, id: &str, case: &str, expect: bool, got: bool) {
    let verdict = if expect == got { "ok" } else { "UNEXPECTED" };
    if expect != got {
        *bad += 1;
    }
    println!("EDGE {id} expect={expect} got={got} {verdict} {case}");
}

#[test]
fn review_pr919_transactional_receipt_history() {
    let mut bad = 0;
    let fee = |mut r: Receipt| {
        r.fee_burned = 1;
        r
    };
    let valid = |rs: &[Receipt]| validate_receipt_history("amendment", &history(rs)).is_ok();
    let next_ok = |rs: &[Receipt], r: Receipt| validate_receipt_transition(&history(rs), &r, false).is_ok();
    // whole histories
    row(&mut bad, "T01", "history [acc,dup] valid", true, valid(&[acc(), dup()]));
    row(&mut bad, "T02", "history [acc,dup,dup] valid", true, valid(&[acc(), dup(), dup()]));
    row(&mut bad, "T03", "history [pre,acc,dup] valid", true, valid(&[pre(), acc(), dup()]));
    row(&mut bad, "T04", "history [pre,acc,dup,dup] valid", true, valid(&[pre(), acc(), dup(), dup()]));
    row(&mut bad, "T05", "history [acc,dup,acc] refused", false, valid(&[acc(), dup(), acc()]));
    row(&mut bad, "T06", "history [pre,acc,dup,acc] refused", false, valid(&[pre(), acc(), dup(), acc()]));
    row(&mut bad, "T07", "history [acc,dup(fee_burned=1)] refused", false, valid(&[acc(), fee(dup())]));
    row(&mut bad, "T08", "history [acc,pre] refused", false, valid(&[acc(), pre()]));
    row(&mut bad, "T09", "history [acc,dup,pre] refused", false, valid(&[acc(), dup(), pre()]));
    row(&mut bad, "T10", "history [acc,pre,acc] refused (seen_accepted)", false, valid(&[acc(), pre(), acc()]));
    // next-occurrence transitions
    row(&mut bad, "T11", "transition [acc] -> dup allowed", true, next_ok(&[acc()], dup()));
    row(&mut bad, "T12", "transition [acc,dup] -> dup allowed", true, next_ok(&[acc(), dup()], dup()));
    row(&mut bad, "T13", "transition [acc,dup] -> acc refused", false, next_ok(&[acc(), dup()], acc()));
    row(&mut bad, "T14", "transition [pre,acc,dup] -> acc refused", false, next_ok(&[pre(), acc(), dup()], acc()));
    row(&mut bad, "T15", "transition [pre] -> acc allowed (pre-existing retry rule)", true, next_ok(&[pre()], acc()));
    row(&mut bad, "T16", "transition [acc] -> dup(fee_burned=1) refused", false, next_ok(&[acc()], fee(dup())));
    row(&mut bad, "T17", "transition [acc,dup] -> pre refused", false, next_ok(&[acc(), dup()], pre()));
    // equal heights must stay refused even for the exact pair
    let mut same = history(&[acc(), dup()]);
    same.occurrences[1].finalized_height = 1;
    row(&mut bad, "T18", "history [acc@1,dup@1] refused (height not increasing)", false,
        validate_receipt_history("amendment", &same).is_ok());
    println!("EDGE_RESULT transactional unexpected={bad}");
    assert_eq!(bad, 0, "unexpected edge results");
}
