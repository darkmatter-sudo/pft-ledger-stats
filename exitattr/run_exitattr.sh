#!/usr/bin/env bash
# Recorded run of exitattr (read-only). One log per step: exitattr/logs/NN-<step>.log
#   bash exitattr/run_exitattr.sh collect NN START END   # collector into exitattr/data, with host checks
#   bash exitattr/run_exitattr.sh hostcheck NN SINCE     # StartedAt + integrity + operator-topic count
# Host checks: both containers' StartedAt, pft-integrity verify on both hosts, and the number of messages on
# the operator's ntfy topics since the step began (topics read from root-owned env files into a 0600 temp
# file, never printed). Nothing on either host is changed.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
D=exitattr
STEP=${1:?step}
N=${2:?log number}
NTFY=${NTFY:-https://ntfy.sh}
TOPIC_ENVS="/etc/pft-integrity.env /etc/pft-maint/ntfy.env /etc/pft-watchdog/ntfy.env /etc/postfiat-monitor.env /opt/pft-agent/config.env"
LOG="$D/logs/$N-$STEP.log"
mkdir -p "$D/logs"
[ -e "$LOG" ] && {
	echo "$LOG exists" >&2
	exit 2
}
fails=0
# host names are read at run time so they never enter the repo
H1=$(hostname)
H2=$(ssh -o BatchMode=yes relay hostname)
U=$(id -un)
if [ -z "$H1" ] || [ -z "$H2" ]; then
	echo "cannot read host names" >&2
	exit 2
fi
red() { sed -E "s/\b([0-9]{1,3}\.){3}[0-9]{1,3}\b/<redacted-ip>/g; s/$H1|$H2/<host>/g; s/\b$U\b/<user>/g"; }
x() {
	echo "\$ $*" | red >>"$LOG"
	bash -c "$*" 2>&1 | red >>"$LOG"
	local rc=${PIPESTATUS[0]}
	echo "(exit $rc)" >>"$LOG"
	[ "$rc" -eq 0 ] || fails=$((fails + 1))
	return "$rc"
}
TOPICS=$(mktemp)
chmod 600 "$TOPICS"
trap 'rm -f "$TOPICS"' EXIT
for f in $TOPIC_ENVS; do sudo -n cat "$f" 2>/dev/null; done | sed -nE 's/^(NTFY_TOPIC|TOPIC)=//p' |
	tr -d "\"'\r" | grep -E '^[A-Za-z0-9_-]{8,}$' | sort -u >"$TOPICS"
topic_msgs() { # SINCE_EPOCH -> message count on all operator topics (-1 = a topic could not be read)
	local n=0 t out
	while read -r t; do
		out=$(curl -s --max-time 20 "$NTFY/$t/json?poll=1&since=$1") || {
			echo -1
			return
		}
		n=$((n + $(printf '%s\n' "$out" | jq -c 'select(.event == "message")' | wc -l)))
	done <"$TOPICS"
	echo "$n"
}
hostcheck() { # SINCE_EPOCH
	x "sudo -n docker inspect -f 'validator postfiatd StartedAt={{.State.StartedAt}} RestartCount={{.RestartCount}}' postfiatd"
	x "ssh -o BatchMode=yes relay \"sudo -n docker inspect -f 'sentry postfiatd-sentry StartedAt={{.State.StartedAt}} RestartCount={{.RestartCount}}' postfiatd-sentry\""
	x "sudo -n pft-integrity verify | sed -n '1p;\$p'"
	x "ssh -o BatchMode=yes relay 'sudo -n pft-integrity verify' | sed -n '1p;\$p'"
	echo "\$ topic_msgs $1   # operator ntfy topics ($(wc -l <"$TOPICS") topics, names not printed), messages since $(date -u -d "@$1" +%FT%TZ)" >>"$LOG"
	local m
	m=$(topic_msgs "$1")
	echo "operator_ntfy_messages=$m" >>"$LOG"
	[ "$m" = 0 ] || fails=$((fails + 1))
}
t0=$(date +%s)
{
	echo "# exitattr step $STEP | log $N | $(date -u +%FT%TZ) | commit $(git rev-parse HEAD) | $(python3 --version)"
	echo "# tree: $(git status --porcelain -- "$D" | grep -vc "^?? $D/logs/") changed paths under $D (logs excluded)"
} >"$LOG"
case "$STEP" in
collect)
	START=${3:?start} END=${4:?end}
	x "test -z \"\$(git status --porcelain -- $D/*.py $D/*.sh)\" && echo 'code tree clean'"
	x "sudo -n postfiat-health | tail -3"
	hostcheck "$t0"
	x "test ! -e $D/data/raw || { echo 'data/raw exists'; false; }"
	x "python3 -u $D/collect_exitattr.py --start $START --end $END --out $D/data/raw"
	x "cd $D/data/raw && sha256sum counter_runs.csv windows.json slices.jsonl logs.jsonl meta.json | tee ../SHA256SUMS && wc -lc counter_runs.csv windows.json slices.jsonl logs.jsonl meta.json"
	x "n=\$(cat $D/data/raw/*.json* $D/data/raw/*.csv | grep -cE '\\b([0-9]{1,3}\\.){3}[0-9]{1,3}\\b|\\bn[1-9A-HJ-NP-Za-km-z]{50,52}\\b|$H1|$H2|$U|/home/'); echo \"redaction grep hits=\$n\"; test \"\$n\" = 0"
	hostcheck "$t0"
	;;
hostcheck)
	hostcheck "${3:?since epoch}"
	;;
*)
	echo "unknown step $STEP" >&2
	exit 2
	;;
esac
echo "RESULT: $([ "$fails" -eq 0 ] && echo PASS || echo "FAIL ($fails)") | $(date -u +%FT%TZ)" >>"$LOG"
tail -1 "$LOG"
[ "$fails" -eq 0 ]
