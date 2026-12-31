// Review-only harness for PR #955 (not part of the PR, never pushed upstream): prints one VEC line per
// (config, K) pair from the PR's own PeerChargeConfig::for_coin_keys(), in the same format as vectors.py,
// so the two outputs can be compared line by line. Copied to crates/network/tests/ by vectors-rust.sh.
use postfiat_network::cobalt_v2::PeerChargeConfig;

#[test]
fn pr955_for_coin_keys_vectors() {
    let d = PeerChargeConfig::default();
    let cases = [
        ("default", d),
        ("zero", PeerChargeConfig { drop_threshold: 0, decay_per_sec: 0, ..d }),
        ("custom_badsig", PeerChargeConfig { bad_signature: 513, ..d }),
        ("u64max_threshold", PeerChargeConfig { drop_threshold: u64::MAX, ..d }),
        (
            "big_per_key",
            PeerChargeConfig {
                drop_threshold_per_coin_key: u64::MAX / 2,
                decay_per_sec_per_coin_key: u64::MAX / 2,
                ..d
            },
        ),
        ("fatal_eq_threshold", PeerChargeConfig { malformed: 512, ..d }),
    ];
    let ks = [0, 1, 2, 3, 4, 300, 1usize << 32, usize::MAX - 1, usize::MAX];
    // cargo prints "test pr955_for_coin_keys_vectors ... " without a newline before --nocapture output; end that
    // line first so every VEC line starts its own line.
    println!();
    let mut n = 0;
    for (name, cfg) in cases {
        for k in ks {
            let c = cfg.for_coin_keys(k);
            println!(
                "VEC {name} k={k} drop={} decay={} duplicate={} malformed={} oversized={} bad_signature={}",
                c.drop_threshold, c.decay_per_sec, c.duplicate, c.malformed, c.oversized, c.bad_signature
            );
            n += 1;
        }
    }
    println!("vectors: {n}");
}
