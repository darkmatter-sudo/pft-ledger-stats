#!/usr/bin/env bash
# Two-host roundtime window, read-only (run from the repo root on the validator, as the agent user;
# the sentry is reached as `ssh relay`). Prints every command it runs and its output, with the home
# directory, the user name and both host names redacted.
#   start  N HOURS  record container IDs/StartedAt and clock sync on both hosts, deploy `git archive`
#                   of HEAD (roundtime/ + txflow/wsclient.py) to both, then start both recorders as
#                   transient units at the same time (run_host.sh, collector re-entered on failure)
#   tests  N        pytest, ruff (repo root and folder cwd), ruff format --check, shellcheck, mutants
#   finish N        after both units ended: pack both records (gzip -9 -n) into roundtime/data/run-N/,
#                   container IDs/StartedAt and clock sync again (must be unchanged), REPORT.md, and an
#                   offline replay in an empty network namespace that must be byte-identical (cmp)
# Nothing is changed on either node: no docker exec, no postfiatd/config/container change; the
# recorders enter only the container's network namespace (run-collector.sh).
set -uo pipefail
stage=${1:-}
N=${2:?usage: run_window.sh start N HOURS | tests N | finish N}
export TZ=UTC
PY=${PY:-/usr/bin/python3}
RELAY=${RELAY:-relay}
VC=${VC:-postfiatd}
SC=${SC:-postfiatd-sentry}
D=${DATA_ROOT:-roundtime/data}/run-$N
REPORT=${REPORT:-roundtime/REPORT.md}
VW="$HOME/.cache/roundtime-run-$N"
SW="/var/lib/pft-roundtime/run-$N"
H1=$(hostname -s)
H2=$(ssh -o BatchMode=yes "$RELAY" 'hostname -s' </dev/null)
red() { sed -u -E "s#$HOME#~#g; s#\b$(id -un)\b#<user>#g; s#\b$H1\b#<validator-host>#g; s#\b$H2\b#<sentry-host>#g"; }
x() {
	echo "\$ $*" | red
	(eval "$*") 2>&1 | red
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)"
	return "$rc"
}
FAILS=0
must() { x "$@" || FAILS=$((FAILS + 1)); }
R() { ssh -o BatchMode=yes "$RELAY" "$1" </dev/null; }
RI() { ssh -o BatchMode=yes "$RELAY" "$1"; } # passes stdin (deploy archive)
containers() {
	must "sudo docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} restarts={{.RestartCount}}' $VC | tee $1.validator"
	must "R \"sudo docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} restarts={{.RestartCount}}' $SC\" | tee $1.sentry"
}
clock() {
	must "timedatectl show -p NTPSynchronized; sudo chronyc -n tracking | grep -E '^(Stratum|System time|Last offset|RMS offset|Leap status)'"
	must "R \"timedatectl show -p NTPSynchronized; sudo chronyc -n tracking | grep -E '^(Stratum|System time|Last offset|RMS offset|Leap status)'\""
}
echo "# roundtime $stage run-$N | $(date -u +%FT%TZ) | $(lsb_release -ds) | $($PY --version) | git $(git rev-parse HEAD)" | red
case "$stage" in
tests)
	VPY=${VPY:-.venv/bin/python}
	export TMPDIR=${TEST_TMPDIR:-$HOME/.cache}
	must "$VPY -m pytest -q -p no:cacheprovider tests/test_roundtime.py"
	must "$VPY -m ruff check roundtime tests/test_roundtime.py && (cd roundtime && ../$VPY -m ruff check .)"
	must "$VPY -m ruff format --check roundtime tests/test_roundtime.py"
	must "shellcheck roundtime/*.sh"
	must "$VPY -u roundtime/mutants_roundtime.py </dev/null"
	;;
start)
	HOURS=${3:?hours}
	must "git status --short | wc -l | grep -qx 0 && echo 'work tree clean'"
	C=$(git rev-parse HEAD)
	if [ -e "$D" ] || [ -e "$VW" ]; then
		echo "run-$N exists already"
		exit 3
	fi
	mkdir -p "$D"
	echo "== before: container IDs + StartedAt, clock sync"
	containers "$D/containers-before"
	clock
	echo "== deploy git archive $C to both hosts"
	must "mkdir -p $VW/code $VW/data && git archive $C roundtime txflow/wsclient.py | tar -x -C $VW/code && chmod -R a+rX $VW"
	must "git archive $C roundtime txflow/wsclient.py | RI 'set -e; install -d -m 755 $SW $SW/code; install -d -o nobody -g nogroup -m 755 $SW/data; tar -x --no-same-owner -C $SW/code; chmod -R a+rX $SW/code'"
	K="roundtime/collect_roundtime.py roundtime/run-collector.sh roundtime/run_host.sh txflow/wsclient.py"
	must "(cd $VW/code && sha256sum $K) | tee $D/deploy-sha256.validator"
	must "R 'cd $SW/code && sha256sum $K' | tee $D/deploy-sha256.sentry"
	must "sha256sum $K | diff - $D/deploy-sha256.validator && diff $D/deploy-sha256.validator $D/deploy-sha256.sentry && echo 'deployed = HEAD on both hosts (4/4 sha256)'"
	[ "$FAILS" = 0 ] || {
		echo "RESULT: FAIL before start ($FAILS)"
		exit 1
	}
	echo "== start both recorders ($HOURS h)"
	must "sudo systemd-run --collect --quiet --unit roundtime-window-$N -p Nice=10 --setenv=RUN_UID=$(id -u) --setenv=RUN_GID=$(id -g) --setenv=CONTAINER=$VC bash $VW/code/roundtime/run_host.sh $VW/data validator $HOURS"
	must "R 'systemd-run --collect --quiet --unit roundtime-window-$N -p Nice=10 --setenv=RUN_UID=65534 --setenv=RUN_GID=65534 --setenv=CONTAINER=$SC bash $SW/code/roundtime/run_host.sh $SW/data sentry $HOURS'"
	sleep 20
	must "systemctl is-active roundtime-window-$N && R 'systemctl is-active roundtime-window-$N'"
	must "head -n 2 $VW/data/collect.log && R 'head -n 2 $SW/data/collect.log'"
	must "grep -c .li.: $VW/data/record.ndjson && R 'grep -c .li.: $SW/data/record.ndjson'"
	;;
finish)
	must "! systemctl is-active -q roundtime-window-$N && ! R 'systemctl is-active -q roundtime-window-$N' && echo 'both recorders ended'"
	must "tail -n 3 $VW/data/collect.log && R 'tail -n 3 $SW/data/collect.log'"
	echo "== records -> $D (gzip -9 -n), raw sha256 on each host = sha256 of the unpacked copy"
	must "gzip -9 -n -c $VW/data/record.ndjson > $D/validator.ndjson.gz && sha256sum < $VW/data/record.ndjson && zcat $D/validator.ndjson.gz | sha256sum"
	must "R 'cat $SW/data/record.ndjson' | gzip -9 -n > $D/sentry.ndjson.gz && R 'sha256sum < $SW/data/record.ndjson' && zcat $D/sentry.ndjson.gz | sha256sum"
	must "cp $VW/data/collect.log $D/collect-validator.log && R 'cat $SW/data/collect.log' > $D/collect-sentry.log && wc -l $D/collect-*.log"
	must "sha256sum $D/validator.ndjson.gz $D/sentry.ndjson.gz"
	echo "== after: container IDs + StartedAt (must equal before), clock sync"
	containers "$D/containers-after"
	must "diff $D/containers-before.validator $D/containers-after.validator && diff $D/containers-before.sentry $D/containers-after.sentry && echo 'containers unchanged: IDs + StartedAt + restart counts equal on both hosts'"
	clock
	echo "== report"
	x "$PY -I -u roundtime/analyze_roundtime.py --a $D/validator.ndjson.gz --b $D/sentry.ndjson.gz --report $REPORT --json $D/results.json"
	echo "(analysis exit is the report verdict, see RESULT above)"
	echo "== offline replay in an empty network namespace (unshare -rn): byte-identical"
	S=$(mktemp -d -p "$HOME/.cache")
	must "unshare -rn sh -c 'ip -o link | wc -l; $PY -I -u roundtime/analyze_roundtime.py --a $D/validator.ndjson.gz --b $D/sentry.ndjson.gz --report $S/REPORT.md --json $S/results.json'"
	must "cmp $REPORT $S/REPORT.md && cmp $D/results.json $S/results.json && echo 'cmp exit 0 (REPORT.md and results.json)'"
	must "sha256sum $REPORT $S/REPORT.md $D/results.json $S/results.json"
	rm -rf "$S"
	;;
*)
	echo "usage: run_window.sh start N HOURS | tests N | finish N"
	exit 2
	;;
esac
echo "$(date -u +%FT%TZ) $stage run-$N: $FAILS check(s) failed -> $([ "$FAILS" = 0 ] && echo PASS || echo FAIL)"
[ "$FAILS" = 0 ]
