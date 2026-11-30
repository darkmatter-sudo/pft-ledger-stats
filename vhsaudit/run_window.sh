#!/usr/bin/env bash
# vhsaudit window on this host, read-only (run from the repo root as the agent user). Prints every
# command it runs and its output, with the home directory, the user name and the host name redacted.
#   start  N   record the postfiatd container ID/StartedAt and clock sync, deploy `git archive` of HEAD
#              (vhsaudit/) root-owned to /var/lib/pft-vhsaudit/run-N/code, then start the recorder as a
#              transient unit running as `nobody` (run_host.sh re-enters the collector after a failure)
#   status N   unit state, last log lines, record line counts
#   finish N   after the unit ended: pack record (gzip -9 -n), VHS and VL bodies and the collector log
#              into vhsaudit/data/run-N/, SHA-256 manifest, container ID/StartedAt again (must be unchanged)
# Nothing is changed on the node: no docker exec, no postfiatd/config/container change; the recorder
# only connects to the node's PUBLIC WebSocket port on loopback.
set -uo pipefail
stage=${1:-}
N=${2:?usage: run_window.sh start N | status N | finish N}
export TZ=UTC
PY=${PY:-/usr/bin/python3}
VC=${VC:-postfiatd}
D=${DATA_ROOT:-vhsaudit/data}/run-$N
W="/var/lib/pft-vhsaudit/run-$N"
U="vhsaudit-window-$N"
H1=$(hostname -s)
red() { sed -u -E "s#$HOME#~#g; s#\b$(id -un)\b#<user>#g; s#\b$H1\b#<host>#g"; }
x() {
	echo "\$ $*" | red
	(eval "$*") 2>&1 | red
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)"
	return "$rc"
}
FAILS=0
must() { x "$@" || FAILS=$((FAILS + 1)); }
container() { must "sudo docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} restarts={{.RestartCount}}' $VC | tee $1"; }
clock() { must "timedatectl show -p NTPSynchronized; sudo chronyc -n tracking | grep -E '^(Stratum|System time|Last offset|RMS offset|Leap status)'"; }
K="vhsaudit/collect_vhsaudit.py vhsaudit/wsclient.py vhsaudit/run_host.sh"
echo "# vhsaudit $stage run-$N | $(date -u +%FT%TZ) | $(lsb_release -ds) | $($PY --version) | git $(git rev-parse HEAD)" | red
case "$stage" in
start)
	must "git status --short | wc -l | grep -qx 0 && echo 'work tree clean'"
	C=$(git rev-parse HEAD)
	if [ -e "$D" ] || sudo test -e "$W"; then
		echo "run-$N exists already"
		exit 3
	fi
	mkdir -p "$D"
	echo "== before: container ID + StartedAt, clock sync"
	container "$D/container-before.txt"
	clock
	echo "== deploy git archive $C (root-owned code, data dir owned by nobody)"
	must "git archive $C vhsaudit | sudo sh -c 'set -e; install -d -m 755 $W $W/code; install -d -o nobody -g nogroup -m 755 $W/data; tar -x --no-same-owner -C $W/code; chown -R root:root $W/code; chmod -R a+rX,go-w $W/code'"
	must "(cd $W/code && sha256sum $K) | tee $D/deploy-sha256.txt"
	must "sha256sum $K | diff - $D/deploy-sha256.txt && echo 'deployed = HEAD (3/3 sha256)'"
	[ "$FAILS" = 0 ] || {
		echo "RESULT: FAIL before start ($FAILS)"
		exit 1
	}
	echo "== start the recorder"
	must "sudo systemd-run --collect --quiet --unit $U -p User=nobody -p Group=nogroup -p Nice=10 -p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p ReadWritePaths=$W/data bash $W/code/vhsaudit/run_host.sh $W/data"
	;;
status)
	must "systemctl is-active $U || true"
	must "sudo tail -n 5 $W/data/collect.log"
	must "sudo grep -c . $W/data/record.ndjson; sudo grep -c '\"ev\":\"vhs\"' $W/data/record.ndjson; sudo grep -E '\"ev\":\"(gap|disc|session|vhs_skip)\"' $W/data/record.ndjson | cut -c1-200"
	;;
finish)
	must "! systemctl is-active -q $U && echo 'recorder ended'"
	must "sudo tail -n 3 $W/data/collect.log"
	echo "== record -> $D (gzip -9 -n), raw sha256 = sha256 of the unpacked copy"
	must "sudo cat $W/data/record.ndjson | gzip -9 -n > $D/record.ndjson.gz && sudo sha256sum < $W/data/record.ndjson && zcat $D/record.ndjson.gz | sha256sum"
	must "sudo cp -r $W/data/vhs $W/data/vl $D/ && sudo cp $W/data/collect.log $D/collect.log && sudo chown -R $(id -u):$(id -g) $D && ls $D/vhs | wc -l"
	must "(cd $D && sha256sum record.ndjson.gz collect.log vhs/*.json vl/*.json) > $D/SHA256SUMS && wc -l < $D/SHA256SUMS"
	must "$PY -I vhsaudit/collect_vhsaudit.py verify-bodies --out $D"
	echo "== after: container ID + StartedAt (must equal before), clock sync"
	container "$D/container-after.txt"
	must "diff $D/container-before.txt $D/container-after.txt && echo 'container unchanged: ID + StartedAt + restart count equal'"
	clock
	;;
*)
	echo "usage: run_window.sh start N | status N | finish N"
	exit 2
	;;
esac
echo "$(date -u +%FT%TZ) $stage run-$N: $FAILS check(s) failed -> $([ "$FAILS" = 0 ] && echo PASS || echo FAIL)"
[ "$FAILS" = 0 ]
