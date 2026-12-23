main: {"label": "main", "tree_has_block_voters": false, "accepting_voters_takes_header": false, "tip": 8, "compact_vote_activation_height": 1}
pr:   {"label": "pr", "tree_has_block_voters": true, "accepting_voters_takes_header": true, "tip": 8, "compact_vote_activation_height": 1}
| height | certificate | vote scheme | epoch | quorum/n | main SDK reader | PR SDK reader | main observer | PR observer | PR voters == PR observer |
|---|---|---|---|---|---|---|---|---|---|
| 1 | precommit | ML-DSA-87 | 1 | 5/6 | ValueError: invalid compact certificate registry | 5 voters | ValueError: invalid compact certificate registry | 5 voters | yes |
| 2 | precommit | ML-DSA-87 | 1 | 5/6 | ValueError: invalid compact certificate registry | 5 voters | ValueError: invalid compact certificate registry | 5 voters | yes |
| 3 | precommit | ML-DSA-87 | 1 | 5/6 | ValueError: invalid compact certificate registry | 5 voters | ValueError: invalid compact certificate registry | 5 voters | yes |
| 4 | precommit | ML-DSA-87 | 2 | 5/6 | ValueError: invalid compact certificate registry | 6 voters | ValueError: invalid compact certificate registry | 6 voters | yes |
| 5 | precommit | ML-DSA-87 | 2 | 5/6 | ValueError: invalid compact certificate registry | 6 voters | ValueError: invalid compact certificate registry | 6 voters | yes |
| 6 | precommit | ML-DSA-87 | 2 | 5/6 | ValueError: invalid compact certificate registry | 6 voters | ValueError: invalid compact certificate registry | 6 voters | yes |
| 7 | precommit | ML-DSA-87 | 2 | 5/6 | ValueError: invalid compact certificate registry | 6 voters | ValueError: invalid compact certificate registry | 6 voters | yes |
| 8 | precommit | SLH-DSA-SHA2-256s | 3 | 5/6 | ValueError: invalid compact certificate registry | 6 voters | ValueError: invalid compact certificate registry | 6 voters | yes |
pq_wallet.snapshot main: {"ok": false, "error": "ValueError: invalid compact certificate registry"}
pq_wallet.snapshot PR:   {"ok": true, "height": 8, "pairs": 0, "assets": 0}
READERS_RESULT heights=8 pr_ok=8 main_ok=0 pr_errors=0 snapshot_main=error snapshot_pr=ok
