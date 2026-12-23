control (unchanged block): PR reader accepted 5
| id | area | case | expected | PR reader (block_voters) | main reader (compact_voters kind 1) | verdict |
|---|---|---|---|---|---|---|
| E01 | registry | two validators share one node_id | refused: invalid compact slot or committee | refused: invalid compact slot or committee | refused: invalid compact slot or committee | as expected |
| E02 | registry | registry rows not in sorted node_id order | refused: invalid compact slot or committee | refused: invalid compact slot or committee | refused: invalid compact slot or committee | as expected |
| E03 | registry | registry served for another height | refused: registry is for another height | refused: registry is for another height | refused: registry is for another height | as expected |
| E04 | registry | SLH-DSA epoch registry but ML-DSA-87 signatures in the precommit | refused: signature scheme differs from registered key | refused: signature scheme differs from registered key | raised KeyError: 'vote_set' | as expected |
| E05 | registry | legacy registry (no vote_scheme) with ML-DSA-65 keys reading an ML-DSA-65 precommit | accepted 5 | accepted 5 | raised KeyError: 'vote_set' | as expected |
| E06 | certificate | precommit vote_set carries another committee root | refused: invalid compact certificate header | refused: invalid compact certificate header | raised KeyError: 'vote_set' | as expected |
| E07 | certificate | header certificate has an explicit votes: null next to precommit | refused: ambiguous block certificate | refused: ambiguous block certificate | refused: ambiguous compact slot | as expected |
| E08 | certificate | precommit vote_set with one trailing byte | refused: trailing compact vote data | refused: trailing compact vote data | raised KeyError: 'vote_set' | as expected |
| E09 | certificate | precommit vote_set in non-canonical base64 (newline inserted) | refused:  | refused: Only base64 data is allowed | raised KeyError: 'vote_set' | as expected |
| E10 | signer-position | duplicate signer position in the reference only | refused: block certificate differs from its precommit | refused: block certificate differs from its precommit | raised KeyError: 'vote_set' | as expected |
| E11 | signer-position | duplicate signer inside the precommit vote_set | refused: invalid compact certificate signer or scheme | refused: invalid compact certificate signer or scheme | raised KeyError: 'vote_set' | as expected |
| E12 | signer-position | signer position equal to committee size (6) | refused: invalid compact certificate signer or scheme | refused: invalid compact certificate signer or scheme | raised KeyError: 'vote_set' | as expected |
| E13 | signer-position | reference positions as strings | refused: block certificate differs from its precommit | refused: block certificate differs from its precommit | raised KeyError: 'vote_set' | as expected |
| E14 | quorum | four of six signers (below 2n/3+1 = 5) | refused: invalid compact certificate committee or quorum | refused: invalid compact certificate committee or quorum | raised KeyError: 'vote_set' | as expected |
| E15 | quorum | certificate and precommit both claim quorum 4 | refused: invalid compact certificate committee or quorum | refused: invalid compact certificate committee or quorum | raised KeyError: 'vote_set' | as expected |
| E16 | quorum | all six validators signed | accepted 6 | accepted 6 | raised KeyError: 'vote_set' | as expected |
| E17 | precommit | precommit names the right block but view 3 (view is not part of the reference) | accepted 5 | accepted 5 | raised KeyError: 'vote_set' | as expected |
| E18 | precommit | certificate.precommit is null | refused: block certificate differs from its precommit | refused: block certificate differs from its precommit | raised KeyError: 'vote_set' | as expected |
| E19 | precommit | precommit names another block id at the same height | refused: block certificate differs from its precommit | refused: block certificate differs from its precommit | raised KeyError: 'vote_set' | as expected |
| E20 | precommit | consensus_v2_commit is an empty object | refused: block certificate names a precommit but the block has no commit | refused: block certificate names a precommit but the block has no commit | raised KeyError: 'vote_set' | as expected |
| E21 | precommit | commit without precommit_qc (prepare_qc only) | refused:  | raised KeyError: 'precommit_qc' | raised KeyError: 'vote_set' | FINDING |
| E22 | precommit | prepare_qc and precommit_qc swapped | refused: invalid compact certificate header | refused: invalid compact certificate header | raised KeyError: 'vote_set' | as expected |
EDGE_RESULT cases=22 as_expected=21 findings=E21
