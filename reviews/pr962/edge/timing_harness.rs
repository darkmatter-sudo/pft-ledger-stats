
// ---- Review-only timing harness for PR #962 (darkmatter-sudo review; not part of the PR, never pushed upstream).
// Appended to crates/consensus_cobalt/src/v2/sync_tests.rs at BOTH base and head by timing.sh and run from a --release
// test binary with --nocapture. It uses only APIs that exist at base and head (mark_block_final, prune_finalized,
// tick), so the same code measures both. Output: one "TIMING ..." line per measurement; direction only, no SLA.
mod review_timing_pr962 {
    use super::*;
    use std::time::Instant;

    const SLOTS: u64 = 50;
    const NOOP_ITERS: usize = 20;

    fn ms(t: Instant) -> f64 {
        t.elapsed().as_secs_f64() * 1000.0
    }

    #[test]
    fn review_timing_noop_and_check_prune_on_50_pruned_slots() {
        // cargo prints "test NAME ... " without a newline before --nocapture output; end that line first.
        println!();
        let mut n = node(0, uniform(0));
        let mut prev = START;
        let mut listed = Vec::new();
        let t = Instant::now();
        for k in 1..=SLOTS {
            let a = fee(k, prev, k);
            let d = a.digest().unwrap();
            let v = val(&a, k * STEP);
            n.propose(a).unwrap();
            proof(&mut n, k, v);
            listed.push((k, v));
            prev = d;
        }
        let z = SLOTS * STEP;
        println!("TIMING setup_ms={:.3} slots={SLOTS}", ms(t));
        let t = Instant::now();
        n.mark_block_final(z, listed.clone()).unwrap();
        n.prune_finalized().unwrap();
        let s = n.stored_state();
        println!(
            "TIMING first_prune_ms={:.3} pruned_slots={} frames={} frame_bytes={}",
            ms(t),
            s.pruned_slots.len(),
            s.stored_frames.len(),
            s.stored_frames.iter().map(Vec::len).sum::<usize>()
        );
        assert_eq!(s.pruned_slots.len() as u64, SLOTS);

        // No-op L1 blocks: z unchanged, nothing new listed.
        let mut noop = Vec::new();
        for _ in 0..NOOP_ITERS {
            let t = Instant::now();
            n.mark_block_final(z, []).unwrap();
            n.mark_block_final(z, listed.clone()).unwrap();
            n.prune_finalized().unwrap();
            noop.push(ms(t));
        }
        assert_eq!(n.stored_state(), s, "no-op iterations must not change StoredState");
        noop.sort_by(f64::total_cmp);
        println!(
            "TIMING noop_iter_ms median={:.3} min={:.3} max={:.3} iters={NOOP_ITERS}",
            noop[NOOP_ITERS / 2],
            noop[0],
            noop[NOOP_ITERS - 1]
        );

        // One real CHECK prune: emit a CHECK at z + STEP, finalize z + STEP, prune the expired CHECK.
        let next_z = z + STEP;
        assert!(!n.tick(next_z).unwrap().is_empty());
        n.mark_block_final(next_z, []).unwrap();
        let t = Instant::now();
        n.prune_finalized().unwrap();
        let after = n.stored_state();
        println!(
            "TIMING check_prune_ms={:.3} frames={} pruned_checks_through={:?}",
            ms(t),
            after.stored_frames.len(),
            after.pruned_checks_through
        );
        assert_eq!(after.pruned_checks_through, Some(next_z));
    }
}
