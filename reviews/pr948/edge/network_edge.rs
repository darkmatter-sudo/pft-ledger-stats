
// ---- review-only edge cases (darkmatter-sudo review of PR #948; not part of the PR) ----

#[test]
fn review_edge_n1_resigned_vote_is_a_repeat_but_a_changed_last_payload_byte_is_new() {
    let mut a = server(0, TransportConfig::default());
    let mut b = server(1, TransportConfig::default());
    let (remote, _) = connect(&mut a, &mut b);
    let peer = a.peers.get_mut(&remote).unwrap();
    let frame = vote(1, 1);
    let sig = postfiat_crypto_provider::ML_DSA_87_SIGNATURE_BYTES;
    assert!(frame.len() > sig);
    assert!(!peer.repeated_live_vote(&frame));
    // Same payload, different signature bytes (first and last signature byte).
    let mut resigned = frame.clone();
    let first_sig = frame.len() - sig;
    resigned[first_sig] ^= 0xff;
    *resigned.last_mut().unwrap() ^= 0xff;
    assert!(peer.repeated_live_vote(&resigned));
    // The byte just before the signature belongs to the payload.
    let mut changed = frame.clone();
    changed[first_sig - 1] ^= 0xff;
    assert!(!peer.repeated_live_vote(&changed));
}

#[test]
fn review_edge_n2_history_is_per_connection() {
    let mut a = server(0, TransportConfig::default());
    let mut b = server(1, TransportConfig::default());
    let mut c = server(2, TransportConfig::default());
    let (to_b, _) = connect(&mut a, &mut b);
    let (to_c, _) = connect(&mut a, &mut c);
    let frame = vote(1, 1);
    assert!(!a.peers.get_mut(&to_b).unwrap().repeated_live_vote(&frame));
    assert!(a.peers.get_mut(&to_b).unwrap().repeated_live_vote(&frame));
    // The first copy on another connection is not a repeat.
    assert!(!a.peers.get_mut(&to_c).unwrap().repeated_live_vote(&frame));
}
