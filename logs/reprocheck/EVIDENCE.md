# reprocheck coverage + CI: evidence table

Fix commit (PIN): `cc17d73f5f25f67f64103694772d22113a6190ca` (parent `117929372ac52842bbf32cc4ced2b93c75f3bbd3`, base `f5bdb333640f4047601b25a014c9755ecad74111`).
CI at PIN: https://github.com/darkmatter-sudo/pft-ledger-stats/actions/runs/52532185409 (3/3 jobs success; job logs exported raw, with ANSI codes, to `ci-52532185409/`).
Line numbers below are at PIN for code and in the files of this folder for logs. `SHA256SUMS` covers every file in this list.

| step / clause | file:line at PIN | log:line |
|---|---|---|
| 1. rows for the 8 missing reports, class A | `reprocheck/manifest.tsv` L5 burntrend, L6 delres, L7 dirgraph, L11 exitattr, L18 memos, L29 supplytrend, L30 txapi, L34 txsig (all class A) | `04-base.log` L49 `open=8 (UNKNOWN=8)` at base; `06-fix.log` L14, L15, L16, L20, L27, L38, L39, L43 `PASS A ... byte-identical (sha256 + cmp)` |
| 1. no report numbers edited | `git diff --stat f5bdb33 cc17d73 -- '*REPORT.md'` is empty | every A row compares sha256 + `cmp` against the committed REPORT.md (`06-fix.log` L49) |
| 1. class B rows | none added; the 5 existing B rows are unchanged: manifest L13 growth, L21 objlife, L23 rewardflow, L35 valdomain, L39 vlatency (reasons in column 7, all >= 30 chars) | `06-fix.log` L22, L30, L32, L44, L48 `B_OK` with the reason text |
| 2. --python resolved to absolute, clear missing-path error | `reprocheck/check_repro.py` L299 `resolve_python`, L310 `no such file`, L312 `not an executable file` | `07-mutants.log` L47 M3 relative PASS, L53 M3b exit 2 `no such file` |
| 2. regression tests | `reprocheck/tests/test_reprocheck.py` L216, L227, L235, L244 | `06-fix.log` L79, `08-fresh-clone.log` L96 `1683 passed, 1 skipped` |
| 2. README usage | `README.md` L46, L67; `reprocheck/README.md` L32-34 | - |
| 2. requirements-dev.txt exact pins (direct + transitive) | `requirements-dev.txt` L5-26 (3 direct, 16 transitive, all `==`) | `ci-52532185409/pytest-full.log`, `reprocheck.log`: `pip install -r requirements-dev.txt` + `pip freeze` |
| 3. chart tests skip without matplotlib | `tests/test_acctchurn_report.py` L58, `test_acctflags_analyze.py` L299, `test_keyposture_stats.py` L61, `test_nftflow_stats.py` L69, `test_txmix.py` L117 (`skipUnless`; plus 3 pre-existing importorskip) | `ci-52532185409/pytest-stdlib.log` L223 matplotlib-absent gate, L270-278 SKIPPED, L279 `1675 passed, 9 skipped` |
| 3. three ubuntu-22.04 / Python 3.10 jobs | `.github/workflows/ci.yml` L15/L23 pytest-full, L28/L36 pytest-stdlib, L44/L50 reprocheck; L53-58 offline checker, exit 1 on open > 0 incl. UNKNOWN | `ci-52532185409/pytest-full.log` L317 `1683 passed, 1 skipped`; `reprocheck.log` L334 `SUMMARY reports=38 A_pass=33 B_ok=5 open=0` |
| 4. base open=8 | - | `04-base.log` L1-2 (HEAD f5bdb33), L5 `manifest rows: 30`, L49, L52 exit 1 |
| 4. base relative --python BUILD_FAIL | - | `05-base-relative-python.log` L17 `BUILD_FAIL ... exit 127`, L21 CHECK ok, L23 `RESULT fails=0` |
| 4. fix open=0 | - | `06-fix.log` L5 `manifest rows: 38`, L49 `SUMMARY reports=38 A_pass=33 B_ok=5 open=0`, L105 pft-pubscan CLEAN, L108 exit 0 |
| 4. mutants | `reprocheck/mutants.sh` | `07-mutants.log` L13 control, L23 + L31 deleted row -> `UNKNOWN txsig/REPORT.md`, exit 1; L40 flipped byte -> `DRIFT`, exit 1; L47 relative -> PASS; L53 missing -> exit 2; L55 `RESULT fails=0` |
| 5. anonymous fresh clone | `reprocheck/fresh-clone.sh` | `08-fresh-clone.log` L3-5 credential-less clone + checkout of PIN, L66 `open=0`, L96 `1683 passed, 1 skipped`, L127 exit 0 |

Notes on two class-A commands (no numbers changed):
- `txsig`: the offline rebuild compares `txsig.csv` and `ledgers.csv` with `cmp` and `summary.json` minus the three
  live-RPC call counters (`rpc_calls`, `fallback_rpc_calls`, `rpc_retries`, which only a live run produces), then renders
  the report from the committed summary; the REPORT.md compare is byte-for-byte.
- `supplytrend`: the analyzer reads snapshots by git blob id, so the command runs `git init` + `git hash-object -w` on
  the hash-pinned committed snapshots inside its own temp copy; nothing outside the temp dir is written.
