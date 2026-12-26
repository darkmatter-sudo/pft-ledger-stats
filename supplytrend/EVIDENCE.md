# supplytrend evidence map (task_b1e8)

Pins: base `b838c1da6f3eaf78600fd0e1a5395d87409483df` (input snapshots), evidence pin X =
`9b022a05ca1c6eff7574f1371758200ccd14b10c` (code, data, outputs, run log), transcript commit Y = X + `logs/03-fresh-clone.log` + this file.
Code and tests are unchanged since the freeze `dc3902076698a0e8009f5dbc6e1d15e4675a82e6`
(`git diff --stat dc39020 X -- 'supplytrend/*.py' tests/test_supplytrend.py supplytrend/run_supplytrend.sh` is empty).
All line numbers below are from `grep -n` of the files at X (03 log: at Y).

## Card steps and verification clauses -> file / log line

| clause | evidence |
|---|---|
| 1. inventory + hash every committed full-state snapshot at the base pin | `inventory_supplytrend.py` reads git blobs at the pin; `data/inventory.json` (path, blob SHA, bytes/text sha256, rows per snapshot); 02-run.log L10 (command), L32 `RESULT found=21 distinct=21 duplicates=0 conflicts=0 skipped=0` |
| 1. dedupe + conflict-check by ledger_index | `inventory_supplytrend.py` `group()` L183 (conflict rule); tests `test_identical_copy_is_duplicate`, `test_differing_copy_is_conflict`, `test_control_paths_are_skipped`; 02-run.log L32 (0 duplicates, 0 conflicts in the real data) |
| 1. one fresh binary snapshot from the own node | `logs/01-fresh-snapshot.log` L1-L7 (ledger 9234234, 5808 objects, 6 own-node calls, public header equal); `data/fresh-9234234/` |
| 2. native supply to the drop | 02-run.log: 21 `CHECK ... supply ok ... diff=0` lines (table below) |
| 2. independent ledger headers | 02-run.log `CHECK ... header` + `HEADER_RECORD` lines (each record's path printed); binary: `header_hash` lines |
| 2. binary SHAMap roots | 02-run.log `CHECK ... shamap_root ok` for all 6 binary snapshots (table below) |
| 2. failures excluded with stated reasons | 02-run.log L102-L103 (7741387: no second committed header record), L228; `report/REPORT.md` "Excluded snapshots" |
| 3. supply, circulating, concentration, reserve, escrow, paychannel, balance-band, delta metrics | `lib_supplytrend.py` `metrics()` / `delta()`; `report/trend.csv` (20 rows + header); 02-run.log L208-L227 (one ROW per verified snapshot) |
| 3. report, CSV, chart, README | `report/REPORT.md`, `report/trend.csv`, `report/trend.png`, `README.md` (Results section cites 02-run.log) |
| 4. known-answer + tamper negative-control tests | `tests/test_supplytrend.py` (22 tests); 02-run.log L233 `22 passed` |
| 4. >= 6 named single-site mutants killed | 02-run.log L245 (control passes), L246-L258, L259 `MUTANTS 13 caught=13`, L260 `RESULT: PASS (0 not caught)` |
| 4. pytest + ruff | 02-run.log L233, L236 `All checks passed!`, L239 `6 files already formatted` |
| 4. .gitignore before first commit | `supplytrend/.gitignore` is in the first commit dc39020 |
| 4./V. byte-identical offline rebuild, cmp exit 0 | 03-fresh-clone.log L46-L52 (`unshare -cn`: L47 `link lo`, L48 `network: unreachable (curl rc=6)`), L53-L64 six `cmp` with `(exit 0)`, L66-L77 equal sha256 pairs |
| V. fresh clone: tests, ruff, fails=0 | 03-fresh-clone.log L2 (anonymous clone), L7 (X and parent), L14-L35 `sha256sum -c` 20 OK, L38 `22 passed`, L41, L44, L79 `RESULT fails=0` |
| V. no host changes / node restarts / public RPC rate | the only network step is 01 (read-only `server_state`/`ledger`/`ledger_data`, 6 own-node calls, 1 public `ledger` call); 02 and 03 are offline; nothing was installed, restarted or reconfigured |

## Per-snapshot verification (02-run.log line numbers)

| ledger | format | source (at base pin) | rows | supply diff (02-run.log) | header records agree/disagree | header_hash / SHAMap root | status |
|---|---|---|---|---|---|---|---|
| 7429722 | json | `data/state/snapshot-7429722.jsonl.gz` | 4850 | 0 (L36) | 1/0 (L37) | n/a (json) | VERIFIED (L39) |
| 7570042 | json | `acctchurn/data/snapshot-7570042.jsonl.gz` | 4926 | 0 (L41) | 1/0 (L42) | n/a (json) | VERIFIED (L44) |
| 7598607 | json | `acctchurn/data/snapshot-7598607.jsonl.gz` | 4944 | 0 (L46) | 2/0 (L47) | n/a (json) | VERIFIED (L50) |
| 7599848 | json | `nftflow/data/snapshot-7599848.jsonl.gz` | 4946 | 0 (L52) | 3/0 (L53) | n/a (json) | VERIFIED (L57) |
| 7614111 | json | `keyposture/data/snapshot-7614111.jsonl.gz` | 4963 | 0 (L59) | 5/0 (L60) | n/a (json) | VERIFIED (L66) |
| 7628391 | json | `nftflow/data/snapshot-7628391.jsonl.gz` | 4977 | 0 (L68) | 3/0 (L69) | n/a (json) | VERIFIED (L73) |
| 7643241 | json | `keyposture/data/snapshot-7643241.jsonl.gz` | 4978 | 0 (L75) | 6/0 (L76) | n/a (json) | VERIFIED (L83) |
| 7685509 | json | `payflow/data/snapA/snapshot-7685509.jsonl.gz` | 4995 | 0 (L85) | 4/0 (L86) | n/a (json) | VERIFIED (L91) |
| 7714380 | json | `payflow/data/snapB/snapshot-7714380.jsonl.gz` | 5011 | 0 (L93) | 4/0 (L94) | n/a (json) | VERIFIED (L99) |
| 7741387 | json | `growth/data/snapA/snapshot-7741387.jsonl.gz` | 5024 | 0 (L101) | 0/0 (L102) | n/a (json) | EXCLUDED - failed: header (L103) |
| 7769949 | json | `growth/data/snapB/snapshot-7769949.jsonl.gz` | 5048 | 0 (L105) | 3/0 (L106) | n/a (json) | VERIFIED (L110) |
| 7874004 | json | `dormancy/data/A/snapshot-7874004.jsonl.gz` | 5106 | 0 (L112) | 6/0 (L113) | n/a (json) | VERIFIED (L120) |
| 7902546 | json | `dormancy/data/B/snapshot-7902546.jsonl.gz` | 5113 | 0 (L122) | 5/0 (L123) | n/a (json) | VERIFIED (L129) |
| 7907362 | json | `objlife/data/A/snapshot-7907362.jsonl.gz` | 5117 | 0 (L131) | 5/0 (L132) | n/a (json) | VERIFIED (L138) |
| 7935917 | json | `objlife/data/B/snapshot-7935917.jsonl.gz` | 5136 | 0 (L140) | 6/0 (L141) | n/a (json) | VERIFIED (L148) |
| 8290390 | binary | `statehash/data/A/state.jsonl.gz` | 5334 | 0 (L150) | 4/0 (L154) | ok L151 / ok L153 | VERIFIED (L159) |
| 8319190 | binary | `statehash/data/B/state.jsonl.gz` | 5351 | 0 (L161) | 3/0 (L165) | ok L162 / ok L164 | VERIFIED (L169) |
| 8733429 | binary | `tests/fixtures/dirgraph/8733429/state.jsonl.gz` | 5597 | 0 (L171) | 1/0 (L175) | ok L172 / ok L174 | VERIFIED (L177) |
| 8733764 | binary | `dirgraph/data/live-1/snapshot/state.jsonl.gz` | 5601 | 0 (L179) | 3/0 (L183) | ok L180 / ok L182 | VERIFIED (L187) |
| 8871608 | binary | `delres/data/live-1/snapshot/state.jsonl.gz` | 5681 | 0 (L189) | 2/0 (L193) | ok L190 / ok L192 | VERIFIED (L196) |
| 9234234 | binary | `supplytrend/data/fresh-9234234/state.jsonl.gz` | 5808 | 0 (L198) | 1/0 (L202) | ok L199 / ok L201 | VERIFIED (L204) |

The one excluded snapshot still reconciles its supply (L101); it is excluded because no other committed
file at the pin records ledger 7741387, so its header cannot be confirmed.

## Mutants (13 single-site, each must fail tests/test_supplytrend.py)

| mutant | target file:line at pin | killing test(s) (02-run.log line) |
|---|---|---|
| S1 supply sum omits escrow (mutants_supplytrend.py L40) | `lib_supplytrend.py` L99 | test_analyzer_drops_excluded_and_rebuilds_identically, test_clean_snapshots_verify, test_identical_copy_is_duplicate, test_metrics_known_answer ... (L246) |
| S2 channel holds Amount, not Amount - Balance (mutants_supplytrend.py L46) | `lib_supplytrend.py` L125 | test_analyzer_drops_excluded_and_rebuilds_identically, test_clean_snapshots_verify, test_identical_copy_is_duplicate, test_metrics_known_answer ... (L247) |
| S3 native amount keeps the sign bit (mutants_supplytrend.py L52) | `lib_supplytrend.py` L76 | test_address_and_native_amount_known_answers, test_analyzer_drops_excluded_and_rebuilds_identically, test_binary_fixture_reconciles_and_roots, test_clean_snapshots_verify ... (L248) |
| M1 reserve not capped at the balance (mutants_supplytrend.py L58) | `lib_supplytrend.py` L258 | test_reserve_capped_at_balance (L249) |
| M2 Gini rank off by one (mutants_supplytrend.py L64) | `lib_supplytrend.py` L247 | test_metrics_known_answer (L250) |
| M3 top-N share from the smallest accounts (mutants_supplytrend.py L70) | `lib_supplytrend.py` L254 | test_metrics_known_answer (L251) |
| M4 band lower edge exclusive (mutants_supplytrend.py L76) | `lib_supplytrend.py` L279 | test_metrics_known_answer (L252) |
| M5 created/deleted accounts swapped (mutants_supplytrend.py L82) | `lib_supplytrend.py` L289 | test_analyzer_drops_excluded_and_rebuilds_identically, test_delta_known_answer (L253) |
| V1 header check ignores disagreeing records (mutants_supplytrend.py L88) | `verify_supplytrend.py` L255 | test_one_disagreeing_record_beats_agreeing_ones (L254) |
| V2 header records compare ledger_hash only (mutants_supplytrend.py L94) | `verify_supplytrend.py` L145 | test_tamper_record_total_coins_disagrees (L255) |
| V3 SHAMap root check always ok (mutants_supplytrend.py L100) | `verify_supplytrend.py` L169 | test_tamper_binary_blob_fails_root_only (L256) |
| I1 conflict check ignores content (mutants_supplytrend.py L106) | `inventory_supplytrend.py` L183 | test_differing_copy_is_conflict (L257) |
| A1 analyzer keeps excluded snapshots (mutants_supplytrend.py L112) | `analyze_supplytrend.py` L64 | test_analyzer_drops_excluded_and_rebuilds_identically (L258) |

Kill lists ending in `...` are cut by the harness after four names (it prints the first four failing tests).

## History

The fresh-clone dry run at 078cc61 showed all six rebuilt files sha256-identical but `cmp` looked for
the report files one directory too high (script bug, fails=4, unpublished); fixed in 3fe63c6, run 02
re-recorded there (outputs byte-identical), fresh clone 03 then passed.
