    // ---- review-only base-compatible redial test (darkmatter-sudo review of PR #948; not part of the PR) ----
    // Adapted from the PR's periodic_sync_redials_a_lost_member_and_resumes_the_interrupted_request: same setup and
    // loss, but it uses only APIs that exist at base (no configured_peers, REDIAL_INTERVAL or ConfiguredPeer), so it
    // compiles on both sides and shows the redial repair as a behavioural red at base.

    #[test]
    fn review_base_redial_lost_dialed_member_comes_back_without_a_new_connect() {
        let dir = tempfile::tempdir().unwrap();
        let (a, b) = (signer(1), signer(2));
        let mut left =
            CobaltV2Node::create_new(dir.path().join("a"), remote_config(&a, &b), &a, &check)
                .unwrap();
        let mut right =
            CobaltV2Node::create_new(dir.path().join("b"), remote_config(&b, &a), &b, &check)
                .unwrap();
        let target = right.local_addr().unwrap();
        left.connect(target, Some(id(&b))).unwrap();
        drive_until(|| {
            left.poll().unwrap();
            right.poll().unwrap();
            left.traffic.received.contains_key(&31) && right.traffic.received.contains_key(&31)
        });
        // The listener drops the dialer's inbound socket; only the dialer knows a listening address.
        let incoming = right.peers().next().unwrap().0;
        right.disconnect(incoming);
        drive_until(|| {
            left.poll().unwrap();
            left.peers().next().is_none()
        });
        // No further connect() call: the dialer must come back by itself within 8 s (head redials after 2 s).
        let end = Instant::now() + Duration::from_secs(8);
        while left.peers().next().is_none() {
            assert!(
                Instant::now() < end,
                "REVIEW: dialer did not redial the lost member within 8 s"
            );
            left.poll().unwrap();
            right.poll().unwrap();
            std::thread::sleep(Duration::from_millis(1));
        }
        assert_eq!(left.peers().collect::<Vec<_>>(), [(target, id(&b))]);
    }
