
// ---- review-only edge cases (darkmatter-sudo review of PR #953; not part of the PR) ----
// Newer-head port of edge/handover_edge.rs for 23b5a005 (appended by newhead.sh): same six tests and assertions;
// only the three API changes of 5506e458 are followed (MockFastPayHandover.next -> next_by_height,
// verify_finality_quorum takes expected_epoch, CobaltState fields private: E6 builds its state from the row).
mod review_edge {
    use super::*;

    // Epoch 7 of six members with former IDs, exactly as blk8_three_block_handover_... builds it.
    fn committee6() -> CommitteeInfo {
        let members: Vec<CommitteeMember> = (0..6)
            .map(|i| {
                CommitteeMember::with_former_id(
                    format!("v{}", i + 1),
                    six().public[i],
                    [i as u8 + 1; 64],
                )
            })
            .collect();
        CommitteeInfo::new(chain(), 7, members, Digest([0x33; 48])).unwrap()
    }

    fn handover(committee: &CommitteeInfo) -> MockFastPayHandover {
        let mut epochs = BTreeMap::new();
        epochs.insert(1, (7, committee.clone()));
        MockFastPayHandover {
            epochs,
            next_by_height: BTreeMap::new(),
            closing_height: None,
            handover_height: None,
        }
    }

    fn header(committee: &CommitteeInfo) -> Blk3Header {
        let c = chain();
        Blk3Header {
            domain: Blk3SigningDomain {
                chain_id: c.chain_id().to_owned(),
                genesis_hash: c.genesis_hash,
                protocol_version: c.protocol_version,
                committee_epoch: 7,
                committee_root: committee.root().unwrap(),
            },
            height: 500,
            parent_block_id: Digest([0x22; 48]),
            payload_hash: Digest([0x33; 48]),
            state_root: Digest([0x44; 48]),
            bridge_exit_root: None,
            pftl_uniswap_receipt_root: None,
            external_lane_export_root: None,
            time_and_late_votes_root: Some(Digest([0x55; 48])),
        }
    }

    // One valid precommit by each listed committee position (positions may repeat).
    fn votes(header: &Blk3Header, committee: &CommitteeInfo, positions: &[usize]) -> Vec<Blk3Vote> {
        let bid = header.fastpay_block_id();
        positions
            .iter()
            .map(|&p| {
                let m = &committee.members[p];
                let k = six()
                    .public
                    .iter()
                    .position(|pk| pk == m.block_key.as_ref())
                    .unwrap();
                let msg = Blk3Vote::signing_bytes(
                    header,
                    bid,
                    0,
                    Blk3VotePhase::Precommit,
                    &m.member_id,
                    ML_DSA_87_SCHEME_TAG,
                );
                let sig = signature::sign(
                    MlDsa87,
                    &six().keys[k].private_key,
                    CONSENSUS_VOTE_CONTEXT,
                    &msg,
                )
                .unwrap();
                Blk3Vote {
                    view: 0,
                    phase: Blk3VotePhase::Precommit,
                    validator_id: m.member_id,
                    scheme_tag: ML_DSA_87_SCHEME_TAG,
                    signature: sig,
                }
            })
            .collect()
    }

    // BLK-3 "Who signs": q = floor(2n/3) + 1 = 5 for n = 6. The PR's own tests only submit 5 or 6 valid votes.
    #[test]
    fn review_edge_e1_four_of_six_precommits_are_not_a_quorum_and_five_are() {
        let committee = committee6();
        assert_eq!(committee.quorum(), 5);
        let (h, hd) = (handover(&committee), header(&committee));
        assert_eq!(
            Blk3Vote::verify_finality_quorum(&h, &hd, 7, 0, &votes(&hd, &committee, &[0, 1, 2, 3])),
            Err(HandoverError::InsufficientVotes { have: 4, need: 5 })
        );
        assert_eq!(
            Blk3Vote::verify_finality_quorum(&h, &hd, 7, 0, &votes(&hd, &committee, &[0, 1, 2, 3, 4])),
            Ok(hd.fastpay_block_id())
        );
    }

    // A second valid vote by the same member must be refused, not counted towards the quorum.
    #[test]
    fn review_edge_e2_a_repeated_signer_is_refused_even_when_it_would_reach_quorum() {
        let committee = committee6();
        let (h, hd) = (handover(&committee), header(&committee));
        for positions in [&[0, 1, 2, 3, 3][..], &[0, 1, 2, 3, 4, 4][..], &[5, 5, 5, 5, 5][..]] {
            assert_eq!(
                Blk3Vote::verify_finality_quorum(&h, &hd, 7, 0, &votes(&hd, &committee, positions)),
                Err(HandoverError::DuplicateSigner),
                "positions {positions:?}"
            );
        }
    }

    // Start parts are untrusted input: only canonical padded standard Base64 decodes (RFC 4648 section 3.5).
    #[test]
    fn review_edge_e3_strict_base64_accepts_only_canonical_padded_input() {
        assert_eq!(decode_standard_base64("QQ==").unwrap(), b"A");
        assert_eq!(decode_standard_base64("QUI=").unwrap(), b"AB");
        assert_eq!(decode_standard_base64("QUJD").unwrap(), b"ABC");
        assert_eq!(decode_standard_base64("QUJDQQ==").unwrap(), b"ABCA");
        for bad in [
            "", "QQ", "QQ=", "QR==", "QV==", "QUJ=", "QUK=", "QQ=A", "Q===", "QQ==QUJD", " QQ=", "QQ==\n", "QU-D",
            "QU_D", "QUJD====",
        ] {
            assert_eq!(
                decode_standard_base64(bad),
                Err(StartLedgerError::InvalidPartEncoding),
                "input {bad:?}"
            );
        }
    }

    // COB-11 / COB-21 (3) refuse an all-zero 2,592-byte block key; the maintainer's review of #953 (point 1) says
    // signature::validate_public_key accepts it. It failed at dd1c56d3; 5506e458 adds wire::validate_block_key, so it is
    // expected to pass here.
    #[test]
    fn review_edge_e4_an_all_zero_block_key_is_refused_in_a_committee() {
        let mut members: Vec<CommitteeMember> = (0..6)
            .map(|i| {
                CommitteeMember::with_former_id(
                    format!("v{}", i + 1),
                    six().public[i],
                    [i as u8 + 1; 64],
                )
            })
            .collect();
        members[0] = CommitteeMember::with_former_id("v1".into(), [0u8; 2_592], [1; 64]);
        assert_eq!(
            CommitteeInfo::new(chain(), 7, members, Digest([0x33; 48])),
            Err(HandoverError::InvalidCommittee)
        );
    }

    // Start approvals: each running member may sign once. Four distinct signers plus a second signature by the last
    // of them must not reach the 5-of-6 quorum (positions must rise strictly); five distinct signers do.
    #[test]
    fn review_edge_e5_a_repeated_approval_position_does_not_count_twice() {
        let c = chain();
        let (content, _) = real_start_content(&c);
        let mut pairs: Vec<(GovernanceMember, &SignatureKeyPair)> = (0..6)
            .map(|i| {
                let m = GovernanceMember::new(
                    format!("v{}", i + 1),
                    six().public[(i + 1) % 6],
                    [i as u8 + 1; 64],
                );
                (m, &six().keys[(i + 1) % 6])
            })
            .collect();
        pairs.sort_by_key(|(m, _)| m.former_id);
        let running: Vec<GovernanceMember> = pairs.iter().map(|(m, _)| m.clone()).collect();
        let signers: Vec<(usize, &SignatureKeyPair)> =
            pairs.iter().enumerate().map(|(idx, (_, kp))| (idx, *kp)).collect();
        let decision = CobaltNameDecision {
            digest: content.digest(),
            payer: [0xaa; 32],
        };
        let batch_id = cobalt_name_batch_id(&c, &decision);
        let unsigned = cobalt_name_unsigned_batch_json(&decision, batch_id);
        let batch = |who: &[(usize, &SignatureKeyPair)]| CobaltNameBatch {
            decision: decision.clone(),
            batch_id,
            profile_approval: sign_governance(&c, 100, 1, &unsigned, &running, who),
        };
        let apply = |b: &CobaltNameBatch| {
            CobaltState::default().apply_name_decision(
                &c,
                100,
                0,
                GovernanceHashAlgorithm::Sha3_384,
                b,
                &running,
                true,
            )
        };
        let repeated = [signers[0], signers[1], signers[2], signers[3], signers[3]];
        assert_eq!(apply(&batch(&repeated)).err(), Some(StartLedgerError::InvalidSignature));
        assert!(apply(&batch(&signers[..5])).is_ok());
    }

    // cobalt.state SBK1 rows are untrusted on recovery: a completed-content row whose value or key spells the same
    // bytes in upper-case hex is not the canonical encoding and must be refused (BLK-4: rows round-trip byte for
    // byte); the canonical row decodes.
    #[test]
    fn review_edge_e6_upper_case_hex_in_a_complete_row_is_refused() {
        let raw = b"raw-start-bytes".to_vec();
        let d = Digest(hash_bytes(START_CONTENT_TAG, &raw).try_into().unwrap());
        let key = [vec![0x43], bytes_to_hex(&d.0).into_bytes()].concat();
        let lower = format!("\"{}\"", bytes_to_hex(&raw));
        let rows = BTreeMap::from([(key.clone(), lower.clone().into_bytes())]);
        let state = CobaltState::from_sbk1_rows(&rows).unwrap();
        assert_eq!(state.complete().get(&d), Some(&raw));
        assert_eq!(state.to_sbk1_rows(), rows);
        let upper_value = BTreeMap::from([(key.clone(), lower.to_uppercase().into_bytes())]);
        assert!(CobaltState::from_sbk1_rows(&upper_value).is_err(), "upper-case value hex accepted");
        let upper_key = [vec![0x43], bytes_to_hex(&d.0).to_uppercase().into_bytes()].concat();
        let upper_key_rows = BTreeMap::from([(upper_key, lower.into_bytes())]);
        assert!(CobaltState::from_sbk1_rows(&upper_key_rows).is_err(), "upper-case key hex accepted");
    }
}
