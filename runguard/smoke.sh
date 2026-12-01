#!/usr/bin/env bash
# Two-host runguard smoke window, read-only towards both nodes (run from the repo root on the validator as
# the agent user, work tree clean). Prints every command and its output with the home directory, user name,
# host names and ntfy topics redacted.
#   1. before: roundtime/REPORT.md sha256 + git state, Prometheus alerts, start epoch
#   2. roundtime/run_window.sh start N HOURS (root-owned deploy, runguard live checks on both hosts, both
#      root units started, pft-privesc PE-EXEC-OK on both hosts while the units are active), with
#      REPORT=runguard/smoke/REPORT-run-N.md so the published roundtime/REPORT.md is never written
#   3. wait for both units to end, then roundtime/run_window.sh finish N (records -> roundtime/data/run-N,
#      container IDs/StartedAt unchanged, smoke report + offline replay cmp)
#   4. after: REPORT.md sha256 and git state unchanged, no Prometheus alert became active since the start,
#      both operator ntfy topics received no message since the start
# Usage: bash runguard/smoke.sh N [HOURS]   (default HOURS 0.25 = 15 minutes)
set -uo pipefail
N=${1:?usage: runguard/smoke.sh N [HOURS]}
HOURS=${2:-0.25}
export TZ=UTC
RELAY=${RELAY:-relay}
PROM=${PROM:-http://127.0.0.1:9090}
NTFY=${NTFY:-https://ntfy.sh}
SMOKE_REPORT="runguard/smoke/REPORT-run-$N.md"
H1=$(hostname -s)
H2=$(ssh -o BatchMode=yes "$RELAY" 'hostname -s' </dev/null)
T1=$(sudo sed -n 's/^NTFY_TOPIC=//p' /etc/postfiat-monitor.env | tr -d '"')
T2=$(sed -n 's#^NTFY_URL=.*/##p' "$HOME/.config/pft-alerts/ntfy.env" | tr -d '"')
if [ -z "$T1" ] || [ -z "$T2" ]; then
	echo "operator topics not found"
	exit 2
fi
red() { sed -u -E "s#$HOME#~#g; s#\b$(id -un)\b#<user>#g; s#\b$H1\b#<validator-host>#g; s#\b$H2\b#<sentry-host>#g; s#$T1#<redacted>#g; s#$T2#<redacted>#g"; }
x() {
	echo "\$ $*" | red
	(eval "$*") 2>&1 | red
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)"
	return "$rc"
}
FAILS=0
must() { x "$@" || FAILS=$((FAILS + 1)); }
S=$(mktemp -d -p "$HOME/.cache" runguard-smoke.XXXXXX)
trap 'rm -rf "$S"' EXIT
echo "# runguard smoke run-$N | $(date -u +%FT%TZ) | git $(git rev-parse HEAD)" | red
T0=$(date -u +%s)
echo "== 1. before (start epoch $T0)"
must "git status --short | wc -l | grep -qx 0 && echo 'work tree clean'"
must "sha256sum roundtime/REPORT.md | tee $S/report-before"
must "test ! -e $SMOKE_REPORT && mkdir -p runguard/smoke && echo 'no smoke report yet'"
must "curl -s --max-time 20 $PROM/api/v1/alerts > $S/alerts-before.json && jq -e '.status == \"success\"' $S/alerts-before.json >/dev/null && jq -r '.data.alerts[] | \"\\(.labels.alertname) \\(.state) since \\(.activeAt[:19])Z \\(.labels.host // .labels.container // \"\")\"' $S/alerts-before.json"
echo "== 2. start (roundtime/run_window.sh start $N $HOURS)"
REPORT=$SMOKE_REPORT bash roundtime/run_window.sh start "$N" "$HOURS"
rc=$?
echo "(run_window.sh start exit $rc)"
[ "$rc" = 0 ] || {
	echo "RESULT: FAIL at start"
	exit 1
}
echo "== 3. wait for both units to end, then finish"
end=$((T0 + $(python3 -I -c 'import sys; print(int(float(sys.argv[1]) * 3600))' "$HOURS") + 900))
while systemctl is-active -q "roundtime-window-$N" || ssh -o BatchMode=yes "$RELAY" "systemctl is-active -q roundtime-window-$N" </dev/null; do
	[ "$(date -u +%s)" -lt "$end" ] || {
		echo "RESULT: FAIL units still active 15 min after the window end"
		exit 1
	}
	sleep 30
done
echo "$(date -u +%FT%TZ) both units ended"
REPORT=$SMOKE_REPORT bash roundtime/run_window.sh finish "$N"
rc=$?
echo "(run_window.sh finish exit $rc)"
[ "$rc" = 0 ] || FAILS=$((FAILS + 1))
echo "== 4. after"
must "sha256sum roundtime/REPORT.md | diff $S/report-before - && git diff --exit-code --stat -- roundtime/REPORT.md && echo 'roundtime/REPORT.md unchanged (sha256 + git diff)'"
must "git status --short -- roundtime/REPORT.md roundtime/data/run-01 | wc -l | grep -qx 0 && echo 'published run-01 report and data untouched'"
must "curl -s --max-time 20 $PROM/api/v1/alerts > $S/alerts-after.json && jq -e '.status == \"success\"' $S/alerts-after.json >/dev/null && jq -r '.data.alerts[] | \"\\(.labels.alertname) \\(.state) since \\(.activeAt[:19])Z \\(.labels.host // .labels.container // \"\")\"' $S/alerts-after.json"
must "jq -r --argjson t0 $T0 '[.data.alerts[] | select((.activeAt[:19] + \"Z\" | fromdateiso8601) >= \$t0)] | \"alerts active since start: \\(length)\", (.[] | \"  \\(.labels.alertname) \\(.state) \\(.labels | tostring)\")' $S/alerts-after.json > $S/new.txt; cat $S/new.txt; head -n 1 $S/new.txt | grep -qx 'alerts active since start: 0'"
for t in T1 T2; do
	must "r=\$(curl -sf --max-time 20 '$NTFY/${!t}/json?poll=1&since=$T0') && n=\$(jq -s 'map(select(.event == \"message\")) | length' <<<\"\$r\") && echo \"operator topic $t: \$n message(s) since start\" && [ \"\$n\" = 0 ]"
done
echo "$(date -u +%FT%TZ) smoke run-$N: $FAILS check(s) failed -> $([ "$FAILS" = 0 ] && echo PASS || echo FAIL)"
[ "$FAILS" = 0 ]
