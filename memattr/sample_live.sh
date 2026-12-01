#!/usr/bin/env bash
# One host's memattr live window: every INTERVAL s for HOURS h, append one raw sample of the node
# container's cgroup memory files and of the postfiatd process' smaps_rollup/status to
# OUT_DIR/samples.txt. Read-only: `docker inspect` (no exec) to find the container's cgroup and host
# PID, then plain reads under /sys/fs/cgroup and /proc. Reading another uid's smaps_rollup needs root,
# so this runs as root from a transient unit started by run_window.sh, with code root-owned under
# /var/lib; OUT_DIR belongs to RUN_UID and every write goes through `setpriv --reuid=RUN_UID tee -a`.
# Usage: RUN_UID=.. RUN_GID=.. CONTAINER=postfiatd bash sample_live.sh OUT_DIR HOST HOURS [INTERVAL]
set -uo pipefail
out=${1:?out dir}
host=${2:?host label}
hours=${3:?hours}
interval=${4:-300}
: "${RUN_UID:?set RUN_UID}" "${RUN_GID:?set RUN_GID}" "${CONTAINER:?set CONTAINER}"
export TZ=UTC
w() { setpriv --reuid="$RUN_UID" --regid="$RUN_GID" --clear-groups tee -a "$1" >/dev/null; }
log() { echo "$(date -u +%FT%TZ) $*" | w "$out/collect.log"; }
start=$(date +%s)
end=$((start + $(awk -v h="$hours" 'BEGIN { printf "%d", h * 3600 }')))
log "start host=$host container=$CONTAINER hours=$hours interval=$interval end=$end"
i=0
next=$start
while [ "$next" -lt "$end" ]; do
	i=$((i + 1))
	{
		now=$(date +%s)
		echo "=== sample $i ts=$now $(date -u -d "@$now" +%FT%TZ) host=$host"
		meta=$(docker inspect -f '{{.Id}} {{.State.StartedAt}} {{.State.Pid}}' "$CONTAINER" 2>&1)
		read -r cid started pid <<<"$meta"
		echo "container_id=$cid started_at=$started pid=$pid"
		cg=/sys/fs/cgroup/system.slice/docker-$cid.scope
		for f in memory.current memory.max memory.stat; do
			echo "--- $f"
			cat "$cg/$f" 2>&1
		done
		# the first smaps_rollup line is the [rollup] address range (ASLR layout), not a size: skipped
		echo "--- smaps_rollup"
		tail -n +2 "/proc/$pid/smaps_rollup" 2>&1
		echo "--- status"
		grep -E '^(VmPeak|VmSize|VmHWM|VmRSS|RssAnon|RssFile|RssShmem|VmData|VmStk|VmPTE|VmSwap|Threads):' \
			"/proc/$pid/status" 2>&1
		echo "=== end $i"
	} | w "$out/samples.txt"
	next=$((next + interval))
	now=$(date +%s)
	[ "$next" -gt "$now" ] && sleep $((next - now))
done
log "done samples=$i"
