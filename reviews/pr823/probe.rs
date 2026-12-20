
// ---- PR #823 review scratch probes (darkmatter-sudo); appended to a scratch copy of
// crates/node/src/tests/transfer_fee_quote_pending_root_control.rs only, never committed upstream.

fn pr823_copy_dir(from: &std::path::Path, to: &std::path::Path) {
    std::fs::create_dir_all(to).unwrap();
    for entry in std::fs::read_dir(from).unwrap() {
        let entry = entry.unwrap();
        let dest = to.join(entry.file_name());
        if entry.file_type().unwrap().is_dir() {
            pr823_copy_dir(&entry.path(), &dest);
        } else {
            std::fs::copy(entry.path(), &dest).unwrap();
        }
    }
}

/// Retention: after the appointment (root sequence 1) is committed but still listed, a valid root
/// payment at root_sequence()+1 = 2 must stay in the retry copy and run in the quote ledger.
#[test]
fn pr823_probe_next_root_sequence_is_retained() {
    let f = setup();
    f.commit_control(&f.appointment);
    let root = f.root.address.to_string();
    let used = f
        .store()
        .read_ledger()
        .unwrap()
        .account(&root)
        .and_then(|a| a.root_authority.as_ref())
        .map(|auth| auth.root_sequence())
        .unwrap();
    assert_eq!(used, 1, "appointment used root sequence 1");
    let other_before = f.store().read_ledger().unwrap().account(&f.other).unwrap().balance;
    let mut payment = postfiat_types::RootPayment {
        account: root.clone(),
        epoch: 1,
        recipient: f.other.clone(),
        amount: 5_000,
        memos: vec![],
        everyday_approval: None,
    };
    approve_payment(&f.day, &f.domain, &mut payment, used + 1, 1500).unwrap();
    f.list_control(sign_root_payment(&f.root, &f.domain, payment, used + 1, 1500).unwrap());
    assert_eq!(f.store().read_mempool().unwrap().len(), 2);
    let own = f.quote(&root).expect("own quote: committed appointment + live root payment listed");
    let other = f.quote(&f.other).expect("other quote: committed appointment + live root payment listed");
    println!(
        "PROBE_RETAIN root_sequence={used} listed_seq={} own_pending={} other_balance_ledger={other_before} \
         other_balance_quoted={}",
        used + 1,
        own.mempool_pending_for_sender,
        other.sender_balance
    );
    assert_eq!(own.mempool_pending_for_sender, 1, "the live root payment is counted for its sender");
    assert_eq!(other.sender_balance, other_before + 5_000, "the live root payment ran in the retry");
}

/// Write the no-committed-entry fixtures (appointment pending; appointment + two pending everyday
/// payments) to $PR823_FIXTURE_OUT, so base and head binaries can quote the same bytes on disk.
#[test]
fn pr823_probe_fixture_dump() {
    let Ok(out) = std::env::var("PR823_FIXTURE_OUT") else {
        println!("PROBE_SKIP PR823_FIXTURE_OUT unset");
        return;
    };
    let out = std::path::PathBuf::from(out);
    let f = setup();
    pr823_copy_dir(f.dir.path(), &out.join("s1-appointment-pending"));
    std::fs::write(out.join("s1-appointment-pending.parties"), format!("{}\n{}\n", f.root.address, f.other)).unwrap();
    let root = f.root.address.to_string();
    for _ in 0..2 {
        let quote = f.quote(&root).expect("quote behind the pending appointment");
        let unsigned = crate::storage_commit::quote_signed_transfer(
            &f.genesis,
            EVERYDAY,
            root.clone(),
            f.other.clone(),
            1_000,
            quote.minimum_fee,
            quote.sequence,
        )
        .unwrap()
        .unsigned;
        let signed =
            sign_everyday_transaction(&f.day, 1, "transfer", &serde_json::to_vec(&unsigned).unwrap()).unwrap();
        submit_signed_transfer_json_to_mempool(SignedTransferJsonSubmitOptions {
            data_dir: f.dir.path().into(),
            signed_transfer_json: String::from_utf8(signed).unwrap(),
        })
        .expect("payment admitted");
    }
    assert_eq!(f.store().read_mempool().unwrap().len(), 3);
    pr823_copy_dir(f.dir.path(), &out.join("s2-appointment-and-two-payments-pending"));
    std::fs::write(
        out.join("s2-appointment-and-two-payments-pending.parties"),
        format!("{}\n{}\n", f.root.address, f.other),
    )
    .unwrap();
    println!("PROBE_DUMP ok {}", out.display());
}

/// Quote both parties of every fixture under $PR823_FIXTURE_IN (each copied to a fresh temp dir
/// first) and print the serialized reports, one line each.
#[test]
fn pr823_probe_quote_fixtures() {
    let Ok(input) = std::env::var("PR823_FIXTURE_IN") else {
        println!("PROBE_SKIP PR823_FIXTURE_IN unset");
        return;
    };
    let input = std::path::PathBuf::from(input);
    let mut names: Vec<_> = std::fs::read_dir(&input)
        .unwrap()
        .map(|e| e.unwrap().path())
        .filter(|p| p.is_dir())
        .collect();
    names.sort();
    assert_eq!(names.len(), 2, "two fixtures");
    for fixture in names {
        let label = fixture.file_name().unwrap().to_string_lossy().to_string();
        let parties = std::fs::read_to_string(input.join(format!("{label}.parties"))).unwrap();
        let parties: Vec<&str> = parties.lines().collect();
        let (root, other) = (parties[0], parties[1]);
        for (who, from, to) in [("root", root, other), ("other", other, root)] {
            let tmp = tempfile::tempdir().unwrap();
            pr823_copy_dir(&fixture, tmp.path());
            let report = transfer_fee_quote(TransferFeeQuoteOptions {
                data_dir: tmp.path().into(),
                from: from.to_string(),
                to: to.to_string(),
                amount: 1_000,
                sequence: None,
                memo_type: None,
                memo_format: None,
                memo_data: None,
            })
            .expect("quote with no committed entry listed");
            println!("PROBE_QUOTE {label} {who} {}", serde_json::to_string(&report).unwrap());
        }
    }
}
