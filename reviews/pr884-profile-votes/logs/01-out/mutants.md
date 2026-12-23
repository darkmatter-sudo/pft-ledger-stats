compact_votes.py sha256 f5e7879dcd9b20c9cfbfd19c040ed048fe6a819e54b72f5e40632f747f2ab6ba
| id | rule removed | failing tests | killed |
|---|---|---|---|
| M01 | precommit reference must equal {certificate_id, signer_positions} of the commit | 6: test_refused[another precommit], test_refused[one position missing], test_refused[position of a validator that did not vote], test_refused[positions out of order], test_refused[unknown field in the reference], test_wallet_accepts_a_checkpoint_on_a_profile_chain | yes |
M01 pytest: 6 failed, 22 passed in 1.02s
| M02 | header certificate_id must equal the precommit certificate_id | 1: test_refused[a header under another certificate] | yes |
M02 pytest: 1 failed, 27 passed in 0.95s
| M03 | block certificate registry_root must equal the registry | 1: test_refused[another registry] | yes |
M03 pytest: 1 failed, 27 passed in 1.07s
| M04 | block certificate validators must equal the registry names | 1: test_refused[another committee] | yes |
M04 pytest: 1 failed, 27 passed in 0.97s
| M05 | block certificate quorum must equal the precommit quorum | 1: test_refused[another quorum] | yes |
M05 pytest: 1 failed, 27 passed in 0.94s
| M06 | the referenced QC must be a precommit | 1: test_refused[a prepare certificate] | yes |
M06 pytest: 1 failed, 27 passed in 0.86s
| M07 | precommit round height must equal the block height | 1: test_refused[the precommit of another round] | yes |
M07 pytest: 1 failed, 27 passed in 1.14s
| M08 | precommit block height must equal the block height | 1: test_refused[the precommit of another block] | yes |
M08 pytest: 1 failed, 27 passed in 0.93s
| M09 | precommit block_id must equal the header block_hash | 1: test_refused[a header of another block] | yes |
M09 pytest: 1 failed, 27 passed in 0.79s
| M10 | a precommit reference may not also carry votes / vote_set | 2: test_refused[a list of votes as well], test_refused[a second set of votes] | yes |
M10 pytest: 2 failed, 26 passed in 0.91s
| M11 | a precommit reference needs a consensus_v2_commit | 1: test_a_reference_without_a_commit_is_refused | yes |
M11 pytest: 1 failed, 27 passed in 0.94s
| M12 | registry keys must have the public key size of the vote scheme | 1: test_refused[a key of the wrong size] | yes |
M12 pytest: 1 failed, 27 passed in 1.00s
| M13 | registry key algorithm must equal the vote scheme | 1: test_refused[a key of another scheme] | yes |
M13 pytest: 1 failed, 27 passed in 0.94s
| M14 | vote tags must equal the registry scheme's tag | 1: test_refused[votes under another scheme] | yes |
M14 pytest: 1 failed, 27 passed in 0.92s
| M15 | a block before activation may not name a precommit | 1: test_a_block_before_activation_cannot_name_a_precommit | yes |
M15 pytest: 1 failed, 27 passed in 0.88s
compact_votes.py restored: yes
MUTANT_RESULT mutants=15 killed=15 survived=none
