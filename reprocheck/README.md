# reprocheck: can every published report be rebuilt from what is committed?

This repo publishes 39 `REPORT.md` files (one per analyzer folder plus the root report). Each README says
how its report was made, but nothing checked that the committed data and code still produce the committed
bytes. `reprocheck/` checks every report, offline:

- **class A**: the report is rebuilt in a fresh temp dir that holds only the tracked code (`*.py`, `*.sh`,
  `*.toml`) plus the row's hash-pinned inputs. The command runs under `unshare -rn` (no network at all), and
  the result must be byte-identical to the committed report (sha256 and `cmp`). Inputs that are not listed
  never reach the sandbox, so an incomplete input list fails instead of passing by accident.
- **class B**: the report cannot be rebuilt from committed data. The row must give a specific reason
  (at least 30 characters, not a placeholder) and pin the committed files its numbers come from.

Nothing here touches a node or the network. Stdlib only; the analyzers themselves need the repo `.venv`
(matplotlib), installed from the exact pins in [`requirements-dev.txt`](../requirements-dev.txt). CI runs the
full check on every push (`reprocheck` job in [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) and
fails when any report is open, including a tracked `REPORT.md` without a manifest row.

| file | what it is |
|---|---|
| `check_repro.py` | the checker: status per report, TSV + Markdown output, summary counts, exit 1 when open > 0 |
| `manifest.tsv` | one row per tracked `REPORT.md`: `report folder class cmd output inputs reason` |
| `tests/test_reprocheck.py` | synthetic git repos: pass, byte drift, missing / untracked / changed input, missing reason, stale and unknown rows, unlisted input, manifest errors, one-byte mutation (only the mutated report is flagged), relative / bare-name / missing / non-executable `--python` |
| `mutants.sh` | `bash reprocheck/mutants.sh REV [--base]`: on a throwaway clone of REV, a control plus three mutants: txsig manifest row deleted (-> UNKNOWN, exit 1), one byte of `txmix/report/REPORT.md` changed (-> DRIFT, exit 1), relative `--python` (-> PASS; `--base`: the pre-fix BUILD_FAIL exit 127) and a missing relative `--python` (-> exit 2 with message) |
| `record.sh` | one recorded run for `logs/reprocheck/` (`--full` adds the whole pytest suite, the vlatency analyzer-part rebuild, ruff, shellcheck, pft-pubscan) |
| `fresh-clone.sh` | anonymous HTTPS clone of a commit under `~/.cache` (not `/tmp`, which is noexec on hardened hosts), then `record.sh LABEL --full` (`fresh-clone.sh SHA [LABEL]`, default `03-fresh-clone`) |
| `rewardflow-local.sh` | the one rebuild that needs a deliberately uncommitted input (see class B below) |

## Usage

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # from the repo root
python3 -I reprocheck/check_repro.py --python .venv/bin/python --tsv status.tsv --md status.md
python3 -I reprocheck/check_repro.py --python .venv/bin/python --only txflow/report/REPORT.md   # one report
.venv/bin/python -m pytest -q reprocheck/tests
PUBSCAN=/path/to/pft-pubscan bash reprocheck/record.sh LABEL --full
```

`$PY` inside a manifest `cmd` is the `--python` interpreter. Every `cmd` runs in a temp dir, so `--python` is
made absolute first: a path with a `/` is resolved against the directory you start the checker from (a venv
symlink is kept, not followed), a bare name is looked up on `PATH`. A path that does not exist or is not an
executable file stops the run with exit 2 and `check_repro: --python X: no such file (...)` /
`not an executable file (...)`. Before this, a relative `--python` reached `cmd` unchanged and every class-A
rebuild failed with `BUILD_FAIL exit 127`. A full run takes about 15 minutes; most of
that is `valsig` (about 10 minutes), `vhsaudit`, `validators` and `txhygiene`.

Statuses: `PASS` (A, byte-identical), `B_OK` (B, reason and pinned inputs present), and the open ones:
`DRIFT` (rebuilt bytes differ; the first differing line is printed), `BUILD_FAIL` (command failed or wrote
nothing), `MISSING_INPUT` (input absent or not tracked), `STALE_INPUT` (input hash changed), `NO_REASON`
(class B without a specific reason), `STALE` (row for a report that is not tracked), `UNKNOWN` (tracked
report without a row), `BAD_ROW`. Manifest syntax errors (wrong column count, class, folder, hash format,
duplicate rows) exit 2.

## Result

`logs/reprocheck/01-baseline.log` (manifest as first written, at c682e59): 30 reports, 23 A PASS, 3 B OK,
**open=4**. `logs/reprocheck/02-final.log` (at the commit that adds this README; the log header shows its SHA): **open=0**, 25 A byte-identical, 5 B with reasons.
`logs/reprocheck/03-fresh-clone.log`: the same run from an anonymous fresh clone.

| baseline open item | cause | fix |
|---|---|---|
| `nunl/report/REPORT.md` MISSING_INPUT | its three inputs lived only under the gitignored `data/nunl/` | committed as `nunl/data/{nunl.jsonl.gz,vl.jsonl.gz,unl-start.json}` (`gzip -9 -n`, 2.8 MB; unpacked sha256 equal to the originals, line counts as in `nunl/logs/18-digests-final.log`); now class A, PASS |
| `txflow/report/REPORT.md` DRIFT, line 1 | `txflow/README.md` reproduce command lacked the published `--title` (it is in `txflow/logs/analyze-2.log` line 3), so line 1 read `# txflow report` | README command fixed; the manifest row uses it; PASS. Code and numbers unchanged |
| `vlatency/report/REPORT.md` MISSING_INPUT | `vl.jsonl` (171 MB) lived only under the gitignored `data/vlatency/` | committed as `vlatency/data/vl.jsonl.gz` (6.4 MB; unpacked sha256 `dcdad806...` = `vlatency/logs/analyze.log` line 3). The rebuild then showed that report lines 1-32 were prepended by hand at publish time, so the row is class B; lines 33-138 rebuild byte-identically (checked by `record.sh --full`) |
| `rewardflow/report/REPORT.md` MISSING_INPUT | `data/rewardflow/data.jsonl` is gitignored | kept uncommitted on purpose: it holds full recipient addresses and `rewardflow/README.md` (Privacy) publishes 6-character prefixes only. Class B; `logs/reprocheck/rewardflow-local-rebuild.log` shows the byte-identical rebuild from that file (sha256 `6e419ba8...`) on the collecting host |

Class B rows (every reason is in `manifest.tsv`, column 7):

| report | why it cannot be rebuilt | what is pinned instead |
|---|---|---|
| `growth/REPORT.md` | hand-written; no script writes it | `growth/data/final/{growth.json,hourly.csv,sizing.csv}`, `SHA256SUMS` (the analyzer rebuilds them byte-identically) |
| `objlife/REPORT.md` | hand-written (added by hand in d252c53) | `objlife/data/{analysis.json,transitions.csv,SHA256SUMS}` |
| `valdomain/REPORT.md` | hand-written; `verify_valdomain.py` writes only `report/{results.json,table.md,validators.csv}` | those three files (they rebuild byte-identically offline) |
| `vlatency/report/REPORT.md` | lines 1-32 prepended by hand (report time, clock offset at that moment, collector log, raw excerpt) | `vlatency/data/vl.jsonl.gz`, `report/summary.json`, `report/validators.csv`; analyzer part checked by `record.sh --full` |
| `rewardflow/report/REPORT.md` | input deliberately not committed (privacy) | `rewardflow/logs/run5-*.log`, `logs/reprocheck/rewardflow-local-rebuild.log` |
| `pubhorizon/REPORT.md` | hand-written (8ebd358, log table 0a1e697); its numbers are cited from generated files | `pubhorizon/report/{horizon-summary.md,map.md}`, `data/{horizon.jsonl,spotchecks.jsonl}` (`reproduce.sh` rebuilds the two report files byte-identically offline) |

## Notes

- `govern/report/REPORT.md` prints the host OS name and NTP state in its header. It rebuilds here (same OS,
  NTP synchronised); on another machine that one header line may differ.
- `keyposture/REPORT.md` is rebuilt from the committed `keyposture/data/stats.{json,md}`; those two files
  come from `stats_key.py`, which needs the uncommitted rewardflow input and is not re-run here.
- Several READMEs write scratch output to `/tmp`. That works for data, but scripts copied there cannot be
  executed on hosts that mount `/tmp` noexec. The manifest commands write only inside their temp dir.

## Logs

| log | what it shows |
|---|---|
| `logs/reprocheck/01-baseline.log` (+ `-status.tsv/.md`) | baseline, open=4, plus pytest / ruff / shellcheck / pft-pubscan |
| `logs/reprocheck/02-final.log` (+ `-status.tsv/.md`) | final, open=0, plus the same checks and the vlatency analyzer-part rebuild |
| `logs/reprocheck/03-fresh-clone.log` | `fresh-clone.sh` at the verified commit: clone, checkout, file hashes, full record |
| `logs/reprocheck/rewardflow-local-rebuild.log` | `rewardflow-local.sh` on the collecting host |
| `logs/reprocheck/04-base.log` (+ `-status.tsv/.md`) | base f5bdb33 before the 8 new rows: 30 rows, open=8 (UNKNOWN=8) |
| `logs/reprocheck/05-base-relative-python.log` | `mutants.sh BASE --base`: relative `--python` at base gives BUILD_FAIL exit 127 |
| `logs/reprocheck/06-fix.log` (+ `-status.tsv/.md`) | fix commit cc17d73: 38 rows, open=0 (33 A byte-identical, 5 B), full pytest, ruff, shellcheck, pft-pubscan |
| `logs/reprocheck/07-mutants.log` | deleted-row, flipped-byte, relative and missing `--python` mutants at cc17d73 |
| `logs/reprocheck/08-fresh-clone.log` | `fresh-clone.sh cc17d73 08-fresh-clone` from an anonymous clone |
| `logs/reprocheck/ci-52532185409/` | raw job logs of the 3-job CI run at cc17d73 |
| `logs/reprocheck/EVIDENCE.md`, `SHA256SUMS` | step-to-file:line/log:line table; sha256 of the files above |

The first draft of 01 printed the interpreter as `~/<checkout path>`; `record.sh` was fixed to print `$PY`
and `.` and the baseline was re-recorded before anything was published.
