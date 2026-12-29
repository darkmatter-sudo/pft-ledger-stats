//! Review-only edge cases for PR #919 (not part of the PR): exactness of
//! `rejected_amendment_replay` and the file-store receipt merge.
//! Prints one `EDGE <id> expect=<..> got=<..> <ok|UNEXPECTED> <case>` line per case.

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

fn row(bad: &mut usize, id: &str, case: &str, expect: bool, got: bool) {
    let verdict = if expect == got { "ok" } else { "UNEXPECTED" };
    if expect != got {
        *bad += 1;
    }
    println!("EDGE {id} expect={expect} got={got} {verdict} {case}");
}

#[test]
fn review_pr919_replay_pair_exactness() {
    let mut bad = 0;
    let with = |mut r: Receipt, f: &dyn Fn(&mut Receipt)| {
        f(&mut r);
        r
    };
    let cases: Vec<(&str, &str, Receipt, Receipt, bool)> = vec![
        ("S01", "exact governance pair", acc(), dup(), true),
        ("S02", "previous fee_burned=1", with(acc(), &|r| r.fee_burned = 1), dup(), false),
        ("S03", "previous fee_charged=1", with(acc(), &|r| r.fee_charged = 1), dup(), false),
        ("S04", "previous message `transfer applied`", with(acc(), &|r| r.message = "transfer applied".into()), dup(), false),
        ("S05", "next fee_charged=1", acc(), with(dup(), &|r| r.fee_charged = 1), false),
        ("S06", "next fee_burned=1", acc(), with(dup(), &|r| r.fee_burned = 1), false),
        ("S07", "next message differs", acc(), with(dup(), &|r| r.message = "already applied".into()), false),
        ("S08", "next code `duplicate_amendment ` (trailing space)", acc(), with(dup(), &|r| r.code = "duplicate_amendment ".into()), false),
        ("S09", "next tx_id differs", acc(), with(dup(), &|r| r.tx_id = "other".into()), false),
        ("S10", "next accepted=true with duplicate code", acc(), with(dup(), &|r| r.accepted = true), false),
        ("S11", "previous is a rejected precondition", Receipt::rejected("amendment", "precondition_failed", "wait"), dup(), false),
        ("S12", "previous is the duplicate itself", dup(), dup(), false),
        ("S13", "previous minimum_fee=1", with(acc(), &|r| r.minimum_fee = 1), dup(), false),
    ];
    for (id, case, previous, next, expect) in cases {
        row(&mut bad, id, case, expect, rejected_amendment_replay(&previous, &next));
    }

    // File-store merge (merge_appended_receipt), the materialized receipt list.
    let merge = |rows: &[Receipt], next: Receipt| {
        let mut rows = rows.to_vec();
        let ok = merge_appended_receipt(&mut rows, next).is_ok();
        (ok, rows)
    };
    let (ok, rows) = merge(&[acc(), dup()], dup());
    row(&mut bad, "S14", "merge [acc,dup]+dup -> Ok, 3 rows", true, ok && rows == [acc(), dup(), dup()]);
    let (ok, rows) = merge(&[acc(), dup()], acc());
    println!("EDGE-INFO S15 merge [acc,dup]+acc -> ok={ok} rows={}", rows.len());
    row(&mut bad, "S15", "merge [acc,dup]+acc -> Ok as an idempotent no-op (first-match dedupe), still 2 rows", true, ok && rows == [acc(), dup()]);
    let (ok, rows) = merge(&[Receipt::rejected("amendment", "precondition_failed", "wait")], acc());
    row(&mut bad, "S16", "merge [rej]+acc -> rejected row replaced in place (1 row)", true, ok && rows == [acc()]);
    let (ok, rows) = merge(&rows, dup());
    row(&mut bad, "S17", "merge [acc(replaced)]+dup -> Ok, [acc,dup]", true, ok && rows == [acc(), dup()]);
    let (ok, _) = merge(&[acc()], with(dup(), &|r| r.fee_burned = 1));
    row(&mut bad, "S18", "merge [acc]+dup(fee_burned=1) -> Err", false, ok);
    let (ok, _) = merge(&[with(acc(), &|r| r.message = "transfer applied".into())], dup());
    row(&mut bad, "S19", "merge [transfer acc]+dup -> Err", false, ok);
    let (ok, _) = merge(&[dup()], dup());
    row(&mut bad, "S20", "merge [dup]+dup (no acceptance) -> Ok idempotent", true, ok);

    println!("EDGE_RESULT storage unexpected={bad}");
    assert_eq!(bad, 0, "unexpected edge results");
}
