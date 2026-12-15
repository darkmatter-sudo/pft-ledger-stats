//! Probes of PR #756 measure.rs: warm-up/sample counts, the state-drift assertion, the printed row.
#[path = "measure.rs"]
pub mod fee_measure;

#[cfg(test)]
mod tests {
    use super::fee_measure::measure;
    use std::cell::Cell;

    #[test]
    fn constant_growth_runs_3_warmups_plus_40_samples_and_prints_a_row() {
        let prepared = Cell::new(0usize);
        let executed = Cell::new(0usize);
        measure(
            "probe_constant",
            7,
            11,
            |i| {
                assert_eq!(i, prepared.get(), "prepare index");
                prepared.set(prepared.get() + 1);
                vec![0u8; 100]
            },
            |s| {
                executed.set(executed.get() + 1);
                s.extend_from_slice(&[1, 2, 3]);
            },
            |s| s.len(),
        );
        println!("PROBE prepared={} executed={}", prepared.get(), executed.get());
        assert_eq!((prepared.get(), executed.get()), (43, 43));
    }

    #[test]
    fn negative_constant_growth_is_accepted() {
        measure("probe_negative", 1, 0, |_| vec![0u8; 10], |s| s.truncate(9), |s| s.len());
    }

    #[test]
    #[should_panic(expected = "probe_drift_sample state drift")]
    fn growth_change_in_a_timed_sample_panics() {
        // iteration 20 = timed sample 18 grows by 2 instead of 1
        measure(
            "probe_drift_sample",
            1,
            0,
            |i| (i, Vec::<u8>::new()),
            |s| s.1.resize(if s.0 == 20 { 2 } else { 1 }, 0),
            |s| s.1.len(),
        );
    }

    #[test]
    #[should_panic(expected = "probe_drift_warmup state drift")]
    fn growth_change_in_a_warmup_panics() {
        // warm-up 1 grows by 0 while warm-up 0 grew by 1
        measure(
            "probe_drift_warmup",
            1,
            0,
            |i| (i, Vec::<u8>::new()),
            |s| s.1.resize(if s.0 == 1 { 0 } else { 1 }, 0),
            |s| s.1.len(),
        );
    }
}
