#!/usr/bin/env bash
# One host's recording window: run-collector.sh, re-entered after any non-zero exit (container
# restart, crash) up to MAX_RESTARTS times; the record resumes and keeps the first window end.
# Usage (root, from a transient systemd unit started by run_window.sh):
#   RUN_UID=.. RUN_GID=.. CONTAINER=postfiatd bash run_host.sh OUT_DIR HOST HOURS
# OUT_DIR belongs to RUN_UID, so this root script appends to collect.log only as RUN_UID (setpriv):
# a symlink planted there cannot redirect a root write.
set -uo pipefail
out=${1:?out dir}
host=${2:?host label}
hours=${3:?hours}
: "${RUN_UID:?set RUN_UID}" "${RUN_GID:?set RUN_GID}" "${CONTAINER:?set CONTAINER}"
here="$(cd "$(dirname "$0")" && pwd)"
MAX_RESTARTS=${MAX_RESTARTS:-20}
n=0
logline() { echo "$1" | setpriv --reuid="$RUN_UID" --regid="$RUN_GID" --clear-groups tee -a "$out/collect.log"; }
while :; do
	bash "$here/run-collector.sh" --out "$out" --host "$host" --hours "$hours" --log "$out/collect.log"
	rc=$?
	logline "$(date -u +%FT%TZ) recorder exit=$rc"
	[ "$rc" = 0 ] && break
	n=$((n + 1))
	[ "$n" -le "$MAX_RESTARTS" ] || {
		logline "giving up after $n restarts"
		exit 4
	}
	sleep 15
done
logline "$(date -u +%FT%TZ) window done ($n restarts)"
