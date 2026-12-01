# runguard: root transient units must not execute user-writable code

Several folders here start recorders as **root** transient units (`sudo systemd-run ...`), because the
collector has to enter the node container's network namespace (`nsenter -n`) before it drops to an
unprivileged user. If the script such a unit runs lives in a directory the agent user (or anyone other
than root) can write, that user can change what root executes: a local privilege-escalation path
(`pft-privesc` reports it as `PE-EXEC-UNIT`). `roundtime/run_window.sh` at main `1311bc7` had exactly
this shape on the validator (line 83: `bash $VW/code/roundtime/run_host.sh` with
`VW="$HOME/.cache/roundtime-run-$N"`).

`check_runguard.py` (Python 3 stdlib only, read-only) catches it twice:

| mode | what it checks | ids |
|---|---|---|
| `static PATH...` | every `systemd-run` line of the given shell scripts (directories: all `*.sh` below them, `.git`/`.venv` skipped). A unit counts as **root** unless it has `-p User=`/`--uid` other than root or `--user`. Its program, and the script an interpreter (`bash`, `sh`, `python3`, `env`, ...) runs, is resolved through the file's own `NAME=value` assignments (`${NAME:-default}` reads as the default, positional parameters stay unresolved) | `RG-EXEC-USERDIR` (under `$HOME`, `~`, `/home/`, `/tmp/`, `/var/tmp/`, `/dev/shm/`, `/run/user/`), `RG-EXEC-RELATIVE`, `RG-EXEC-UNRESOLVED` (fail closed; a variable below a fixed absolute directory two levels deep, e.g. `/var/lib/pft-roundtime/run-$N`, is left to the live check) |
| `live --path P...` | P and every parent up to `/`, and for a directory everything below it: no symlink, owner root, no group/other write (a sticky directory such as `/tmp` is accepted only as a parent) | `RG-LIVE-SYMLINK`, `RG-LIVE-OWNER`, `RG-LIVE-WRITABLE`, `RG-LIVE-MISSING` |

Output: one `FINDING <id> <file:line or path> <reason>` line per finding, then one `OK`/`FAIL` summary.
Exit 0 clean, 1 findings, 2 usage or read error. `--trusted-uid UID` is a test hook (temp trees in
pytest are owned by the test user); the runners never pass it.

## The roundtime fix

`roundtime/run_window.sh start` now

1. deploys `git archive HEAD` (roundtime/, txflow/wsclient.py, runguard/check_runguard.py) on **both**
   hosts to `/var/lib/pft-roundtime/run-N/code`, `chown -R root:root` + `chmod -R a+rX,go-w`; the data
   dir `/var/lib/pft-roundtime/run-N/data` stays owned by the recorder's uid (agent user on the
   validator, `nobody` on the sentry), so the recorder still writes its record and log there;
2. requires `check_runguard.py static roundtime/run_window.sh` and `live --path .../code` on both hosts
   (the deployed copy) to pass, before the `FAILS` gate that guards `systemd-run`;
3. after the start, shows each unit's `ExecStart` argv and requires `PASS PE-EXEC-OK` from
   `pft-privesc audit` on both hosts while the units are active.

`roundtime/run_host.sh` (root) appends its own lines to `collect.log` through
`setpriv --reuid=RUN_UID --regid=RUN_GID --clear-groups tee -a`, so a symlink planted in the
user-owned data dir cannot turn those appends into root writes. The published `roundtime/REPORT.md`
and `roundtime/data/run-01/` are not touched.

## Run

```sh
# static scan of the whole repo, and of the old runner (control, must report line 83):
python3 -I runguard/check_runguard.py static .
python3 -I runguard/check_runguard.py static tests/fixtures/runguard/run_window_main_1311bc7.sh.txt

# live check of deployed code:
python3 -I runguard/check_runguard.py live --path /var/lib/pft-roundtime/run-02/code

# tests and lint:
python3 -m pytest -q tests/test_runguard.py
ruff check runguard tests/test_runguard.py && ruff format --check runguard tests/test_runguard.py
shellcheck runguard/*.sh roundtime/*.sh
# recorded: tests, lint, old-runner control and repo-wide scan (here, then in a fresh public clone):
bash runguard/checks.sh tests 2>&1 | tee runguard/logs/01-tests.log
bash runguard/checks.sh fresh <commit> 2>&1 | tee runguard/logs/03-fresh-clone.log

# two-host smoke window (15 min) with the fixed runner; smoke report under runguard/smoke/,
# records under roundtime/data/run-02/:
bash runguard/smoke.sh 02 0.25 2>&1 | tee runguard/logs/02-smoke-run-02.log
```

`smoke.sh` records `roundtime/REPORT.md`'s sha256 and the Prometheus alerts before the start, runs
`roundtime/run_window.sh start` / `finish` with `REPORT=runguard/smoke/REPORT-run-N.md`, and afterwards
requires REPORT.md unchanged (sha256 and `git diff`), no Prometheus alert that became active after the
start, and zero messages on both operator ntfy topics since the start (topics redacted in the log).
Container IDs and StartedAt of both nodes must be equal before and after (`run_window.sh finish`).

`tests/fixtures/runguard/run_window_main_1311bc7.sh.txt` is `git show 1311bc7:roundtime/run_window.sh`
byte for byte (a test compares them when the commit is in the clone); its `.txt` name keeps it out of
the repo-wide `*.sh` scan.
