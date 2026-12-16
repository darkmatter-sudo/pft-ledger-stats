// Review-only edge tests for postfiatorg/postfiatl1v2 PR #760 (valuation_scale guard on the Aave and
// Hyperliquid legs). Not part of the PR. review-run.sh copies this file into
// crates/reserve-proof-types/src/ and includes it, once each, inside the `mod tests` of aave_v3.rs and
// hyperliquid_receipt.rs, next to a two-line shim:
//     fn pr760_case() -> (ReserveProofContextV1, SourceManifestEntryV1, SourceObservationV1)
//         -> the PR's aave_guest_dispatch_case() / hyperliquid_guest_dispatch_case()
//     const PR760_LEG: &str = "Aave proof" / "Hyperliquid receipt"   (the guard's leg label)
// so every case below runs once per leg. Case ids are predeclared here; expected results:
//   E01 scale 1e8 (the PR's own value)            -> accepted, both dimensions        (control)
//   E02 scale 1e8 - 1                              -> refused by the guard
//   E03 scale 1e8 + 1                              -> refused by the guard
//   E04 scale 1e9 (one decimal more)               -> refused by the guard
//   E05 scale 1                                    -> refused by the guard
//   E06 scale u64::MAX                             -> refused by the guard
//   E07 scale 1e6 + wrong adapter_kind             -> adapter-kind error, not the guard (order)
//   E08 scale 1e6 + adapter_schema_version 2       -> adapter-schema error, not the guard (order)
//   E09 scale 1e8 + other valuation_unit_id        -> accepted: the guard checks the scale only
//   E10 scale 1e6                                  -> exact guard message (source id, leg, both scales)
//   E11 scale 1e6 + quantity trust class Attested  -> trust-class error, not the guard (order)
//   E12 scale 1e8 + gross_assets + 1               -> refused by the adapter verifier (guard is no bypass)
//   E13 non-adapter Controlled evidence, scale 1e6 -> accepted (guard applies to Aave/Hyperliquid only)
//   E14 Chainlink verifier, scale 1e8              -> accepted                          (control)
//   E15 Chainlink verifier, scale 1e6              -> PolicyMismatch (Chainlink binds the scale itself)
//   E16 Chainlink verifier, other valuation_unit_id-> PolicyMismatch (Chainlink binds the unit id)
use super::*;
use crate::evm_chainlink_valuation::{
    verify_evm_chainlink_valuation_v1, EvmChainlinkValuationError,
};
use crate::{EvidenceDimensionV1 as Dim, SourceEvidenceV1 as Ev, TrustClassV1 as Tc};

const DIMS: [Dim; 2] = [Dim::Quantity, Dim::Valuation];

type Case = (
    crate::ReserveProofContextV1,
    crate::SourceManifestEntryV1,
    crate::SourceObservationV1,
);

fn with_scale(scale: u64) -> Case {
    let (mut context, entry, observation) = pr760_case();
    context.valuation_scale = scale;
    (context, entry, observation)
}

fn run(case: &Case, dim: Dim) -> Result<(), String> {
    crate::verify_observation_evidence(&case.0, &case.1, &case.2, dim)
}

fn assert_guard_refuses(scale: u64) {
    let case = with_scale(scale);
    for dim in DIMS {
        let error = run(&case, dim).expect_err("guard must refuse");
        assert!(error.contains("valuation_scale"), "{dim:?}: {error}");
        assert!(error.contains(&format!("is {scale}")), "{dim:?}: {error}");
    }
}

#[test]
fn e01_scale_1e8_accepted() {
    let case = with_scale(100_000_000);
    for dim in DIMS {
        run(&case, dim).unwrap();
    }
}

#[test]
fn e02_scale_1e8_minus_1_refused() {
    assert_guard_refuses(99_999_999);
}

#[test]
fn e03_scale_1e8_plus_1_refused() {
    assert_guard_refuses(100_000_001);
}

#[test]
fn e04_scale_1e9_refused() {
    assert_guard_refuses(1_000_000_000);
}

#[test]
fn e05_scale_1_refused() {
    assert_guard_refuses(1);
}

#[test]
fn e06_scale_u64_max_refused() {
    assert_guard_refuses(u64::MAX);
}

#[test]
fn e07_wrong_adapter_kind_reported_before_scale() {
    let mut case = with_scale(1_000_000);
    case.1.adapter_kind = "pr760-not-an-adapter".to_string();
    for dim in DIMS {
        let error = run(&case, dim).unwrap_err();
        assert!(error.contains("adapter schema 1"), "{dim:?}: {error}");
        assert!(!error.contains("valuation_scale"), "{dim:?}: {error}");
    }
}

#[test]
fn e08_wrong_schema_version_reported_before_scale() {
    let mut case = with_scale(1_000_000);
    case.1.adapter_schema_version = 2;
    for dim in DIMS {
        let error = run(&case, dim).unwrap_err();
        assert!(error.contains("adapter schema 1"), "{dim:?}: {error}");
        assert!(!error.contains("valuation_scale"), "{dim:?}: {error}");
    }
}

#[test]
fn e09_other_valuation_unit_id_accepted_at_1e8() {
    let mut case = with_scale(100_000_000);
    case.0.valuation_unit_id = "aa".repeat(48);
    for dim in DIMS {
        run(&case, dim).unwrap();
    }
}

#[test]
fn e10_exact_guard_message() {
    let case = with_scale(1_000_000);
    let expected = format!(
        "source {} {PR760_LEG} values are USD at scale 100000000; the context valuation_scale is 1000000",
        case.1.source_id
    );
    for dim in DIMS {
        assert_eq!(run(&case, dim).unwrap_err(), expected, "{dim:?}");
    }
}

#[test]
fn e11_trust_class_reported_before_scale() {
    let mut case = with_scale(1_000_000);
    case.1.quantity_evidence_class = Tc::Attested;
    let error = run(&case, Dim::Quantity).unwrap_err();
    assert!(error.contains("trust class mismatch"), "{error}");
    assert!(!error.contains("valuation_scale"), "{error}");
}

#[test]
fn e12_guard_does_not_bypass_adapter_verifier() {
    let mut case = with_scale(100_000_000);
    case.2.gross_assets += 1;
    for dim in DIMS {
        let error = run(&case, dim).unwrap_err();
        assert!(error.contains("verification failed"), "{dim:?}: {error}");
        assert!(!error.contains("valuation_scale"), "{dim:?}: {error}");
    }
}

#[test]
fn e13_controlled_evidence_not_guarded() {
    let mut case = with_scale(1_000_000);
    case.1.quantity_evidence_class = Tc::Controlled;
    case.1.valuation_evidence_class = Tc::Controlled;
    let controlled = Ev::Controlled {
        evidence_commitment: "99".repeat(48),
    };
    case.2.quantity_evidence = controlled.clone();
    case.2.valuation_evidence = controlled;
    for dim in DIMS {
        run(&case, dim).unwrap();
    }
}

#[test]
fn e14_chainlink_scale_1e8_accepted() {
    let (proof, quantities, context) = crate::evm_chainlink_valuation::tests::fixture();
    assert_eq!(context.valuation_scale, 100_000_000);
    verify_evm_chainlink_valuation_v1(&proof, &quantities, &context).unwrap();
}

#[test]
fn e15_chainlink_binds_scale() {
    let (proof, quantities, mut context) = crate::evm_chainlink_valuation::tests::fixture();
    context.valuation_scale = 1_000_000;
    let error = verify_evm_chainlink_valuation_v1(&proof, &quantities, &context).unwrap_err();
    assert_eq!(error, EvmChainlinkValuationError::PolicyMismatch);
}

#[test]
fn e16_chainlink_binds_unit_id() {
    let (proof, quantities, mut context) = crate::evm_chainlink_valuation::tests::fixture();
    context.valuation_unit_id = "aa".repeat(48).leak();
    let error = verify_evm_chainlink_valuation_v1(&proof, &quantities, &context).unwrap_err();
    assert_eq!(error, EvmChainlinkValuationError::PolicyMismatch);
}
