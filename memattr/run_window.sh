#!/usr/bin/env bash
# Two-host memattr live window, read-only (run from the repo root on the validator, as the agent user;
# the sentry is reached as `ssh relay`). Prints every command it runs and its output, with the home
# directory, the user name and both host names redacted.
#   start  N HOURS [INTERVAL]  record container IDs/StartedAt on both hosts, deploy `git archive` of HEAD
#                   (memattr/ + runguard/check_runguard.py) ROOT-OWNED to /var/lib/pft-memattr/run-N/code
#                   on both (data dir owned by the sampler's uid), require runguard (static scan of this
#                   runner + live check of the deployed code on both hosts), start both samplers as root
#                   transient units at the same time, then require `pft-privesc audit` PASS PE-EXEC-OK on
#                   both hosts while the units are active
#   finish N        after both units ended: copy both raw sample files to memattr/data/live/run-N/, container
#                   IDs/StartedAt again (must be unchanged), and read back every operator ntfy topic since
#                   the window start: every message is listed by title, memattr-caused ones are counted
# Nothing is changed on either node: no docker exec, no postfiatd/config/container change.
set -uo pipefail
stage=${1:-}
N=${2:?usage: run_window.sh start N HOURS [INTERVAL] | finish N}
export TZ=UTC
PY=${PY:-/usr/bin/python3}
RELAY=${RELAY:-relay}
VC=${VC:-postfiatd}
SC=${SC:-postfiatd-sentry}
D=${DATA_ROOT:-memattr/data/live}/run-$N
VW="/var/lib/pft-memattr/run-$N"
SW="/var/lib/pft-memattr/run-$N"
H1=$(hostname -s)
H2=$(ssh -o BatchMode=yes "$RELAY" 'hostname -s' </dev/null)
red() { sed -u -E "s#$HOME#~#g; s#\b$(id -un)\b#<user>#g; s#\b$H1\b#<validator-host>#g; s#\b$H2\b#<sentry-host>#g"; }
x() {
	printf '$' | red
	printf ' %q' "$@" | red
	echo
	("$@") 2>&1 | red
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)"
	return "$rc"
}
FAILS=0
must() { x "$@" || FAILS=$((FAILS + 1)); }
R() { ssh -o BatchMode=yes "$RELAY" "$1" </dev/null; }
RI() { ssh -o BatchMode=yes "$RELAY" "$1"; } # passes stdin (deploy archive)
containers() {
	must bash -c "sudo docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} restarts={{.RestartCount}}' $VC | tee $1.validator"
	must bash -c "ssh -o BatchMode=yes $RELAY \"docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} restarts={{.RestartCount}}' $SC\" </dev/null | tee $1.sentry"
}
echo "# memattr $stage run-$N | $(date -u +%FT%TZ) | $(lsb_release -ds) | $($PY --version) | git $(git rev-parse HEAD)" | red
case "$stage" in
start)
	HOURS=${3:?hours}
	INTERVAL=${4:-300}
	must bash -c "git status --short | wc -l | grep -qx 0 && echo 'work tree clean'"
	C=$(git rev-parse HEAD)
	if [ -e "$D" ] || sudo test -e "$VW" || R "test -e $SW"; then
		echo "run-$N exists already"
		exit 3
	fi
	mkdir -p "$D"
	date +%s >"$D/window-start-epoch"
	echo "window start epoch: $(cat "$D/window-start-epoch")"
	echo "== before: container IDs + StartedAt"
	containers "$D/containers-before"
	echo "== deploy git archive $C to both hosts (root-owned code, data dir owned by the sampler's uid)"
	P="memattr runguard/check_runguard.py"
	must bash -c "git archive $C $P | sudo sh -c 'set -e; install -d -m 755 $VW $VW/code; install -d -o $(id -u) -g $(id -g) -m 755 $VW/data; tar -x --no-same-owner -C $VW/code; chown -R root:root $VW/code; chmod -R a+rX,go-w $VW/code'"
	must bash -c "git archive $C $P | ssh -o BatchMode=yes $RELAY 'set -e; install -d -m 755 $SW $SW/code; install -d -o nobody -g nogroup -m 755 $SW/data; tar -x --no-same-owner -C $SW/code; chown -R root:root $SW/code; chmod -R a+rX,go-w $SW/code'"
	K="memattr/sample_live.sh runguard/check_runguard.py"
	must bash -c "(cd $VW/code && sha256sum $K) | tee $D/deploy-sha256.validator"
	must bash -c "ssh -o BatchMode=yes $RELAY 'cd $SW/code && sha256sum $K' </dev/null | tee $D/deploy-sha256.sentry"
	must bash -c "sha256sum $K | diff - $D/deploy-sha256.validator && diff $D/deploy-sha256.validator $D/deploy-sha256.sentry && echo 'deployed = HEAD on both hosts (2/2 sha256)'"
	echo "== runguard: no root unit may execute code a non-root user can change"
	must "$PY" -I runguard/check_runguard.py static memattr/run_window.sh
	must "$PY" -I "$VW/code/runguard/check_runguard.py" live --path "$VW/code"
	must R "/usr/bin/python3 -I $SW/code/runguard/check_runguard.py live --path $SW/code"
	[ "$FAILS" = 0 ] || {
		echo "RESULT: FAIL before start ($FAILS)"
		exit 1
	}
	echo "== start both samplers ($HOURS h, every $INTERVAL s)"
	U="memattr-window-$N"
	SB="-p Nice=10 -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p NoNewPrivileges=yes"
	# unquoted on purpose: runguard's static scan stops at the first quote (all values are fixed words)
	# shellcheck disable=SC2086,SC2046
	must sudo systemd-run --collect --quiet --unit $U -p Nice=10 -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p NoNewPrivileges=yes -p ReadWritePaths=$VW/data --setenv=RUN_UID=$(id -u) --setenv=RUN_GID=$(id -g) --setenv=CONTAINER=$VC bash $VW/code/memattr/sample_live.sh $VW/data validator $HOURS $INTERVAL
	must R "systemd-run --collect --quiet --unit $U $SB -p ReadWritePaths=$SW/data --setenv=RUN_UID=65534 --setenv=RUN_GID=65534 --setenv=CONTAINER=$SC bash $SW/code/memattr/sample_live.sh $SW/data sentry $HOURS $INTERVAL"
	sleep 15
	must bash -c "systemctl is-active $U && ssh -o BatchMode=yes $RELAY 'systemctl is-active $U' </dev/null"
	must bash -c "cat $VW/data/collect.log && ssh -o BatchMode=yes $RELAY 'cat $SW/data/collect.log' </dev/null"
	must bash -c "grep -c '^=== end' $VW/data/samples.txt && ssh -o BatchMode=yes $RELAY \"grep -c '^=== end' $SW/data/samples.txt\" </dev/null"
	must bash -c "head -n 3 $VW/data/samples.txt && ssh -o BatchMode=yes $RELAY 'head -n 3 $SW/data/samples.txt' </dev/null"
	must bash -c "grep -cE '^(No such file|cat:|tail:|grep:)' $VW/data/samples.txt | grep -qx 0 && ssh -o BatchMode=yes $RELAY \"grep -cE '^(No such file|cat:|tail:|grep:)' $SW/data/samples.txt\" </dev/null | grep -qx 0 && echo 'first samples: 0 read errors on both hosts'"
	echo "== unit sandbox (both hosts)"
	PROPS="-p User -p NoNewPrivileges -p ProtectSystem -p ProtectHome -p PrivateTmp -p ReadWritePaths"
	# shellcheck disable=SC2086 # PROPS is a list of options
	must systemctl show $PROPS "$U"
	must R "systemctl show $PROPS $U"
	echo "== pft-privesc audit while both root units are active (exec chain of every root unit)"
	must bash -c "systemctl show -p ExecStart --value $U | grep -o 'argv\\[\\]=[^;]*'"
	must R "systemctl show -p ExecStart --value $U | grep -o 'argv\\[\\]=[^;]*'"
	must bash -c "systemctl is-active $U && { a=\$(sudo pft-privesc audit) || :; printf '%s\\n' \"\$a\" | grep -E 'PE-EXEC|^RESULT'; printf '%s\\n' \"\$a\" | grep -q '^PASS PE-EXEC-OK'; }"
	must R "systemctl is-active $U && { a=\$(pft-privesc audit) || :; printf '%s\\n' \"\$a\" | grep -E 'PE-EXEC|^RESULT'; printf '%s\\n' \"\$a\" | grep -q '^PASS PE-EXEC-OK'; }"
	;;
finish)
	U="memattr-window-$N"
	must bash -c "! systemctl is-active -q $U && ! ssh -o BatchMode=yes $RELAY 'systemctl is-active -q $U' </dev/null && echo 'both samplers ended'"
	must bash -c "cat $VW/data/collect.log && ssh -o BatchMode=yes $RELAY 'cat $SW/data/collect.log' </dev/null"
	echo "== raw samples -> $D (sha256 on each host = sha256 of the copy)"
	must bash -c "cp $VW/data/samples.txt $D/validator.samples.txt && sha256sum < $VW/data/samples.txt && sha256sum < $D/validator.samples.txt"
	must bash -c "ssh -o BatchMode=yes $RELAY 'cat $SW/data/samples.txt' </dev/null > $D/sentry.samples.txt && ssh -o BatchMode=yes $RELAY 'sha256sum < $SW/data/samples.txt' </dev/null && sha256sum < $D/sentry.samples.txt"
	must bash -c "cp $VW/data/collect.log $D/collect-validator.log && ssh -o BatchMode=yes $RELAY 'cat $SW/data/collect.log' </dev/null > $D/collect-sentry.log"
	must bash -c "grep -c '^=== end' $D/validator.samples.txt $D/sentry.samples.txt"
	must bash -c "grep -cE '^(No such file|cat:|tail:|grep:)' $D/validator.samples.txt $D/sentry.samples.txt | grep -c ':0$' | grep -qx 2 && echo '0 read errors in both sample files'"
	echo "== after: container IDs + StartedAt (must equal before)"
	containers "$D/containers-after"
	must bash -c "diff $D/containers-before.validator $D/containers-after.validator && diff $D/containers-before.sentry $D/containers-after.sentry && echo 'containers unchanged: IDs + StartedAt + restart counts equal on both hosts'"
	echo "== operator ntfy topics since the window start (topic names not printed)"
	since=$(cat "$D/window-start-epoch")
	OPS=$(mktemp -p "$HOME/.cache")
	{
		for f in /etc/postfiat-monitor.env /etc/pft-integrity.env; do sudo -n sed -n 's/^NTFY_TOPIC=//p' "$f" 2>/dev/null; done
		# shellcheck disable=SC2016 # $f expands on the sentry
		R 'for f in /etc/pft-watchdog/ntfy.env /etc/pft-integrity.env /etc/pft-alertpath/ntfy.env /etc/postfiat-monitor.env; do sed -n "s/^NTFY_TOPIC=//p" $f 2>/dev/null; done'
		sed -n 's|^NTFY_URL=.*/||p' "$HOME/.config/pft-alerts/ntfy.env" 2>/dev/null
	} | tr -d "\"'\r" | grep -E '^[A-Za-z0-9_-]{8,}$' | sort -u >"$OPS"
	echo "operator topics to read back: $(wc -l <"$OPS")"
	[ "$(wc -l <"$OPS")" -ge 2 ] || FAILS=$((FAILS + 1))
	SELF='memattr|PFTPrivesc|PFTSchedEntry|PFTJob|PFTIntegrity|PFTBudget'
	tot=0 self=0 i=0
	while read -r t; do
		i=$((i + 1))
		titles=$(curl -s -m 15 "https://ntfy.sh/$t/json?poll=1&since=$since" | jq -r 'select(.event == "message") | "\(.time | todate) \(.title // "-")"')
		n=$(grep -c . <<<"$titles")
		s=$(grep -cE "$SELF" <<<"$titles")
		echo "operator topic #$i: $n message(s) since the window start, $s matching the self-caused pattern"
		[ "$n" = 0 ] || printf '%s\n' "$titles" | red | sed 's/^/  /'
		tot=$((tot + n))
		self=$((self + s))
	done <"$OPS"
	rm -f "$OPS"
	echo "self-caused pattern: $SELF"
	echo "operator topics read back: $i, messages since the window start: $tot, self-caused: $self"
	[ "$self" = 0 ] || FAILS=$((FAILS + 1))
	;;
*)
	echo "usage: run_window.sh start N HOURS [INTERVAL] | finish N"
	exit 2
	;;
esac
echo "$(date -u +%FT%TZ) $stage run-$N: $FAILS check(s) failed -> $([ "$FAILS" = 0 ] && echo PASS || echo FAIL)"
[ "$FAILS" = 0 ]
