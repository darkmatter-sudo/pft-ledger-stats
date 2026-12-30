
    // ---- review-only edge cases (darkmatter-sudo review of PR #948; not part of the PR) ----

    fn review_peer(now: Instant) -> ConfiguredPeer {
        ConfiguredPeer {
            listener: "127.0.0.1:1".parse().unwrap(),
            recent_sockets: BTreeMap::new(),
            connection: None,
            last_attempt: now,
            delay: Duration::ZERO,
        }
    }

    #[test]
    fn review_edge_r1_reset_boundary_is_exactly_one_timeout() {
        let timeout = Duration::from_secs(5);
        for (stood, expected) in [
            (timeout - Duration::from_nanos(1), Duration::from_secs(16)),
            (timeout, REDIAL_INTERVAL),
        ] {
            let mut now = Instant::now();
            let mut peer = review_peer(now);
            for _ in 0..4 {
                peer.attempted(now); // 2, 4, 8, 16
            }
            peer.connection = Some((peer.listener, now));
            now += stood;
            peer.lost(now, timeout);
            assert_eq!(peer.delay, expected, "stood {stood:?}");
            assert!(!peer.due(now + expected - Duration::from_nanos(1)));
            assert!(peer.due(now + expected));
        }
    }

    #[test]
    fn review_edge_r2_second_loss_without_a_connection_does_not_push_the_retry_back() {
        let timeout = Duration::from_secs(5);
        let mut now = Instant::now();
        let mut peer = review_peer(now);
        peer.attempted(now);
        peer.connection = Some((peer.listener, now));
        now += Duration::from_secs(1);
        peer.lost(now, timeout);
        let due_at = now + peer.delay;
        peer.lost(now + Duration::from_secs(1), timeout);
        assert!(peer.due(due_at));
    }

    #[test]
    fn review_edge_r3_mismatch_delay_stays_capped_until_a_connection_stands() {
        let timeout = Duration::from_secs(5);
        let mut now = Instant::now();
        let mut peer = review_peer(now);
        peer.attempted(now);
        // What redial_missing does for an identity mismatch.
        peer.last_attempt = now;
        peer.delay = MAX_REDIAL_INTERVAL;
        for _ in 0..3 {
            now += MAX_REDIAL_INTERVAL;
            assert!(peer.due(now));
            peer.attempted(now);
            assert_eq!(peer.delay, MAX_REDIAL_INTERVAL);
        }
        peer.connection = Some((peer.listener, now));
        now += timeout;
        peer.lost(now, timeout);
        assert_eq!(peer.delay, REDIAL_INTERVAL);
    }
