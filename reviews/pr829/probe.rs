    // ---- PR #829 review probe (scratch copy only; never committed upstream) ----
    // Prices N fixtures with fresh hedged ML-DSA signatures exactly as the PR's
    // price_settlement_half does, and checks every result against check_fastswap_fee.
    #[test]
    fn pr829_review_probe_hedged_settlements() {
        let n: usize = std::env::var("PR829_PROBE_N")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(2000);
        let q = |len: u64| len.div_ceil(512);
        let half_of = |len: u64| (q(len) + 34 * 16 + 500 + 37).div_ceil(2);
        let (mut min_len, mut max_len) = (u64::MAX, 0u64);
        let mut iters = [0usize; 8];
        let (mut crossed, mut crossed_raised, mut oneshot_bad, mut asserts) = (0, 0, 0, 0usize);
        for i in 0..n {
            let mut signed = fixture().signed;
            signed.intent.party_0.fee_burn_pft = 500;
            signed.intent.party_1.fee_burn_pft = 500;
            let cert = settlement_certificate(&signed);
            let settlement = Some((&cert, &cert));
            let len = |s: &SignedFastSwapIntentV1| {
                serde_json::to_vec(&(s, &cert, &cert)).unwrap().len() as u64
            };
            let before = len(&signed);
            min_len = min_len.min(before);
            max_len = max_len.max(before);
            // base pricing: measure once with fees 500, write the fee, no re-measure
            let oneshot = half_of(before);
            // counting copy of the PR's fixpoint loop
            let mut copy = signed.clone();
            let (mut half, mut it) = (0u64, 0usize);
            loop {
                it += 1;
                assert!(it <= 4, "fixpoint did not settle in 4 rounds");
                let next = half_of(len(&copy));
                if next == half {
                    break;
                }
                half = next;
                copy.intent.party_0.fee_burn_pft = half;
                copy.intent.party_1.fee_burn_pft = half;
            }
            iters[it] += 1;
            let real = price_settlement_half(&mut signed, &cert);
            assert_eq!(real, half, "PR helper disagrees with counting copy");
            let after = len(&signed);
            // fixpoint property: the half is the half of the payload actually checked
            assert_eq!(half_of(after), real);
            // 512-byte-step parity: the half rises only when the step count rises from an odd value
            let stepped = q(after) != q(before);
            if stepped {
                crossed += 1;
                assert_eq!(q(after), q(before) + 1);
                assert_eq!(real != oneshot, q(before) % 2 == 1, "step parity rule");
                if real != oneshot {
                    crossed_raised += 1;
                }
            } else {
                assert_eq!(real, oneshot);
            }
            assert!(check_fastswap_fee(&signed, settlement, 10, Some(10)).is_ok());
            signed.intent.party_0.fee_burn_pft = real - 1;
            assert!(check_fastswap_fee(&signed, settlement, 10, Some(10)).is_err());
            signed.intent.party_0.fee_burn_pft = real;
            signed.intent.party_1.fee_burn_pft = real - 1;
            assert!(check_fastswap_fee(&signed, settlement, 10, Some(10)).is_err());
            asserts += 7;
            // what the base test would have concluded for this payload
            let mut base = signed.clone();
            base.intent.party_0.fee_burn_pft = oneshot;
            base.intent.party_1.fee_burn_pft = oneshot;
            let base_ok = check_fastswap_fee(&base, settlement, 10, Some(10)).is_ok();
            if !base_ok {
                oneshot_bad += 1;
            }
            eprintln!(
                "\nPROBE_ROW i={i} before={before} after={after} q_before={} q_after={} oneshot={oneshot} half={real} iters={it} base_check_ok={base_ok}",
                q(before),
                q(after)
            );
        }
        eprintln!(
            "\nPROBE_SUMMARY n={n} min_len={min_len} max_len={max_len} iters1={} iters2={} iters3={} iters4={} crossed_step={crossed} crossed_and_raised={crossed_raised} base_oneshot_rejected={oneshot_bad} asserts_passed={asserts}",
            iters[1], iters[2], iters[3], iters[4]
        );
    }
