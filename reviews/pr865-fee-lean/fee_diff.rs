//! Read the shared JSONL inputs on stdin and print the Rust fee functions' results (null = None).
//! review-run.sh copies it into crates/execution/examples/ of a scratch worktree; not part of PR #865.
use postfiat_execution::fee_schedule_v1::{
    canonical_state_bytes, minimum_fee_v1, tx_proof_units_v1, SigScheme, TxFamily, TxMetrics,
};
use serde_json::{json, Value};
use std::io::{BufRead, Write};

fn family(s: &str) -> TxFamily {
    use TxFamily::*;
    match s {
        "TransparentTransfer" => TransparentTransfer,
        "FastPayCert" => FastPayCert,
        "FastPayUnwrap" => FastPayUnwrap,
        "FastPayDeposit" => FastPayDeposit,
        "FastLaneCertificate" => FastLaneCertificate,
        "FastSwapSettlement" => FastSwapSettlement,
        "Sp1Groth16Asset" => Sp1Groth16Asset,
        "NavCoinMint" => NavCoinMint,
        "OrchardNative" => OrchardNative,
        "AssetOrchardSwap" => AssetOrchardSwap,
        "AssetOrchardPrivateEgress" => AssetOrchardPrivateEgress,
        "AssetOrchardPrivatePrimary" => AssetOrchardPrivatePrimary,
        "PqBiniusShielded" => PqBiniusShielded,
        "NftMint" => NftMint,
        "NftOfferAccept" => NftOfferAccept,
        "GovernanceQuorumBatch" => GovernanceQuorumBatch,
        "GovernanceRelayedBatch" => GovernanceRelayedBatch,
        other => panic!("unknown family {other}"),
    }
}

fn scheme(s: &str) -> SigScheme {
    match s {
        "MlDsa65" => SigScheme::MlDsa65,
        "MlDsa87" => SigScheme::MlDsa87,
        "SlhDsaRoot" => SigScheme::SlhDsaRoot,
        "SlhDsaRootWithEveryday" => SigScheme::SlhDsaRootWithEveryday,
        other => panic!("unknown scheme {other}"),
    }
}

fn main() {
    let stdout = std::io::stdout();
    let mut out = stdout.lock();
    for line in std::io::stdin().lock().lines() {
        let v: Value = serde_json::from_str(&line.unwrap()).unwrap();
        let n = |k: &str| v[k].as_u64().unwrap_or_else(|| panic!("{k} not u64"));
        let b = |k: &str| v[k].as_bool().unwrap();
        let m = TxMetrics {
            family: family(v["family"].as_str().unwrap()),
            sig_scheme: scheme(v["sig_scheme"].as_str().unwrap()),
            payload_bytes: n("payload_bytes"),
            creates_new_account: b("creates_new_account"),
            creation_reserve: n("creation_reserve"),
            quorum_votes: n("quorum_votes"),
            input_count: n("input_count"),
            output_count: n("output_count"),
            proof_count: n("proof_count"),
            orchard_action_count: n("orchard_action_count"),
            governance_work: n("governance_work"),
            amendment_count: n("amendment_count"),
            fastpay_pruning_active: b("fastpay_pruning_active"),
            pq_multiplier_bps: n("pq_multiplier_bps"),
        };
        let row = json!({
            "id": v["id"],
            "minimum_fee_v1": minimum_fee_v1(&m),
            "tx_proof_units_v1": tx_proof_units_v1(&m),
            "canonical_state_bytes": canonical_state_bytes(&m),
        });
        writeln!(out, "{row}").unwrap();
    }
}
